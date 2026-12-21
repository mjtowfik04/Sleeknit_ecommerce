from rest_framework.routers import DefaultRouter

from .views import AdminAuditLogViewSet

router = DefaultRouter()
router.register("admin-api/audit-logs", AdminAuditLogViewSet, basename="audit-log")

urlpatterns = router.urls
