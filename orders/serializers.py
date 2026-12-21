from decimal import Decimal

from django.db import transaction
from django.db.models import F
from rest_framework import serializers
from phonenumber_field.serializerfields import PhoneNumberField
from cart.models import Cart
from delivery.districts import normalize_district
from delivery.models import Courier, delivery_charge_for, is_inside_dhaka
from products.models import Product, ProductVariant
from . import pricing
from .models import (
    Coupon, CouponRedemption, Order, OrderItem, ShipmentStatusHistory,
    VendorOrder,
)


class OrderItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderItem
        fields = ["id", "product", "product_name", "size",
                  "variant", "sku", "variant_label", "options",
                  "price", "quantity", "subtotal"]


class VendorOrderSerializer(serializers.ModelSerializer):
    """Shipment (প্রতি Vendor-এর অংশ): পণ্য, ছাড়ের ভাগ, নিজস্ব ডেলিভারি চার্জ, tracking"""
    items = OrderItemSerializer(many=True, read_only=True)
    store_name = serializers.CharField(source="store.business_name", read_only=True)
    courier_name = serializers.CharField(source="courier.name", read_only=True, default="")
    total = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    cancel_requested = serializers.SerializerMethodField()

    class Meta:
        model = VendorOrder
        fields = ["id", "store", "store_name", "status", "subtotal",
                  "discount_amount", "delivery_charge", "total",
                  "courier_name", "tracking_number", "cancel_requested", "items"]

    def get_cancel_requested(self, obj) -> bool:
        return obj.cancel_requested_at is not None and obj.status != "cancelled"


class ShipmentHistorySerializer(serializers.ModelSerializer):
    class Meta:
        model = ShipmentStatusHistory
        fields = ["from_status", "to_status", "actor_role", "note", "created_at"]


class ShipmentDetailSerializer(VendorOrderSerializer):
    """Customer-এর /my/shipments/{id}/ : status-এর পুরো timeline সহ"""
    order_number = serializers.CharField(source="order.order_number", read_only=True)
    history = ShipmentHistorySerializer(many=True, read_only=True)

    class Meta(VendorOrderSerializer.Meta):
        fields = VendorOrderSerializer.Meta.fields + [
            "order_number", "delivered_at", "cancel_reason", "history"]


class OrderSerializer(serializers.ModelSerializer):
    vendor_orders = VendorOrderSerializer(many=True, read_only=True)
    phone = PhoneNumberField(region="BD")
    coupon_code = serializers.CharField(
        required=False, allow_blank=True, max_length=50
    )
    # structured জেলা: ঢাকার ভিতরে/বাইরে এখান থেকেই ঠিক হয় (free text address থেকে না)
    district = serializers.CharField(max_length=100)

    class Meta:
        model = Order
        fields = ["id", "order_number", "full_name", "phone", "address",
                  "district", "is_inside_dhaka", "coupon_code",
                  "subtotal", "discount_amount", "delivery_fee",
                  "total_amount", "placed_total_amount", "status",
                  "vendor_orders", "created_at"]
        read_only_fields = ["order_number", "subtotal", "discount_amount",
                            "delivery_fee", "total_amount", "placed_total_amount",
                            "is_inside_dhaka", "status"]

    def validate_district(self, value):
        district = normalize_district(value)
        if district is None:
            raise serializers.ValidationError("অচেনা জেলা। তালিকা থেকে বেছে নিন।")
        return district

    @transaction.atomic
    def create(self, validated_data):
        user = self.context["request"].user
        # একই cart থেকে দুইবার order আটকাতে lock
        cart = Cart.objects.select_for_update().filter(user=user).first()
        items = list(cart.items.select_related("product__store", "size", "variant")) if cart else []
        if not items:
            raise serializers.ValidationError("আপনার cart খালি।")

        # ক্লায়েন্টের শুধু কুপন কোড ও জেলা; টাকার অঙ্ক সব নিচে server-এ হিসাব হয়
        coupon_code = (validated_data.pop("coupon_code", "") or "").strip()
        district = validated_data["district"]

        order = Order.objects.create(
            customer=user, is_inside_dhaka=is_inside_dhaka(district), **validated_data)
        vendor_orders = {}

        for item in items:
            product = item.product
            live = dict(
                status="approved", is_active=True, store__is_active=True,
            )
            if item.variant_id:
                # variant-এর নিজস্ব stock থেকে কাটা হয়
                updated = ProductVariant.objects.filter(
                    pk=item.variant_id, is_active=True,
                    stock__gte=item.quantity,
                    product__status="approved", product__is_active=True,
                    product__store__is_active=True,
                ).update(stock=F("stock") - item.quantity)
            else:
                updated = Product.objects.filter(
                    pk=product.pk, stock__gte=item.quantity, **live,
                ).update(stock=F("stock") - item.quantity)
            if not updated:
                label = f"{product.name} ({item.variant.label})" if item.variant_id else product.name
                raise serializers.ValidationError(f"{label} এখন পাওয়া যাচ্ছে না।")

            # প্রতিটা দোকানের জন্য একটা VendorOrder
            vendor_order = vendor_orders.get(product.store_id)
            if not vendor_order:
                vendor_order = VendorOrder.objects.create(
                    order=order, store=product.store,
                    delivery_charge=delivery_charge_for(district),  # প্রতি Shipment-এ আলাদা, snapshot
                )
                vendor_orders[product.store_id] = vendor_order
                ShipmentStatusHistory.objects.create(
                    shipment=vendor_order, from_status="", to_status="pending",
                    actor=user, actor_role="customer", note="Order placed",
                )

            variant = item.variant
            price = variant.final_price if variant else product.final_price
            subtotal = price * item.quantity
            # size থাকলে "size - value", না থাকলে খালি
            size_text = (
                " - ".join(p for p in (item.size.size, item.size.value) if p)
                if item.size else ""
            )
            OrderItem.objects.create(
                vendor_order=vendor_order, product=product,
                product_name=product.name,
                size=size_text,
                variant=variant,
                sku=variant.sku if variant else product.sku,
                variant_label=variant.label if variant else "",
                options=variant.options if variant else {},
                price=price, quantity=item.quantity, subtotal=subtotal,
            )
            vendor_order.subtotal += subtotal
            order.subtotal += subtotal

        shipments = list(vendor_orders.values())
        discount = Decimal("0.00")
        if coupon_code:
            try:
                coupon, discount = pricing.validate_coupon(
                    coupon_code, user, order.subtotal, lock=True
                )
            except pricing.CouponError as error:
                # atomic তাই stock কাটাও ফেরত যায়
                raise serializers.ValidationError({"coupon_code": str(error)})
            CouponRedemption.objects.create(coupon=coupon, user=user, order=order)
            Coupon.objects.filter(pk=coupon.pk).update(used_count=F("used_count") + 1)
            order.coupon, order.coupon_code = coupon, coupon.code

        # ছাড় ও ডেলিভারি চার্জ Shipment-ওয়ারি snapshot: পরে একটা Shipment বাতিল হলে
        # শুধু তার নিজের অংশ ফেরত যায়
        for shipment, share in zip(
            shipments, pricing.allocate(discount, [v.subtotal for v in shipments])
        ):
            shipment.discount_amount = share
            shipment.save(update_fields=["subtotal", "discount_amount"])

        order.discount_amount = discount
        order.delivery_fee = sum((v.delivery_charge for v in shipments), Decimal("0.00"))
        order.total_amount = order.subtotal - discount + order.delivery_fee
        order.placed_total_amount = order.total_amount
        order.save(update_fields=[
            "subtotal", "discount_amount", "delivery_fee", "total_amount",
            "placed_total_amount", "coupon", "coupon_code",
        ])
        cart.items.all().delete()
        return order


class TrackItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderItem
        fields = ["product_name", "size", "variant_label", "quantity", "price", "subtotal"]


class TrackVendorOrderSerializer(serializers.ModelSerializer):
    store_name = serializers.CharField(source="store.business_name", read_only=True)
    courier_name = serializers.CharField(source="courier.name", read_only=True, default="")
    items = TrackItemSerializer(many=True, read_only=True)

    class Meta:
        model = VendorOrder
        fields = ["store_name", "status", "delivery_charge",
                  "courier_name", "tracking_number", "items"]


class TrackOrderSerializer(serializers.ModelSerializer):
    """অতিথির জন্য সীমিত তথ্য: ঠিকানা, ফোন, ইমেইল, ID কিছুই নেই"""
    vendor_orders = TrackVendorOrderSerializer(many=True, read_only=True)
    payment_status = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = ["order_number", "status", "payment_status", "created_at",
                  "subtotal", "discount_amount",
                  "delivery_fee", "total_amount", "vendor_orders"]

    def get_payment_status(self, order):
        payments = list(order.payments.all())
        if any(p.status == "success" for p in payments):
            return "paid"
        if any(p.method == "cod" and p.status == "pending" for p in payments):
            return "cash_on_delivery"
        return "unpaid"


class TrackRequestSerializer(serializers.Serializer):
    order_number = serializers.CharField(max_length=30)
    phone = serializers.CharField(max_length=20)

class ShipmentStatusInputSerializer(serializers.Serializer):
    """Vendor/Admin-এর status বদলের body: শুধু এই কয়েকটা ফিল্ড লেখা যায়, মূল তথ্য না"""
    status = serializers.ChoiceField(choices=VendorOrder.Status.choices)
    tracking_number = serializers.CharField(required=False, allow_blank=True, max_length=100)
    courier = serializers.PrimaryKeyRelatedField(
        queryset=Courier.objects.filter(is_active=True), required=False, allow_null=True)
    note = serializers.CharField(required=False, allow_blank=True, max_length=500)
    reason = serializers.CharField(required=False, allow_blank=True, max_length=500)  # cancel-এর কারণ

    def note_text(self):
        data = self.validated_data
        return data.get("reason") or data.get("note") or ""


class CancelRequestSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500)


class QuoteSerializer(serializers.Serializer):
    district = serializers.CharField(max_length=100)
    coupon_code = serializers.CharField(required=False, allow_blank=True, max_length=50)

    def validate_district(self, value):
        district = normalize_district(value)
        if district is None:
            raise serializers.ValidationError("অচেনা জেলা। তালিকা থেকে বেছে নিন।")
        return district
