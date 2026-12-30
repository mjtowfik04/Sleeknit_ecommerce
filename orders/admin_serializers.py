from django.utils import timezone
from phonenumber_field.serializerfields import PhoneNumberField
from rest_framework import serializers

from payments.models import Payment

from .models import Coupon, Order, OrderItem, ShipmentStatusHistory, VendorOrder
from .pricing import coupon_state


class AdminPaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Payment
        fields = ["id", "method", "status", "amount", "refund_amount",
                  "transaction_id", "created_at"]


class AdminItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderItem
        fields = ["id", "product", "product_name", "size", "sku",
                  "variant_label", "price", "quantity", "subtotal"]


class AdminHistorySerializer(serializers.ModelSerializer):
    class Meta:
        model = ShipmentStatusHistory
        fields = ["from_status", "to_status", "actor", "actor_role", "note", "created_at"]


class AdminVendorOrderSerializer(serializers.ModelSerializer):
    store_id = serializers.IntegerField(read_only=True)
    store_name = serializers.CharField(source="store.business_name", read_only=True)
    items = AdminItemSerializer(many=True, read_only=True)
    courier_name = serializers.CharField(source="courier.name", read_only=True, default="")
    total = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    history = AdminHistorySerializer(many=True, read_only=True)

    class Meta:
        model = VendorOrder
        fields = ["id", "store_id", "store_name", "status", "subtotal",
                  "discount_amount", "delivery_charge", "total",
                  "courier_name", "tracking_number", "cancel_reason",
                  "cancel_requested_at", "cancel_requested_by", "cancel_request_reason",
                  "delivered_at", "items", "history"]


class AdminShipmentListSerializer(serializers.ModelSerializer):
    """Admin-এর Shipment তালিকা (cancel অনুরোধের queue সহ)"""
    order_number = serializers.CharField(source="order.order_number", read_only=True)
    order_id = serializers.IntegerField(read_only=True)
    store_name = serializers.CharField(source="store.business_name", read_only=True)
    customer_name = serializers.CharField(source="order.full_name", read_only=True)
    district = serializers.CharField(source="order.district", read_only=True)
    total = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)

    class Meta:
        model = VendorOrder
        fields = ["id", "order_id", "order_number", "store_id", "store_name",
                  "customer_name", "district", "status", "subtotal",
                  "delivery_charge", "total", "tracking_number",
                  "cancel_requested_at", "cancel_requested_by",
                  "cancel_request_reason", "created_at"]


class AdminOrderEditSerializer(serializers.ModelSerializer):
    """Admin শুধু যোগাযোগের তথ্য শুধরাতে পারে। দাম, ছাড়, ডেলিভারি চার্জ ও জেলা বদলানো যায় না
    (জেলা বদলালে চার্জ বদলে যেত; চার্জ snapshot)।"""
    phone = PhoneNumberField(region="BD", required=False)

    class Meta:
        model = Order
        fields = ["full_name", "phone", "address"]


class AdminCustomerSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    email = serializers.EmailField()


class AdminOrderListSerializer(serializers.ModelSerializer):
    customer = AdminCustomerSerializer(read_only=True)
    payment_status = serializers.SerializerMethodField()
    payment_method = serializers.SerializerMethodField()
    stores = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = ["id", "order_number", "customer", "full_name", "phone", "status",
                  "payment_status", "payment_method", "stores", "total_amount",
                  "is_archived", "created_at"]

    def _latest_payment(self, order):
        payments = sorted(order.payments.all(), key=lambda p: p.id)
        # সফল থাকলে সেটাই, নইলে সর্বশেষটা
        return next((p for p in payments if p.status == "success"), payments[-1] if payments else None)

    def get_payment_status(self, order):
        payment = self._latest_payment(order)
        return payment.status if payment else "none"

    def get_payment_method(self, order):
        payment = self._latest_payment(order)
        return payment.method if payment else None

    def get_stores(self, order):
        return sorted({v.store.business_name for v in order.vendor_orders.all()})


class AdminOrderDetailSerializer(AdminOrderListSerializer):
    vendor_orders = AdminVendorOrderSerializer(many=True, read_only=True)
    payments = AdminPaymentSerializer(many=True, read_only=True)

    class Meta(AdminOrderListSerializer.Meta):
        fields = AdminOrderListSerializer.Meta.fields + [
            "address", "district", "is_inside_dhaka", "subtotal", "discount_amount",
            "delivery_fee", "placed_total_amount", "archived_at",
            "coupon_code", "vendor_orders", "payments",
        ]


class AdminCouponSerializer(serializers.ModelSerializer):
    status = serializers.SerializerMethodField()
    is_expired = serializers.SerializerMethodField()

    class Meta:
        model = Coupon
        fields = ["id", "code", "description", "discount_type", "value",
                  "min_order_amount", "max_discount", "starts_at", "expires_at",
                  "usage_limit", "per_user_limit", "used_count", "is_active",
                  "status", "is_expired", "created_at"]

    def get_status(self, coupon) -> str:
        return coupon_state(coupon, self.context.get("now"))

    def get_is_expired(self, coupon) -> bool:
        now = self.context.get("now") or timezone.now()
        return bool(coupon.expires_at and now >= coupon.expires_at)
