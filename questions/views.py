from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Max
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .forms import AnswerForm, QuestionForm
from .models import Answer, AnswerNotification, Question, Tag
from .pagination import ANSWERS_PER_PAGE, QUESTIONS_PER_PAGE, paginated_context
from .realtime import connection_token
from .search import search_questions


def render_question_list(request, template, questions, **context):
    questions = questions.with_viewer_vote(request.user)
    return render(request, template, {**paginated_context(questions, request, QUESTIONS_PER_PAGE), **context})


def newest_questions(request):
    return render_question_list(request, 'questions/index.html', Question.objects.newest())


def hot_questions(request):
    return render_question_list(request, 'questions/hot.html', Question.objects.hottest())


def tagged_questions(request, tag):
    active_tag = get_object_or_404(Tag, slug=tag)
    return render_question_list(
        request, 'questions/tag.html', Question.objects.for_tag(active_tag), tag=active_tag,
    )


@require_http_methods(['GET', 'HEAD'])
def search_suggestions(request):
    query = request.GET.get('q', '').strip()[:100]
    return JsonResponse({'results': [
        {'title': question.title, 'url': question.get_absolute_url()}
        for question in search_questions(query).only('title')[:8]
    ]})


@login_required
@require_http_methods(['POST'])
def submit_answer(request, question_id):
    return render_question(request, question_id, AnswerForm(request.POST))


@require_http_methods(['GET', 'HEAD', 'POST'])
def question_detail(request, question_id):
    if request.method == 'POST':
        return submit_answer(request, question_id)
    return render_question(request, question_id, AnswerForm())


def render_question(request, question_id, form):
    question = get_object_or_404(
        Question.objects.with_cards().with_viewer_vote(request.user), pk=question_id,
    )
    if form.is_bound and form.is_valid():
        with transaction.atomic():
            answer = form.save(author=request.user, question=question)
            notifications = []
            if question.author.email:
                notifications.append(AnswerNotification(answer=answer, kind=AnswerNotification.Kind.EMAIL))
            if settings.CENTRIFUGO_API_URL and settings.CENTRIFUGO_HTTP_API_KEY:
                notifications.append(AnswerNotification(answer=answer, kind=AnswerNotification.Kind.REALTIME))
            AnswerNotification.objects.bulk_create(notifications)
        return redirect(answer.get_page_url())
    return render(request, 'questions/question.html', {
        'form': form,
        'realtime_url': settings.CENTRIFUGO_WS_URL if settings.CENTRIFUGO_CLIENT_TOKEN_HMAC_SECRET_KEY else '',
        **answer_page_context(request, question),
    })


def answer_page_context(request, question):
    answers = Answer.objects.for_question(question).with_viewer_vote(request.user)
    return {
        'question': question,
        'can_accept_answer': request.user.pk == question.author_id,
        **paginated_context(answers, request, ANSWERS_PER_PAGE),
    }


@never_cache
@require_http_methods(['GET', 'HEAD'])
def realtime_token(request, question_id):
    if not settings.CENTRIFUGO_CLIENT_TOKEN_HMAC_SECRET_KEY:
        return JsonResponse({'error': 'Обновление в реальном времени недоступно.'}, status=503)
    question = get_object_or_404(Question.objects.only('pk'), pk=question_id)
    return JsonResponse({'token': connection_token(question.pk, request.user)})


@never_cache
@require_http_methods(['GET', 'HEAD'])
def live_answers(request, question_id):
    question = get_object_or_404(Question.objects.only('author'), pk=question_id)
    context = answer_page_context(request, question)
    page = context['page']
    latest = question.answers.aggregate(latest=Max('pk'))['latest']
    return JsonResponse({
        'html': render_to_string('questions/answer_list.html', context, request),
        'count': page.paginator.count,
        'page': page.number,
        'latest_answer_id': latest,
        'pagination': render_to_string(
            'questions/pagination.html', {**context, 'anchor': '#answers'}, request,
        ),
    })


@never_cache
@require_http_methods(['GET', 'HEAD'])
def answer_permalink(request, answer_id):
    answer = get_object_or_404(Answer.objects.select_related('question'), pk=answer_id)
    try:
        return redirect(answer.get_page_url())
    except Answer.DoesNotExist as error:
        raise Http404 from error


@login_required
@require_http_methods(['GET', 'POST'])
def ask(request):
    form = QuestionForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        return redirect(form.save(author=request.user))
    return render(request, 'questions/ask.html', {'form': form})
