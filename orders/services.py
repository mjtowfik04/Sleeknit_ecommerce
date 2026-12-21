"""Shipment-এর Status লাইফসাইকেল: কে কোন ধাপ করতে পারবে, বাতিলের হিসাব, Audit ও History।

সব Status বদল এই ফাইলের ভেতর দিয়ে যায়, যাতে নিয়ম ও Audit এক জায়গায় থাকে।
(requirements §6.4 — Vendor Transition-এ Server-side Validation বাধ্যতামূলক)
"""
from decimal import Decimal

from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

from auditlog import service as audit
from products.models import Product, ProductVariant

from . import pricing
from .models import Order, ShipmentStatusHistory, VendorOrder

ADMIN, VENDOR, CUSTOMER, SYSTEM = "admin", "vendor", "customer", "system"

PENDING, CONFIRMED, PROCESSING = "pending", "confirmed", "processing"
SHIPPED, DELIVERED, CANCELLED = "shipped", "delivered", "cancelled"
RETURN_REQUESTED, RETURNED = "return_requested", "returned"

# (থেকে, তে) -> কারা করতে পারবে। cancel আলাদা: নিচে CANCELLABLE
TRANSITIONS = {
    (PENDING, CONFIRMED): {ADMIN},
    (CONFIRMED, PROCESSING): {VENDOR, ADMIN},
    (PROCESSING, SHIPPED): {VENDOR, ADMIN},
    (SHIPPED, DELIVERED): {ADMIN},  # Courier Webhook এলে স্বয়ংক্রিয় (পরের phase)
}
CANCELLABLE = {PENDING, CONFIRMED, PROCESSING, SHIPPED}
DELIVERED_LIKE = {DELIVERED, RETURN_REQUESTED, RETURNED}
TERMINAL_ORDER = {
    Order.Status.DELIVERED, Order.Status.CANCELLED,
    Order.Status.COMPLETED_WITH_CANCELLATION,
}
# Customer/Vendor সরাসরি cancel করতে পারে না, Admin-কে অনুরোধ পাঠায় — কোন ধাপ পর্যন্ত
CANCEL_REQUEST_FROM = {
    CUSTOMER: {PENDING, CONFIRMED},                 # PROCESSING-এর আগে
    VENDOR: {PENDING, CONFIRMED, PROCESSING},
}
PRE_SHIPPING_ORDER = [PENDING, CONFIRMED, PROCESSING]


# ---------------------------------------------------------------------------
# Main Order-এর Status (Shipment থেকে হিসাব) — requirements §6.5
# ---------------------------------------------------------------------------
def derive_order_status(statuses):
    """
    * সব Shipment cancelled -> cancelled
    * বাতিল বাদে সবাই একই ধাপে -> সেই ধাপ (delivered হলে, কিছু বাতিল থাকলে
      completed_with_cancellation)
    * মিশ্র: কেউ delivered থাকলে partially_delivered, নইলে কেউ shipped থাকলে partially_shipped,
      নইলে (pending/confirmed/processing-এর মিশ্রণ) সবচেয়ে পেছনের ধাপ
    return_requested/returned-কে delivered ধরা হয় (আগে delivered হয়েছিল)।
    """
    statuses = list(statuses)
    if not statuses:
        return Order.Status.PENDING
    active = [s for s in statuses if s != CANCELLED]
    if not active:
        return Order.Status.CANCELLED
    had_cancel = len(active) != len(statuses)

    if all(s in DELIVERED_LIKE for s in active):
        return (Order.Status.COMPLETED_WITH_CANCELLATION if had_cancel
                else Order.Status.DELIVERED)
    if any(s in DELIVERED_LIKE for s in active):
        return Order.Status.PARTIALLY_DELIVERED
    if all(s == SHIPPED for s in active):
        return Order.Status.SHIPPED
    if any(s == SHIPPED for s in active):
        return Order.Status.PARTIALLY_SHIPPED
    return Order.Status(min(active, key=PRE_SHIPPING_ORDER.index))


# ---------------------------------------------------------------------------
# ভেতরের কাজ
# ---------------------------------------------------------------------------
def restore_stock(shipment):
    for item in shipment.items.all():
        if item.variant_id:
            ProductVariant.objects.filter(pk=item.variant_id).update(
                stock=F("stock") + item.quantity
            )
        elif not item.variant_label:
            # variant-এর অর্ডার কিন্তু variant মুছে গেছে -> প্রোডাক্টের stock বাড়ানো যাবে না
            Product.objects.filter(pk=item.product_id).update(
                stock=F("stock") + item.quantity
            )


def _history(shipment, old, new, actor, role, note):
    ShipmentStatusHistory.objects.create(
        shipment=shipment, from_status=old, to_status=new,
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        actor_role=role, note=note or "",
    )


def _audit_status(shipment, old, new, actor, role, request, note, extra=None):
    audit.record(
        "shipment.status_changed", shipment, actor=actor, request=request, role=role,
        target_type="shipment", reason=note or "",
        before={"status": old}, after={"status": new, **(extra or {})},
    )


def _cancel_one(order, shipment, reason, actor, role, request):
    """এক Shipment বাতিল: stock ফেরত, শুধু এই Shipment-এর অংশ (পণ্য − ছাড়ের ভাগ + ডেলিভারি চার্জ)
    refund-যোগ্য, Order-এর অঙ্ক কমে। order row lock করা থাকতে হবে।"""
    old = shipment.status
    restore_stock(shipment)
    refundable = shipment.total

    order.subtotal = max(order.subtotal - shipment.subtotal, Decimal("0"))
    order.discount_amount = max(order.discount_amount - shipment.discount_amount, Decimal("0"))
    order.delivery_fee = max(order.delivery_fee - shipment.delivery_charge, Decimal("0"))
    order.total_amount = max(order.total_amount - refundable, Decimal("0"))
    order.save(update_fields=["subtotal", "discount_amount", "delivery_fee", "total_amount"])

    paid = order.payments.filter(status="success").first()
    if paid:  # admin এই টাকা ফেরত দেবে
        paid.refund_amount = min(paid.amount, paid.refund_amount + refundable)
        paid.save(update_fields=["refund_amount"])
    order.payments.filter(method="cod", status="pending").update(amount=order.total_amount)

    shipment.status = CANCELLED
    shipment.cancel_reason = reason
    shipment.save(update_fields=["status", "cancel_reason", "updated_at"])
    _history(shipment, old, CANCELLED, actor, role, reason)
    _audit_status(shipment, old, CANCELLED, actor, role, request, reason,
                  {"refundable": str(refundable)})


def recompute_order(order, actor=None, role=SYSTEM, request=None):
    """Shipment-গুলো থেকে Order Status হিসাব করে বসায় এবং তার ফলাফল (কুপন, COD) সামলায়"""
    before = order.status
    new = derive_order_status(order.vendor_orders.values_list("status", flat=True))
    order.status = new
    order.save(update_fields=["status"])

    if new == Order.Status.CANCELLED:
        pricing.release_coupon(order)
        order.payments.filter(status="pending").update(status="failed")
    elif new in (Order.Status.DELIVERED, Order.Status.COMPLETED_WITH_CANCELLATION):
        # COD: Delivery-র সময় টাকা সংগ্রহ হয়, তাই PAID
        order.payments.filter(method="cod", status="pending").update(
            status="success", amount=order.total_amount
        )
    if before != new:
        audit.record(
            "order.status_changed", order, actor=actor, request=request, role=role,
            before={"status": before}, after={"status": new},
        )
    return order


def _lock(shipment_id):
    shipment = VendorOrder.objects.get(pk=shipment_id)
    order = Order.objects.select_for_update().get(pk=shipment.order_id)
    shipment = VendorOrder.objects.select_for_update().get(pk=shipment_id)
    return order, shipment


# ---------------------------------------------------------------------------
# প্রকাশ্য কাজ
# ---------------------------------------------------------------------------
@transaction.atomic
def change_shipment_status(shipment_id, new_status, *, actor, role, request=None,
                           note="", tracking_number="", courier=None):
    """নিয়ম মানা Status বদল। ভুল ধাপ -> 400, ধাপ ঠিক কিন্তু এই role-এর না -> 403"""
    order, shipment = _lock(shipment_id)
    old = shipment.status
    note = (note or "").strip()
    if new_status == old:
        raise serializers.ValidationError("Shipment আগে থেকেই এই status-এ আছে।")

    if new_status == CANCELLED:
        if role not in (ADMIN, SYSTEM):
            raise PermissionDenied(
                "শুধু Admin Shipment cancel করতে পারে। Cancel Request পাঠান।")
        if old not in CANCELLABLE:
            raise serializers.ValidationError("এই Shipment আর cancel করা যাবে না।")
        if not note:
            raise serializers.ValidationError({"reason": "Cancel-এর কারণ লিখতে হবে।"})
        _cancel_one(order, shipment, note, actor, role, request)
        recompute_order(order, actor, role, request)
        return shipment

    allowed = TRANSITIONS.get((old, new_status))
    if allowed is None:
        raise serializers.ValidationError(
            f"'{old}' থেকে '{new_status}'-এ যাওয়া যায় না।")
    if role not in allowed:
        raise PermissionDenied("এই ধাপ আপনি করতে পারবেন না।")

    if new_status == CONFIRMED:
        paid = order.payments.filter(status="success").exists()
        cod = order.payments.filter(method="cod", status="pending").exists()
        if not (paid or cod):
            raise serializers.ValidationError("Payment না হওয়া order confirm করা যাবে না।")

    extra = {}
    if new_status == SHIPPED:
        tracking = (tracking_number or shipment.tracking_number or "").strip()
        if not tracking:
            raise serializers.ValidationError(
                {"tracking_number": "Ship করতে Tracking নম্বর লাগবে।"})
        shipment.tracking_number = tracking
        if courier is not None:
            shipment.courier = courier
        extra = {"tracking_number": tracking,
                 "courier": getattr(shipment.courier, "name", "")}
    if new_status == DELIVERED:
        shipment.delivered_at = timezone.now()

    shipment.status = new_status
    shipment.save()
    _history(shipment, old, new_status, actor, role, note)
    _audit_status(shipment, old, new_status, actor, role, request, note, extra)
    recompute_order(order, actor, role, request)
    return shipment


@transaction.atomic
def request_cancellation(shipment_id, *, actor, role, reason, request=None):
    """Customer/Vendor-এর cancel অনুরোধ (Admin সিদ্ধান্ত নেয়) — Status বদলায় না"""
    order, shipment = _lock(shipment_id)
    reason = (reason or "").strip()
    if not reason:
        raise serializers.ValidationError({"reason": "কারণ লিখুন।"})
    if shipment.status not in CANCEL_REQUEST_FROM[role]:
        raise serializers.ValidationError("এই ধাপে আর cancel অনুরোধ করা যাবে না।")
    if shipment.cancel_requested_at:
        raise serializers.ValidationError("Cancel অনুরোধ আগেই পাঠানো হয়েছে।")
    shipment.cancel_requested_at = timezone.now()
    shipment.cancel_requested_by = role
    shipment.cancel_request_reason = reason
    shipment.save(update_fields=[
        "cancel_requested_at", "cancel_requested_by", "cancel_request_reason", "updated_at"])
    audit.record(
        "shipment.cancel_requested", shipment, actor=actor, request=request, role=role,
        target_type="shipment", reason=reason, after={"status": shipment.status},
    )
    return shipment


def cancel_shipments(order, shipments, *, reason, actor, role, request=None):
    """order lock করা থাকতে হবে। ভেতরের ব্যবহার: Admin order-cancel, Customer-এর unpaid cancel,
    অটো-cancel। (অনুমতি ডাকার জায়গায় যাচাই হয়)"""
    for shipment in shipments:
        _cancel_one(order, shipment, reason, actor, role, request)
    return recompute_order(order, actor, role, request)


@transaction.atomic
def admin_cancel_order(order_id, *, reason, actor, request=None):
    """Admin কারণসহ পুরো Order বাতিল: যেগুলো এখনো cancel করা যায় সেগুলো"""
    reason = (reason or "").strip()
    if not reason:
        raise serializers.ValidationError({"reason": "Cancel-এর কারণ লিখতে হবে।"})
    order = Order.objects.select_for_update().get(pk=order_id)
    open_shipments = list(
        order.vendor_orders.select_for_update().filter(status__in=CANCELLABLE))
    if not open_shipments:
        raise serializers.ValidationError("cancel করার মতো কোনো Shipment নেই।")
    cancel_shipments(order, open_shipments, reason=reason, actor=actor, role=ADMIN, request=request)
    audit.record(
        "order.cancelled", order, actor=actor, request=request, role=ADMIN,
        reason=reason, after={"cancelled_shipments": [s.pk for s in open_shipments]},
    )
    return order
