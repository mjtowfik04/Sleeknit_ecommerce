"""শুধু admin (is_staff): সব payment-এর তালিকা ও বিস্তারিত (read-only)"""
from django.db.models import Q
from rest_framework.permissions import IsAdminUser
from rest_framework.viewsets import ReadOnlyModelViewSet

from orders.admin_views import parse_date_param
from products.paginations import DefaultPagination

from .models import Payment
from .serializers import AdminPaymentListSerializer


class AdminPaymentViewSet(ReadOnlyModelViewSet):
    """GET /admin-api/payments/?status=&method=&order=&customer=&search=&date_from=&date_to=&ordering="""
    serializer_class = AdminPaymentListSerializer
    permission_classes = [IsAdminUser]
    pagination_class = DefaultPagination
    ORDERING = {"created_at", "amount", "status"}

    def get_queryset(self):
        queryset = Payment.objects.select_related("order__customer")
        if self.action != "list":
            return queryset
        params = self.request.query_params
        if params.get("status") in Payment.Status.values:
            queryset = queryset.filter(status=params["status"])
        if params.get("method") in Payment.Method.values:
            queryset = queryset.filter(method=params["method"])
        for name, field in (("order", "order_id"), ("customer", "order__customer_id")):
            if params.get(name, "").isdecimal():
                queryset = queryset.filter(**{field: params[name]})
        start, end = parse_date_param(params, "date_from"), parse_date_param(params, "date_to")
        if start:
            queryset = queryset.filter(created_at__date__gte=start)
        if end:
            queryset = queryset.filter(created_at__date__lte=end)
        search = (params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(
                Q(order__order_number__icontains=search) | Q(transaction_id__icontains=search)
                | Q(order__customer__email__icontains=search)
                | Q(order__full_name__icontains=search))
        ordering = params.get("ordering", "-created_at")
        if ordering.lstrip("-") not in self.ORDERING:
            ordering = "-created_at"
        return queryset.order_by(ordering, "-id")
