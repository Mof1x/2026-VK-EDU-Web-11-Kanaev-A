from functools import lru_cache
from secrets import token_hex

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse
from django.views.decorators.http import require_safe


def open_sample(path):
    try:
        return path.open('rb')
    except FileNotFoundError as error:
        raise Http404('Benchmark sample has not been collected.') from error


@lru_cache(maxsize=1)
def sample_template(path):
    with open_sample(path) as sample:
        return sample.read()


@require_safe
def static_document(request):
    return FileResponse(open_sample(settings.STATIC_ROOT / 'sample.html'), content_type='text/html')


@require_safe
def dynamic_document(request):
    sample = sample_template(settings.STATIC_ROOT / 'sample.html')
    content = sample.replace(b'0000000000000000', token_hex(8).encode('ascii'), 1)
    return HttpResponse(content, headers={'Cache-Control': 'public, max-age=60'})
