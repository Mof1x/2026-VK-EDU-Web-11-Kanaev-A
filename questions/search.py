import re
import unicodedata

from django.contrib.postgres.search import SearchQuery, SearchRank, SearchVector
from django.db.models import Q
from django.db.models.functions import Greatest

from .models import Question


def search_questions(text):
    terms = re.findall(r'[^\W_]+(?:\+\+|#)?', unicodedata.normalize('NFC', text.strip()[:100]))[:12]
    if sum(map(len, terms)) < 2:
        return Question.objects.none()

    literal_terms = [term for term in terms if term.endswith(('#', '++'))]
    lexemes = [term.rstrip('+#') for term in terms]
    if terms[-1] not in literal_terms:
        lexemes[-1] += ':*'
    keywords = ' & '.join(lexemes)
    russian_query = SearchQuery(keywords, config='russian', search_type='raw')
    english_query = SearchQuery(keywords, config='english', search_type='raw')
    russian_vector = SearchVector('title', 'text', config='russian')
    english_vector = SearchVector('title', 'text', config='english')
    results = Question.objects.alias(search_ru=russian_vector, search_en=english_vector).filter(
        Q(search_ru=russian_query) | Q(search_en=english_query),
    )
    for term in dict.fromkeys(literal_terms):
        pattern = rf'(?<![[:alnum:]_]){re.escape(term)}(?![[:alpha:]_+#])'
        results = results.filter(Q(title__iregex=pattern) | Q(text__iregex=pattern))
    return results.order_by(
        Greatest(SearchRank(russian_vector, russian_query), SearchRank(english_vector, english_query)).desc(),
        '-created_at', '-pk',
    )
