from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import ConfirmView, FailView, IPNView, PaymentViewSet

router = DefaultRouter()
router.register("payments", PaymentViewSet, basename="payment")

urlpatterns = [
    path("payments/success/", ConfirmView.as_view()),
    path("payments/ipn/", IPNView.as_view()),
    path("payments/fail/", FailView.as_view()),
    path("payments/cancel/", FailView.as_view()),
] + router.urls