from rest_framework.routers import DefaultRouter

from .views import AdminStoreViewSet, StoreViewSet

router = DefaultRouter()
router.register("stores", StoreViewSet, basename="store")
router.register("admin-api/stores", AdminStoreViewSet, basename="admin-store")

urlpatterns = router.urls