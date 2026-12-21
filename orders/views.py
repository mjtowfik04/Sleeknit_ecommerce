from decimal import Decimal

import phonenumbers
from django.db import transaction
from rest_framework import mixins, serializers
from rest_framework import status as http
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework.viewsets import GenericViewSet

from cart.models import Cart
from delivery.models import delivery_charge_for
from products.paginations import DefaultPagination
from vendors.models import Store

from . import pricing, services
from .models import Order, VendorOrder
from .serializers import (
    CancelRequestSerializer, OrderSerializer, QuoteSerializer,
    ShipmentDetailSerializer, ShipmentStatusInputSerializer,
    TrackOrderSerializer, TrackRequestSerializer, VendorOrderSerializer,
)


class OrderViewSet(mixins.CreateModelMixin, mixins.ListModelMixin,
                   mixins.RetrieveModelMixin, GenericViewSet):
    serializer_class = OrderSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = DefaultPagination

    def get_queryset(self):
        return (
            Order.objects.filter(customer=self.request.user)
            .prefetch_related("vendor_orders__items", "vendor_orders__store",
                              "vendor_orders__courier")
            .order_by("-created_at")
        )

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def cancel(self, request, pk=None):
        """শুধু এখনো কিছু শুরু হয়নি ও টাকা দেওয়া হয়নি এমন order নিজে cancel করা যায়।
        Admin confirm করার পর বা টাকা দেওয়ার পর Cancel Request করতে হয়
        (POST /my/shipments/{id}/cancel-request/)।"""
        order = Order.objects.select_for_update().get(pk=self.get_object().pk)
        parts = list(order.vendor_orders.select_for_update())
        if order.status != "pending" or any(
            p.status not in ["pending", "cancelled"] for p in parts
        ):
            raise serializers.ValidationError("এই order আর cancel করা যাবে না।")
        if order.payments.filter(status="success").exists():
            raise serializers.ValidationError("Payment হয়ে গেছে, refund এর জন্য যোগাযোগ করুন।")
        services.cancel_shipments(
            order, [p for p in parts if p.status != "cancelled"],
            reason="Customer cancelled", actor=request.user,
            role=services.CUSTOMER, request=request,
        )
        order.refresh_from_db()
        return Response(self.get_serializer(order).data)


class MyShipmentViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin,
                        GenericViewSet):
    """Customer নিজের প্রতিটি Shipment-এর Status আলাদাভাবে দেখে (/my/shipments/)।
    অন্যের Shipment-এর ID দিলে 404।"""
    serializer_class = ShipmentDetailSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = DefaultPagination

    def get_queryset(self):
        return (
            VendorOrder.objects.filter(order__customer=self.request.user)
            .select_related("order", "store", "courier")
            .prefetch_related("items", "history")
            .order_by("-id")
        )

    @action(detail=True, methods=["post"], url_path="cancel-request")
    def cancel_request(self, request, pk=None):
        """Shipment PROCESSING-এর আগে Admin-কে cancel অনুরোধ"""
        shipment = self.get_object()
        body = CancelRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        services.request_cancellation(
            shipment.pk, actor=request.user, role=services.CUSTOMER,
            reason=body.validated_data["reason"], request=request,
        )
        shipment.refresh_from_db()
        return Response(self.get_serializer(shipment).data)


class VendorSideSerializer(VendorOrderSerializer):
    order_number = serializers.CharField(source="order.order_number", read_only=True)
    full_name = serializers.CharField(source="order.full_name", read_only=True)
    phone = serializers.CharField(source="order.phone", read_only=True)
    address = serializers.CharField(source="order.address", read_only=True)
    district = serializers.CharField(source="order.district", read_only=True)

    class Meta(VendorOrderSerializer.Meta):
        fields = VendorOrderSerializer.Meta.fields + [
            "order_number", "full_name", "phone", "address", "district"
        ]


class HasActiveStore(BasePermission):
    """order-এ কাজ (status বদল, cancel অনুরোধ) করতে দোকান active (approved) থাকতে হবে।
    suspended/pending হলে 403।"""
    message = "আপনার দোকান সক্রিয় নেই (suspended বা অনুমোদনের অপেক্ষায়), তাই order-এ কাজ করা যাবে না।"

    def has_permission(self, request, view):
        return Store.objects.filter(user=request.user, is_active=True).exists()


class VendorOrderViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin,
                         GenericViewSet):
    """Vendor শুধু নিজের Store-এর Shipment দেখে। লেখা যায় শুধু status (ও tracking) —
    CONFIRMED→PROCESSING→SHIPPED। Cancel/মূল তথ্য বদল নেই; cancel লাগলে Admin-কে অনুরোধ।"""
    serializer_class = VendorSideSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = DefaultPagination

    def get_permissions(self):
        # দেখা (list/retrieve) সবসময় চলে; কাজ করা চলে শুধু active দোকানে
        if self.action in ("status", "set_status", "cancel_request"):
            return [IsAuthenticated(), HasActiveStore()]
        return super().get_permissions()

    def get_queryset(self):
        queryset = (
            VendorOrder.objects.filter(store__user=self.request.user)
            .select_related("order", "store", "courier")
            .prefetch_related("items")
            .order_by("-created_at")
        )
        status = self.request.query_params.get("status")
        if status:
            queryset = queryset.filter(status=status)
        return queryset

    def _change(self, request):
        shipment = self.get_object()
        body = ShipmentStatusInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        services.change_shipment_status(
            shipment.pk, data["status"], actor=request.user, role=services.VENDOR,
            request=request, note=body.note_text(),
            tracking_number=data.get("tracking_number", ""), courier=data.get("courier"),
        )
        shipment = self.get_queryset().get(pk=shipment.pk)
        return Response(self.get_serializer(shipment).data)

    @action(detail=True, methods=["patch", "post"])
    def status(self, request, pk=None):
        return self._change(request)

    @action(detail=True, methods=["post"])
    def set_status(self, request, pk=None):
        """পুরনো পথ (আগের ক্লায়েন্টের জন্য), /status/-এর সমান"""
        return self._change(request)

    @action(detail=True, methods=["post"], url_path="cancel-request")
    def cancel_request(self, request, pk=None):
        shipment = self.get_object()
        body = CancelRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        services.request_cancellation(
            shipment.pk, actor=request.user, role=services.VENDOR,
            reason=body.validated_data["reason"], request=request,
        )
        return Response(self.get_serializer(self.get_queryset().get(pk=shipment.pk)).data)


# ---------------------------------------------------------------------------
# Checkout quote: প্রতি Shipment-এর আলাদা ডেলিভারি চার্জসহ হিসাব (Order তৈরি হয় না)
# ---------------------------------------------------------------------------
def build_quote(user, district, coupon_code=""):
    cart = Cart.objects.filter(user=user).first()
    items = list(cart.items.select_related("product__store", "variant")) if cart else []
    if not items:
        raise serializers.ValidationError("আপনার cart খালি।")

    groups = {}
    for item in items:
        group = groups.setdefault(
            item.product.store_id,
            {"store_id": item.product.store_id,
             "store_name": item.product.store.business_name, "subtotal": Decimal("0")},
        )
        group["subtotal"] += item.subtotal
    shipments = list(groups.values())
    subtotal = sum((g["subtotal"] for g in shipments), Decimal("0"))

    discount = Decimal("0.00")
    code = None
    if (coupon_code or "").strip():
        try:
            coupon, discount = pricing.validate_coupon(coupon_code, user, subtotal)
        except pricing.CouponError as error:
            raise serializers.ValidationError({"coupon_code": str(error)})
        code = coupon.code

    charge = delivery_charge_for(district)
    for group, share in zip(shipments, pricing.allocate(discount, [g["subtotal"] for g in shipments])):
        group["discount"] = share
        group["delivery_charge"] = charge
        group["total"] = group["subtotal"] - share + charge
    delivery_total = charge * len(shipments)
    return {
        "district": district,
        "coupon_code": code,
        "shipments": shipments,
        "subtotal": subtotal,
        "discount_amount": discount,
        "delivery_fee": delivery_total,
        "total_amount": subtotal - discount + delivery_total,
    }


def money_strings(value):
    if isinstance(value, dict):
        return {k: money_strings(v) for k, v in value.items()}
    if isinstance(value, list):
        return [money_strings(v) for v in value]
    return str(value) if isinstance(value, Decimal) else value


class CheckoutQuoteView(APIView):
    """POST /checkout/quote/ {district, coupon_code?} — cart থেকে হিসাব; Checkout পাতায় প্রতি
    Shipment-এর চার্জ আলাদা দেখানোর জন্য। Order Place-এর সময় একই হিসাব চলে।"""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        body = QuoteSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        quote = build_quote(
            request.user, body.validated_data["district"],
            body.validated_data.get("coupon_code", ""),
        )
        return Response(money_strings(quote))


# ---------------------------------------------------------------------------
# কুপন যাচাই: ছাড় হিসাব হয় ইউজারের নিজের cart থেকে, ক্লায়েন্টের অঙ্ক থেকে না
# ---------------------------------------------------------------------------
class CouponValidateView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "coupon"

    def post(self, request):
        cart = Cart.objects.filter(user=request.user).first()
        items = list(cart.items.select_related("product", "variant")) if cart else []
        subtotal = sum((item.subtotal for item in items), Decimal("0"))
        try:
            coupon, discount = pricing.validate_coupon(
                request.data.get("code"), request.user, subtotal
            )
        except pricing.CouponError as error:
            return Response({"valid": False, "error": str(error)}, status=400)

        after_discount = subtotal - discount
        body = {
            "valid": True, "code": coupon.code, "subtotal": str(subtotal),
            "discount_amount": str(discount), "total_after_discount": str(after_discount),
        }
        # district দিলে প্রতি Shipment-এর ডেলিভারি চার্জসহ মোটও (ঐচ্ছিক)
        from delivery.districts import normalize_district
        district = normalize_district(request.data.get("district"))
        if district:
            shipments = len({item.product.store_id for item in items})
            fee = delivery_charge_for(district) * shipments
            body.update(delivery_fee=str(fee), total=str(after_discount + fee))
        return Response(body)


# ---------------------------------------------------------------------------
# অতিথির অর্ডার ট্র্যাকিং: অর্ডার নম্বর + অর্ডারের ফোন দুটোই মিলতে হবে
# ---------------------------------------------------------------------------
def normalize_phone(value):
    try:
        number = phonenumbers.parse(str(value), "BD")
        return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)
    except phonenumbers.NumberParseException:
        return str(value).strip()


class TrackOrderView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "track"

    NOT_FOUND = {"error": "Order পাওয়া যায়নি।"}

    def post(self, request):
        data = TrackRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        number = data.validated_data["order_number"].strip().upper()
        phone = normalize_phone(data.validated_data["phone"])

        order = (
            Order.objects.filter(order_number=number)
            .prefetch_related("vendor_orders__items", "vendor_orders__store",
                              "vendor_orders__courier", "payments")
            .first()
        )
        # নম্বর ভুল আর ফোন ভুল — একই উত্তর, তাই কোনটা ঠিক ছিল বোঝা যায় না
        if not order or normalize_phone(order.phone) != phone:
            return Response(self.NOT_FOUND, status=http.HTTP_404_NOT_FOUND)
        return Response(TrackOrderSerializer(order).data)
