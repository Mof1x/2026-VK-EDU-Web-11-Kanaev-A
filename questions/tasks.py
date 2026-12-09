import json
import logging
from datetime import timedelta
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from celery import shared_task
from django.conf import settings
from django.core.mail import EmailMessage
from django.db import transaction
from django.utils import timezone

from .models import AnswerNotification
from .realtime import question_channel

logger = logging.getLogger(__name__)


def deliver_pending(kind, send, answer_id=None):
    pending = AnswerNotification.objects.filter(kind=kind, delivered_at__isnull=True)
    if answer_id is not None:
        pending = pending.filter(answer_id=answer_id)
    pending = (
        pending.select_related('answer__question__author')
        .select_for_update(skip_locked=True, of=('self',))
        .order_by('next_attempt_at', 'pk')
    )
    for _ in range(10):
        with transaction.atomic():
            notification = pending.filter(next_attempt_at__lte=timezone.now()).first()
            if notification is None:
                return
            try:
                send(notification.answer)
            except OSError as error:
                logger.warning(
                    'Could not deliver answer notification %s (%s). Will retry.',
                    notification.pk, type(error).__name__,
                )
                notification.next_attempt_at = timezone.now() + timedelta(seconds=15)
                notification.save(update_fields=['next_attempt_at'])
            else:
                notification.delivered_at = timezone.now()
                notification.save(update_fields=['delivered_at'])


def publish_answer(answer):
    if not settings.CENTRIFUGO_API_URL or not settings.CENTRIFUGO_HTTP_API_KEY:
        raise OSError('Centrifugo API is not configured.')
    payload = json.dumps({
        'channel': question_channel(answer.question_id),
        'data': {'answer_id': answer.pk},
        'idempotency_key': f'answer-{answer.pk}',
    }).encode()
    request = Request(
        f'{settings.CENTRIFUGO_API_URL.rstrip("/")}/api/publish',
        data=payload,
        headers={'Content-Type': 'application/json', 'X-API-Key': settings.CENTRIFUGO_HTTP_API_KEY},
    )
    with urlopen(request, timeout=5) as response:
        try:
            result = json.load(response)
        except ValueError as error:
            raise OSError('Centrifugo returned invalid JSON.') from error
    if not isinstance(result, dict):
        raise OSError('Centrifugo returned an unexpected response.')
    if result.get('error') is not None:
        raise OSError('Centrifugo declined publication.')
    if 'result' in result and not isinstance(result['result'], dict):
        raise OSError('Centrifugo returned an unexpected response.')


def send_answer_email(answer):
    question = answer.question
    address = question.author.email
    if not address:
        return
    url = f'{settings.SITE_URL}{answer.get_absolute_url()}'
    message_domain = urlsplit(settings.SITE_URL).hostname or 'askmenow.local'
    message = EmailMessage(
        subject='Новый ответ на ваш вопрос',
        body=f'На вопрос «{question.title}» появился новый ответ.\n\n{url}',
        to=[address],
        headers={'Message-ID': f'<answer-{answer.pk}@{message_domain}>'},
    )
    if message.send() != 1:
        raise OSError('Mail backend did not accept the notification.')


@shared_task
def publish_new_answer(answer_id=None):
    deliver_pending(AnswerNotification.Kind.REALTIME, publish_answer, answer_id)


@shared_task
def email_new_answer(answer_id=None):
    deliver_pending(AnswerNotification.Kind.EMAIL, send_answer_email, answer_id)
