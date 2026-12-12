from rest_framework.routers import DefaultRouter

from .views import OrderViewSet, VendorOrderViewSet

router = DefaultRouter()
router.register("orders", OrderViewSet, basename="order")
router.register("vendor-orders", VendorOrderViewSet, basename="vendor-order")

urlpatterns = router.urls