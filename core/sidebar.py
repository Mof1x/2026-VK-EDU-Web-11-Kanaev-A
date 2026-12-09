from contextlib import contextmanager, suppress
from datetime import timedelta
from itertools import chain
from threading import Lock

from dateutil.relativedelta import relativedelta
from django.core.cache import cache
from django.db.models import Count, Max, Q
from django.db.models.functions import Collate
from django.utils import timezone
from redis.exceptions import RedisError

from questions.models import Answer, Question, Tag

POPULAR_TAGS_KEY = 'sidebar:popular-tags:v1'
BEST_MEMBERS_KEY = 'sidebar:best-members:v1'
_local_fill_lock = Lock()


def load_popular_tags():
    since = timezone.now() - relativedelta(months=3)
    tags = Tag.objects.annotate(
        recent_count=Count('questions', filter=Q(questions__created_at__gte=since)),
    ).filter(recent_count__gt=0).order_by('-recent_count', 'name', 'pk')[:10]
    return list(tags.values('name', 'slug'))


def top_authors(queryset, since):
    return (
        queryset.filter(created_at__gte=since)
        .values('author_id', 'author__username', 'author__first_name', 'author__last_name')
        .annotate(best_rating=Max('rating'))
        .order_by('-best_rating', Collate('author__username', 'C'), 'author_id')[:10]
    )


def load_best_members():
    since = timezone.now() - timedelta(days=7)
    candidates = chain(top_authors(Question.objects.all(), since), top_authors(Answer.objects.all(), since))
    ordered = sorted(candidates, key=lambda row: (-row['best_rating'], row['author__username'], row['author_id']))
    names = {}
    for row in ordered:
        name = f"{row['author__first_name']} {row['author__last_name']}".strip()
        names.setdefault(row['author_id'], name or row['author__username'])
    return list(names.values())[:10]


@contextmanager
def sidebar_fill_lock():
    create_lock = getattr(cache, 'lock', None)
    if create_lock is None:
        with _local_fill_lock:
            yield
        return

    lock = None
    acquired = False
    with suppress(RedisError):
        lock = create_lock('sidebar:fill:v1', timeout=30, blocking_timeout=2)
        if lock is not None:
            acquired = lock.acquire()
    try:
        yield
    finally:
        if acquired:
            with suppress(RedisError):
                lock.release()


def cached_sidebar_data():
    loaders = {POPULAR_TAGS_KEY: load_popular_tags, BEST_MEMBERS_KEY: load_best_members}
    data = cache.get_many(loaders)
    if data is None:
        # django-redis suppresses connection errors so the page can fall back to PostgreSQL.
        return {key: load() for key, load in loaders.items()}
    if data.keys() >= loaders.keys():
        return data

    with sidebar_fill_lock():
        data = cache.get_many(loaders)
        missing = {key: load() for key, load in loaders.items() if key not in (data or {})}
        if data is not None and missing:
            cache.set_many(missing)
        return (data or {}) | missing
