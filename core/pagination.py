from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.conf import settings


def paginate(request, queryset, per_page=None, param="page"):
    """Page ``queryset`` (or a list). ``param`` lets several tables share one page, each with its own page number."""
    paginator = Paginator(queryset, per_page or settings.PAGE_SIZE)
    page = request.GET.get(param)
    try:
        return paginator.page(page)
    except PageNotAnInteger:
        return paginator.page(1)
    except EmptyPage:
        return paginator.page(paginator.num_pages)
