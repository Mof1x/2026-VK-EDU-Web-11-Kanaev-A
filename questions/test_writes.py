from io import BytesIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.db import IntegrityError, connection, transaction
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .models import Answer, AnswerLike, AnswerNotification, Question, QuestionLike, Tag
from .tasks import deliver_pending, publish_answer, send_answer_email

User = get_user_model()


class QuestionWriteTests(TestCase):
    def setUp(self):
        self.client.defaults['HTTP_HOST'] = 'localhost'
        self.author = User.objects.create_user(username='author')
        self.reader = User.objects.create_user(username='reader')
        self.question = Question.objects.create(author=self.author, title='Первый вопрос', text='Текст')

    def test_ask_for_guest_and_create_question_with_existing_tag(self):
        self.assertRedirects(self.client.get('/ask/'), '/login/?next=/ask/')
        self.assertContains(self.client.get('/'), 'Войдите, чтобы задать вопрос')
        self.client.force_login(self.author)
        old_tag = Tag.objects.create(name='Python', slug='python')
        fields = {'title': 'Новый вопрос', 'text': 'Текст нового вопроса'}
        response = self.client.post('/ask/', {**fields, 'tags_text': 'one,two,three,four'})
        self.assertIn('tags_text', response.context['form'].errors)
        self.assertContains(response, 'Новый вопрос')

        response = self.client.post('/ask/', {
            **fields, 'tags_text': 'Python, python, Django', 'author': self.reader.pk,
        })
        created = Question.objects.get(title=fields['title'])
        self.assertRedirects(response, created.get_absolute_url())
        self.assertEqual(created.author_id, self.author.pk)
        self.assertEqual(set(created.tags.values_list('name', flat=True)), {'Python', 'django'})
        self.assertTrue(created.tags.filter(pk=old_tag.pk).exists())

    def test_answer_post_redirects_to_correct_page_and_anchor(self):
        url = self.question.get_absolute_url()
        self.assertContains(self.client.get(url), 'Войдите, чтобы добавить ответ')
        self.assertRedirects(self.client.post(url, {'text': 'Гость'}), f'/login/?next={url}')
        self.client.force_login(self.reader)
        self.assertIn('text', self.client.post(url, {'text': ' '}).context['form'].errors)
        existing = Answer.objects.bulk_create([
            Answer(question=self.question, author=self.author, text='Старый ответ', is_correct=(index == 3))
            for index in range(30)
        ])
        AnswerLike.objects.create(answer=existing[0], user=self.author, value=-1)
        response = self.client.post(url, {'text': 'Новый ответ', 'author': self.author.pk})
        answer = Answer.objects.get(text='Новый ответ')
        self.assertEqual(answer.author_id, self.reader.pk)
        self.assertRedirects(response, f'{url}?page=1#answer-{answer.pk}')

        response = self.client.post(url, {'text': 'Ещё один ответ'})
        answer = Answer.objects.get(text='Ещё один ответ')
        self.assertRedirects(response, f'{url}?page=2#answer-{answer.pk}')
        self.assertContains(self.client.get(f'{url}?page=2'), f'id="answer-{answer.pk}"')

    def test_three_max_length_tags_allow_spaces_after_commas(self):
        self.client.force_login(self.author)
        names = [character * 100 for character in 'abc']
        response = self.client.post('/ask/', {
            'title': 'Три длинных тега', 'text': 'Текст вопроса', 'tags_text': ', '.join(names),
        })
        created = Question.objects.get(title='Три длинных тега')
        self.assertRedirects(response, created.get_absolute_url())
        self.assertCountEqual(created.tags.values_list('name', flat=True), names)

    def test_permalink_order_matches_list_when_answers_are_tied(self):
        answers = Answer.objects.bulk_create([
            Answer(author=self.author, question=self.question, text=str(index), is_correct=index == 3)
            for index in range(7)
        ])
        Answer.objects.filter(question=self.question).update(created_at=answers[0].created_at)
        AnswerLike.objects.create(answer=answers[-1], user=self.reader, value=1)
        AnswerLike.objects.create(answer=answers[0], user=self.reader, value=-1)
        for index, answer in enumerate(Answer.objects.for_question(self.question)):
            self.assertEqual(Answer.objects.page_for(answer, 2), index // 2 + 1)

    @override_settings(CENTRIFUGO_API_URL='http://centrifugo:8000', CENTRIFUGO_HTTP_API_KEY='test')
    def test_invalid_realtime_response_delays_only_that_notification(self):
        answers = Answer.objects.bulk_create([
            Answer(author=self.reader, question=self.question, text=text) for text in ('first', 'second')
        ])
        kind = AnswerNotification.Kind.REALTIME
        first, second = [AnswerNotification.objects.create(answer=answer, kind=kind) for answer in answers]
        original_time = first.next_attempt_at
        with patch('questions.tasks.urlopen', side_effect=[BytesIO(b'null'), BytesIO(b'{"result": {}}')]):
            deliver_pending(kind, publish_answer)
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertGreater(first.next_attempt_at, original_time)
        self.assertIsNone(first.delivered_at)
        self.assertIsNotNone(second.delivered_at)

    def test_live_answers_use_the_same_order_and_page_size_as_question_detail(self):
        question_url = self.question.get_absolute_url()
        fragment_url = reverse('questions:live_answers', args=[self.question.pk])
        answers = Answer.objects.bulk_create([
            Answer(author=self.author, question=self.question, text=f'Answer {index}')
            for index in range(31)
        ])
        AnswerLike.objects.create(answer=answers[0], user=self.reader, value=-1)
        AnswerLike.objects.create(answer=answers[-1], user=self.reader, value=1)
        expected = list(self.client.get(question_url).context['page'])
        response = self.client.get(fragment_url)
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload['html'].count('data-answer-id='), 30)
        self.assertEqual(payload['count'], 31)
        self.assertEqual(payload['latest_answer_id'], answers[-1].pk)
        self.assertIn('?page=2#answers', payload['pagination'])
        positions = [payload['html'].index(f'id="answer-{answer.pk}"') for answer in expected]
        self.assertEqual(positions, sorted(positions))
        page_two = self.client.get(fragment_url, {'page': 2}).json()
        self.assertEqual(page_two['page'], 2)
        self.assertIn(f'id="answer-{answers[0].pk}"', page_two['html'])

    def test_email_link_resolves_to_the_current_page_after_a_vote(self):
        self.author.email = 'author@example.com'
        self.author.save(update_fields=['email'])
        Answer.objects.bulk_create([
            Answer(author=self.author, question=self.question, text=f'Previous {index}')
            for index in range(30)
        ])
        answer = Answer.objects.create(author=self.reader, question=self.question, text='Latest')
        send_answer_email(answer)
        permalink = answer.get_absolute_url()
        self.assertIn(permalink, mail.outbox[-1].body)
        question_url = self.question.get_absolute_url()
        self.assertRedirects(self.client.get(permalink), f'{question_url}?page=2#answer-{answer.pk}')

        AnswerLike.objects.create(answer=answer, user=self.author)
        self.assertRedirects(self.client.get(permalink), f'{question_url}?page=1#answer-{answer.pk}')


class QuestionAjaxTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.author = User.objects.create_user(username='author')
        cls.reader = User.objects.create_user(username='reader')
        cls.question = Question.objects.create(author=cls.author, title='Тема', text='Текст')
        cls.answer = Answer.objects.create(question=cls.question, author=cls.reader, text='Ответ')

    def setUp(self):
        self.client.defaults['HTTP_HOST'] = 'localhost'

    def test_vote_question_and_answer_is_idempotent_can_change_and_cancel(self):
        self.client.force_login(self.reader)
        for route, obj, model in (
            ('questions:question_vote', self.question, QuestionLike),
            ('questions:answer_vote', self.answer, AnswerLike),
        ):
            with self.subTest(route=route):
                url = reverse(route, args=[obj.pk])
                for value in (1, 1, -1, 0, 0, -1, 0):
                    response = self.client.post(url, {'value': value})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json(), {'rating': value, 'value': value})
                    self.assertEqual(model.objects.filter(user=self.reader).count(), int(value != 0))
                self.assertEqual(self.client.post(url, {'value': 2}).status_code, 400)
        self.assertNotContains(self.client.get(self.question.get_absolute_url()), 'aria-pressed="true"')

    def test_ajax_requires_post_session_csrf_and_existing_object(self):
        url = reverse('questions:question_vote', args=[self.question.pk])
        client = Client(enforce_csrf_checks=True, HTTP_HOST='localhost')
        response = client.get(url)
        self.assertEqual(response.status_code, 405)
        self.assertEqual(response['Allow'], 'POST')
        client.get('/login/')
        headers = {'X-CSRFToken': client.cookies['csrftoken'].value}
        self.assertEqual(client.post(url, {'value': 1}, headers=headers).status_code, 401)
        client.force_login(self.reader)
        missing_csrf = client.post(url, {'value': 1})
        self.assertEqual(missing_csrf.status_code, 403)
        self.assertIn('error', missing_csrf.json())
        client.get(self.question.get_absolute_url())
        headers = {'X-CSRFToken': client.cookies['csrftoken'].value}
        self.assertEqual(client.post(url, {'value': 1}, headers=headers).json()['rating'], 1)
        missing = reverse('questions:question_vote', args=[999999])
        self.assertEqual(client.post(missing, {'value': 1}, headers=headers).status_code, 404)

    def test_only_question_author_can_select_one_answer_from_that_question(self):
        url = reverse('questions:accept_answer', args=[self.question.pk])
        other = Question.objects.create(author=self.author, title='Другой', text='Текст')
        foreign_answer = Answer.objects.create(question=other, author=self.reader, text='Чужой ответ')
        second = Answer.objects.create(question=self.question, author=self.author, text='Второй ответ')

        self.assertEqual(self.client.post(url, {'answer_id': self.answer.pk}).status_code, 401)
        self.client.force_login(self.reader)
        self.assertNotContains(self.client.get(self.question.get_absolute_url()), 'data-accept-answer')
        self.assertEqual(self.client.post(url, {'answer_id': self.answer.pk}).status_code, 403)

        self.client.force_login(self.author)
        self.assertContains(self.client.get(self.question.get_absolute_url()), 'data-accept-answer')
        self.assertEqual(self.client.post(url, {'answer_id': foreign_answer.pk}).status_code, 400)
        for accepted in (self.answer, second, second):
            response = self.client.post(url, {'answer_id': accepted.pk})
            self.assertEqual(response.json(), {'answer_id': accepted.pk, 'is_correct': True})
            self.assertEqual(list(self.question.answers.filter(is_correct=True)), [accepted])

        with self.assertRaises(IntegrityError), transaction.atomic():
            self.question.answers.filter(pk=self.answer.pk).update(is_correct=True)

    def test_rendering_current_votes_does_not_add_queries_per_card(self):
        self.client.force_login(self.reader)
        QuestionLike.objects.create(question=self.question, user=self.reader)
        self.client.get('/')
        with CaptureQueriesContext(connection) as first:
            self.assertEqual(self.client.get('/').status_code, 200)
        Question.objects.bulk_create([
            Question(author=self.author, title=f'Вопрос {index}', text='Текст') for index in range(9)
        ])
        with CaptureQueriesContext(connection) as full:
            self.assertEqual(self.client.get('/').status_code, 200)
        self.assertEqual(len(first), len(full))
