from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator


QUESTIONS_PER_PAGE = 20
ANSWERS_PER_PAGE = 30


def paginate(objects_list, request, per_page):
    paginator = Paginator(objects_list, per_page)
    try:
        return paginator.page(request.GET.get('page', 1))
    except (PageNotAnInteger, EmptyPage):
        return paginator.page(1)


def paginated_context(objects_list, request, per_page):
    page = paginate(objects_list, request, per_page)
    return page_context(page)


def page_context(page):
    return {
        'page': page,
        'page_numbers': page.paginator.get_elided_page_range(
            page.number, on_each_side=2, on_ends=1,
        ),
    }
