from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.models import Profile
from core.sidebar import load_best_members

from .models import Answer, AnswerLike, Question, QuestionLike, Tag, VoteValue

User = get_user_model()


class QuestionPagesTests(TestCase):
    def setUp(self):
        self.client.defaults['HTTP_HOST'] = 'localhost'
        self.author = User.objects.create_user(username='author')
        self.tag = Tag.objects.create(name='Python', slug='python')

    def add_question(self, title):
        question = Question.objects.create(author=self.author, title=title, text='Текст вопроса')
        question.tags.add(self.tag)
        return question

    def test_empty_lists_and_missing_objects(self):
        for url in ('/', '/hot/', self.tag.get_absolute_url()):
            self.assertContains(self.client.get(url), 'Пока нет ни одного вопроса')
        for url in ('/tag/missing/', '/question/42/', '/question/abc/'):
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_lists_use_the_requested_order_tag_and_page(self):
        older = self.add_question('Старый вопрос')
        QuestionLike.objects.create(user=self.author, question=older, value=VoteValue.LIKE)
        fresh = [self.add_question(f'Новый вопрос {index}') for index in range(20)]
        QuestionLike.objects.create(user=self.author, question=fresh[-1], value=VoteValue.DISLIKE)
        unrelated_tag = Tag.objects.create(name='Django', slug='django')
        older.tags.add(unrelated_tag)

        page = self.client.get('/').context['page']
        self.assertEqual(len(page), 20)
        self.assertEqual(page[0], fresh[-1])
        self.assertEqual(list(self.client.get('/?page=2').context['page']), [older])
        self.assertEqual(self.client.get('/?page=bad').context['page'].number, 1)
        self.assertEqual(self.client.get('/hot/').context['page'][0], older)
        tag_page = self.client.get(self.tag.get_absolute_url()).context['page']
        self.assertEqual(tag_page[0], older)
        self.assertEqual(list(self.client.get(self.tag.get_absolute_url(), {'page': 2}).context['page']), [fresh[-1]])
        self.assertEqual(list(self.client.get(unrelated_tag.get_absolute_url()).context['page']), [older])

    def test_question_pagination_limits_links_and_preserves_query_parameters(self):
        Question.objects.bulk_create([
            Question(author=self.author, title=f'Вопрос {index}', text='Текст')
            for index in range(1_000)
        ])
        for path, page in (('/', 1), ('/hot/', 25)):
            with self.subTest(path=path, page=page):
                response = self.client.get(path, {'page': page, 'source': 'review'})
                self.assertEqual(response.context['page'].number, page)
                self.assertEqual(response.context['page'].paginator.num_pages, 50)
                self.assertLessEqual(response.content.count(b'class="page-link"'), 11)
                self.assertContains(response, '…')
                self.assertContains(response, 'page=50&amp;source=review')
                self.assertContains(response, 'aria-current="page"')

    def test_detail_only_shows_answers_for_that_question(self):
        question = self.add_question('Первый вопрос')
        other = self.add_question('Второй вопрос')
        Answer.objects.create(question=other, author=self.author, text='Ответ на второй вопрос')
        self.assertContains(self.client.get(question.get_absolute_url()), 'Пока нет ни одного ответа')

        answers = Answer.objects.bulk_create([
            Answer(question=question, author=self.author, text=f'Ответ {index}', is_correct=index == 2)
            for index in range(31)
        ])
        AnswerLike.objects.create(answer=answers[-1], user=self.author, value=VoteValue.LIKE)
        AnswerLike.objects.create(answer=answers[2], user=self.author, value=VoteValue.DISLIKE)
        first = self.client.get(question.get_absolute_url())
        self.assertNotContains(first, 'Ответ на второй вопрос')
        self.assertEqual(len(first.context['page']), 30)
        self.assertEqual(list(first.context['page'])[:3], [answers[2], answers[-1], answers[0]])
        self.assertContains(first, 'href="?page=2#answers"')
        self.assertEqual(len(self.client.get(question.get_absolute_url() + '?page=2').context['page']), 1)

    def test_bulk_votes_and_deleting_a_voter_keep_the_indexed_rating_current(self):
        first = self.add_question('Первый')
        second = self.add_question('Второй')
        voter = User.objects.create_user(username='voter')
        QuestionLike.objects.bulk_create([
            QuestionLike(user=voter, question=first),
            QuestionLike(user=self.author, question=second),
        ])
        self.assertEqual(Question.objects.get(pk=first.pk).rating, 1)

        # Saving an older Question instance must not write its previous rating back.
        first.title = 'Отредактированный вопрос'
        first.save()
        self.assertEqual(Question.objects.get(pk=first.pk).rating, 1)

        QuestionLike.objects.filter(user=voter).update(question=second, value=VoteValue.DISLIKE)
        self.assertEqual(list(Question.objects.order_by('pk').values_list('rating', flat=True)), [0, 0])
        voter.delete()
        self.assertEqual(list(Question.objects.order_by('pk').values_list('rating', flat=True)), [0, 1])

    def test_sidebar_ranks_recent_answers_and_questions_together(self):
        responder = User.objects.create_user(username='responder')
        inactive = User.objects.create_user(username='inactive')
        recent = self.add_question('Новый вопрос')
        old = Question.objects.create(author=inactive, title='Старый вопрос', text='Текст')
        Question.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=8))
        QuestionLike.objects.create(question=recent, user=responder)
        answer = Answer.objects.create(question=old, author=responder, text='Новый ответ')
        AnswerLike.objects.bulk_create([
            AnswerLike(answer=answer, user=self.author),
            AnswerLike(answer=answer, user=inactive),
        ])
        self.assertEqual(load_best_members(), ['responder', 'author'])

    def test_query_count_does_not_grow_with_more_cards(self):
        self.add_question('Один вопрос')
        self.client.get('/')
        with CaptureQueriesContext(connection) as single:
            self.assertEqual(self.client.get('/').status_code, 200)
        for index in range(9):
            self.add_question(f'Вопрос {index}')
        with CaptureQueriesContext(connection) as full:
            self.assertEqual(self.client.get('/').status_code, 200)
        self.assertEqual(len(single), len(full))

    def test_database_rejects_duplicate_votes(self):
        question = self.add_question('Вопрос')
        answer = Answer.objects.create(question=question, author=self.author, text='Ответ')
        for model, target in ((QuestionLike, {'question': question}), (AnswerLike, {'answer': answer})):
            model.objects.create(user=self.author, **target)
            with self.assertRaises(IntegrityError), transaction.atomic():
                model.objects.create(user=self.author, value=VoteValue.DISLIKE, **target)


class FillDatabaseTests(TestCase):
    def test_small_ratio_creates_exact_counts(self):
        call_command('fill_db', 2, verbosity=0)
        self.assertEqual(User.objects.count(), 2)
        self.assertEqual(Profile.objects.count(), 2)
        self.assertEqual(Tag.objects.count(), 2)
        self.assertEqual(Question.objects.count(), 20)
        self.assertEqual(Answer.objects.count(), 200)
        self.assertEqual(QuestionLike.objects.count() + AnswerLike.objects.count(), 400)
        self.assertTrue(Question.objects.filter(answers__isnull=True).exists())
        self.assertTrue(Question.objects.with_cards().filter(answer_count__gt=10).exists())
