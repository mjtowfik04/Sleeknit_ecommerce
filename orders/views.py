from django.db import transaction
from django.db.models import F
from rest_framework import mixins, serializers
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet
from products.views import IsStoreOwnerOrReadOnly
from products.models import Product
from .models import Order, VendorOrder
from .serializers import OrderSerializer, VendorOrderSerializer
from products.paginations import DefaultPagination
NEXT = {
    "pending": ["accepted", "cancelled"],
    "accepted": ["processing", "cancelled"],
    "processing": ["shipped"],
    "shipped": ["delivered"],
}


def cancel_vendor_order(vendor_order):
    for item in vendor_order.items.all():  # stock ফেরত
        Product.objects.filter(pk=item.product_id).update(
            stock=F("stock") + item.quantity
        )
    vendor_order.status = "cancelled"
    vendor_order.save(update_fields=["status"])


class OrderViewSet(mixins.CreateModelMixin, mixins.ListModelMixin,
                   mixins.RetrieveModelMixin, GenericViewSet):
    serializer_class = OrderSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = DefaultPagination

    def get_queryset(self):
        return Order.objects.filter(customer=self.request.user).order_by("-created_at")

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def cancel(self, request, pk=None):
        order = Order.objects.select_for_update().get(pk=self.get_object().pk)
        parts = list(order.vendor_orders.all())
        if order.status != "pending" or any(
            p.status not in ["pending", "cancelled"] for p in parts
        ):
            raise serializers.ValidationError("এই order আর cancel করা যাবে না।")
        if order.payments.filter(status="success").exists():
            raise serializers.ValidationError("Payment হয়ে গেছে, refund এর জন্য যোগাযোগ করুন।")
        for part in parts:
            if part.status != "cancelled":
                cancel_vendor_order(part)
        order.status = "cancelled"
        order.save(update_fields=["status"])
        return Response(self.get_serializer(order).data)


class VendorSideSerializer(VendorOrderSerializer):
    order_number = serializers.CharField(source="order.order_number", read_only=True)
    full_name = serializers.CharField(source="order.full_name", read_only=True)
    phone = serializers.CharField(source="order.phone", read_only=True)
    address = serializers.CharField(source="order.address", read_only=True)

    class Meta(VendorOrderSerializer.Meta):
        fields = VendorOrderSerializer.Meta.fields + [
            "order_number", "full_name", "phone", "address"
        ]


class VendorOrderViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin,
                         GenericViewSet):
    serializer_class = VendorSideSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = DefaultPagination

    def get_queryset(self):
        return VendorOrder.objects.filter(
            store__user=self.request.user
        ).order_by("-created_at")

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def set_status(self, request, pk=None):
        part = self.get_object()
        order = Order.objects.select_for_update().get(pk=part.order_id)
        part.refresh_from_db()
        new = request.data.get("status")
        if new not in NEXT.get(part.status, []):
            raise serializers.ValidationError("এই status দেওয়া যাবে না।")

        if new == "cancelled":
            cancel_vendor_order(part)
            order.total_amount -= part.subtotal
        else:
            part.status = new
            part.save(update_fields=["status"])

        active = set(
            order.vendor_orders.exclude(status="cancelled")
            .values_list("status", flat=True)
        )
        if not active:
            order.status = "cancelled"
        elif active == {"delivered"}:
            order.status = "delivered"
        order.save(update_fields=["status", "total_amount"])
        return Response(self.get_serializer(part).data)