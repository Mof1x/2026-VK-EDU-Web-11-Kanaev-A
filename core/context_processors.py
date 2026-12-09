from django.utils.functional import SimpleLazyObject

from .sidebar import BEST_MEMBERS_KEY, POPULAR_TAGS_KEY, cached_sidebar_data

TAG_COLORS = ('purple', 'red', 'green', 'blue', 'yellow', 'orange', 'muted')


def colored_tags(tags):
    return [(tag, f'tag-color-{TAG_COLORS[index % len(TAG_COLORS)]}') for index, tag in enumerate(tags)]


def sidebar(request):
    data = SimpleLazyObject(cached_sidebar_data)
    return {
        'sidebar_tags': SimpleLazyObject(lambda: colored_tags(data[POPULAR_TAGS_KEY])),
        'sidebar_members': SimpleLazyObject(lambda: data[BEST_MEMBERS_KEY]),
    }
