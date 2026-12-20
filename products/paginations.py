from rest_framework.pagination import PageNumberPagination


class DefaultPagination(PageNumberPagination):
    page_size = 10


class OptionalPagination(PageNumberPagination):
    """
    ?page= বা ?page_size= দিলে পেজ করা রেসপন্স, না দিলে আগের মতো সরাসরি তালিকা।
    এতে আগের ফ্রন্টএন্ড ভাঙে না।
    """
    page_size = 12
    page_size_query_param = "page_size"
    max_page_size = 60

    def paginate_queryset(self, queryset, request, view=None):
        if "page" not in request.query_params and "page_size" not in request.query_params:
            return None
        return super().paginate_queryset(queryset, request, view)
