from django.urls import path

from .views import CourierListView, DeliveryChargeView

urlpatterns = [
    path("delivery/charges/", DeliveryChargeView.as_view()),
    path("delivery/couriers/", CourierListView.as_view()),
]
