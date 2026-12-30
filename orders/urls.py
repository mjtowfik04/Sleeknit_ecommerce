from rest_framework.routers import DefaultRouter

from django.urls import path

from .admin_views import (
    AdminCouponViewSet, AdminDashboardView, AdminOrderViewSet, AdminShipmentViewSet,
)
from .views import (
    CheckoutQuoteView, CouponValidateView, MyShipmentViewSet, OrderViewSet,
    TrackOrderView, VendorOrderViewSet,
)

router = DefaultRouter()
router.register("orders", OrderViewSet, basename="order")
router.register("vendor-orders", VendorOrderViewSet, basename="vendor-order")
# requirements §15-এর নামে একই view: /vendor/shipments/{id}/status/
router.register("vendor/shipments", VendorOrderViewSet, basename="vendor-shipment")
router.register("my/shipments", MyShipmentViewSet, basename="my-shipment")

router.register("admin-api/orders", AdminOrderViewSet, basename="admin-order")
router.register("admin-api/coupons", AdminCouponViewSet, basename="admin-coupon")
router.register("admin-api/shipments", AdminShipmentViewSet, basename="admin-shipment")

urlpatterns = [
    # router এর orders/<pk>/ এর আগে, নইলে "track" pk হয়ে যাবে
    path("orders/track/", TrackOrderView.as_view()),
    path("checkout/quote/", CheckoutQuoteView.as_view()),
    path("coupons/validate/", CouponValidateView.as_view()),
    path("admin-api/dashboard/", AdminDashboardView.as_view()),
] + router.urls