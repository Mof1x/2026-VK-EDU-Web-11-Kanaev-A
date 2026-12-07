from django.conf import settings
from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVector
from django.db import models
from django.db.models.functions import Coalesce
from django.urls import reverse
from django.utils import timezone

from .pagination import ANSWERS_PER_PAGE


class TagQuerySet(models.QuerySet):
    def popular(self):
        return self.annotate(question_count=models.Count('questions')).order_by(
            '-question_count', 'name',
        )


class Tag(models.Model):
    name = models.CharField('название', max_length=100, unique=True)
    slug = models.SlugField('ярлык', max_length=120, unique=True, allow_unicode=True)

    objects = TagQuerySet.as_manager()

    class Meta:
        verbose_name = 'тег'
        verbose_name_plural = 'теги'
        ordering = ('name',)

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse('questions:tag', kwargs={'tag': self.slug})


def total_for(model, relation, aggregate):
    totals = model.objects.filter(**{relation: models.OuterRef('pk')}).order_by()
    totals = totals.values(relation).annotate(total=aggregate).values('total')
    return Coalesce(models.Subquery(totals), 0)


def viewer_vote_for(vote_model, relation, user):
    if not user.is_authenticated:
        return models.Value(0)
    vote = vote_model.objects.filter(
        **{relation: models.OuterRef('pk'), 'user': user},
    ).values('value')
    return Coalesce(models.Subquery(vote), 0, output_field=models.IntegerField())


class QuestionQuerySet(models.QuerySet):
    def with_viewer_vote(self, user):
        return self.annotate(viewer_vote=viewer_vote_for(QuestionLike, 'question', user))

    def with_cards(self):
        return self.select_related('author__profile').prefetch_related('tags').annotate(
            answer_count=total_for(Answer, 'question', models.Count('pk')),
        )

    def newest(self):
        return self.with_cards().order_by('-created_at', '-pk')

    def hottest(self):
        return self.with_cards().order_by('-rating', '-created_at', '-pk')

    def for_tag(self, tag):
        return self.filter(tags=tag).hottest()


class Question(models.Model):
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='questions', verbose_name='автор',
    )
    title = models.CharField('заголовок', max_length=200)
    text = models.TextField('текст')
    tags = models.ManyToManyField(Tag, related_name='questions', verbose_name='теги', blank=True)
    created_at = models.DateTimeField('дата создания', auto_now_add=True)
    rating = models.BigIntegerField(db_default=0, editable=False)

    objects = QuestionQuerySet.as_manager()

    class Meta:
        verbose_name = 'вопрос'
        verbose_name_plural = 'вопросы'
        indexes = [
            models.Index(fields=['-created_at', '-id'], name='question_latest_idx'),
            models.Index(fields=['-rating', '-created_at', '-id'], name='question_hot_idx'),
            GinIndex(SearchVector('title', 'text', config='russian'), name='question_search_ru_gin'),
            GinIndex(SearchVector('title', 'text', config='english'), name='question_search_en_gin'),
        ]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse('questions:question', kwargs={'question_id': self.pk})


class AnswerQuerySet(models.QuerySet):
    def with_viewer_vote(self, user):
        return self.annotate(viewer_vote=viewer_vote_for(AnswerLike, 'answer', user))

    def page_for(self, answer, page_size):
        rated = self.filter(question_id=answer.question_id)
        is_correct, rating = rated.values_list('is_correct', 'rating').get(pk=answer.pk)
        earlier = models.Q(created_at__lt=answer.created_at) | models.Q(
            created_at=answer.created_at, pk__lt=answer.pk,
        )
        precedes = models.Q(is_correct=is_correct) & (
            models.Q(rating__gt=rating) | (models.Q(rating=rating) & earlier)
        )
        if not is_correct:
            precedes |= models.Q(is_correct=True)
        preceding_count = rated.filter(precedes).count()
        return preceding_count // page_size + 1

    def for_question(self, question):
        return self.filter(question=question).select_related('author__profile').order_by(
            '-is_correct', '-rating', 'created_at', 'pk',
        )


class Answer(models.Model):
    question = models.ForeignKey(
        Question, on_delete=models.CASCADE, related_name='answers', verbose_name='вопрос',
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='answers', verbose_name='автор',
    )
    text = models.TextField('текст')
    is_correct = models.BooleanField('верный ответ', default=False)
    created_at = models.DateTimeField('дата создания', auto_now_add=True)
    rating = models.BigIntegerField(db_default=0, editable=False)

    objects = AnswerQuerySet.as_manager()

    class Meta:
        verbose_name = 'ответ'
        verbose_name_plural = 'ответы'
        constraints = [
            models.UniqueConstraint(
                fields=['question'], condition=models.Q(is_correct=True),
                name='one_correct_answer_per_question',
            ),
        ]
        indexes = [
            models.Index(
                fields=['question', '-is_correct', '-rating', 'created_at', 'id'],
                name='answer_question_order_idx',
            ),
            models.Index(fields=['created_at'], name='answer_recent_idx'),
        ]

    def __str__(self):
        return self.text[:80]

    def get_absolute_url(self):
        return reverse('questions:answer_permalink', kwargs={'answer_id': self.pk})

    def get_page_url(self):
        page = type(self).objects.page_for(self, ANSWERS_PER_PAGE)
        return f'{self.question.get_absolute_url()}?page={page}#answer-{self.pk}'


class AnswerNotification(models.Model):
    class Kind(models.TextChoices):
        EMAIL = 'email'
        REALTIME = 'realtime'

    answer = models.ForeignKey(Answer, on_delete=models.CASCADE)
    kind = models.CharField(max_length=8, choices=Kind)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    delivered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['answer', 'kind'], name='unique_answer_notification'),
        ]
        indexes = [
            models.Index(
                fields=['kind', 'next_attempt_at', 'id'],
                condition=models.Q(delivered_at__isnull=True),
                name='pending_answer_notification',
            ),
        ]


class VoteValue(models.IntegerChoices):
    LIKE = 1, 'Нравится'
    DISLIKE = -1, 'Не нравится'


class QuestionLike(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='question_votes', verbose_name='пользователь',
    )
    question = models.ForeignKey(
        Question, on_delete=models.CASCADE, related_name='votes', verbose_name='вопрос',
    )
    value = models.SmallIntegerField('оценка', choices=VoteValue, default=VoteValue.LIKE)

    class Meta:
        verbose_name = 'оценка вопроса'
        verbose_name_plural = 'оценки вопросов'
        constraints = [
            models.UniqueConstraint(fields=['question', 'user'], name='unique_question_vote'),
            models.CheckConstraint(condition=models.Q(value__in=VoteValue.values), name='valid_question_vote'),
        ]

    def __str__(self):
        return f'{self.user.get_username()} → {self.question}'


class AnswerLike(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='answer_votes', verbose_name='пользователь',
    )
    answer = models.ForeignKey(
        Answer, on_delete=models.CASCADE, related_name='votes', verbose_name='ответ',
    )
    value = models.SmallIntegerField('оценка', choices=VoteValue, default=VoteValue.LIKE)

    class Meta:
        verbose_name = 'оценка ответа'
        verbose_name_plural = 'оценки ответов'
        constraints = [
            models.UniqueConstraint(fields=['answer', 'user'], name='unique_answer_vote'),
            models.CheckConstraint(condition=models.Q(value__in=VoteValue.values), name='valid_answer_vote'),
        ]

    def __str__(self):
        return f'{self.user.get_username()} → {self.answer}'
