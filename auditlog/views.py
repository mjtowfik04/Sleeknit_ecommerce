from rest_framework.permissions import IsAdminUser
from rest_framework.viewsets import ReadOnlyModelViewSet

from products.paginations import DefaultPagination

from .models import AuditLog
from .serializers import AuditLogSerializer


class AdminAuditLogViewSet(ReadOnlyModelViewSet):
    """GET /admin-api/audit-logs/?action=&target_type=&target_id=&actor=&date_from=&date_to="""
    serializer_class = AuditLogSerializer
    permission_classes = [IsAdminUser]
    pagination_class = DefaultPagination

    def get_queryset(self):
        queryset = AuditLog.objects.all()
        params = self.request.query_params
        for field in ("action", "target_type", "target_id", "actor_role"):
            if params.get(field):
                queryset = queryset.filter(**{field: params[field]})
        if params.get("actor", "").isdigit():
            queryset = queryset.filter(actor_id=params["actor"])
        if params.get("date_from"):
            queryset = queryset.filter(created_at__date__gte=params["date_from"])
        if params.get("date_to"):
            queryset = queryset.filter(created_at__date__lte=params["date_to"])
        return queryset
