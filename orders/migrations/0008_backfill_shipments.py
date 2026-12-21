from decimal import ROUND_HALF_UP, Decimal

from django.db import migrations
from django.db.models import F

CENT = Decimal("0.01")


def allocate(total, weights):
    """total-কে weights-এর অনুপাতে ভাগ; শেষ ভাগে বাকিটা, তাই যোগফল হুবহু total"""
    total = Decimal(total)
    weight_sum = sum(weights)
    if total <= 0 or weight_sum <= 0:
        return [Decimal("0.00")] * len(weights)
    shares, used = [], Decimal("0.00")
    for index, weight in enumerate(weights):
        if index == len(weights) - 1:
            share = total - used
        else:
            share = (total * weight / weight_sum).quantize(CENT, rounding=ROUND_HALF_UP)
        share = min(max(share, Decimal("0.00")), total - used)
        shares.append(share)
        used += share
    return shares


def forwards(apps, schema_editor):
    Order = apps.get_model("orders", "Order")
    VendorOrder = apps.get_model("orders", "VendorOrder")

    # পুরনো "accepted" এখন "confirmed"
    VendorOrder.objects.filter(status="accepted").update(status="confirmed")
    # Order Place-এর সময়ের মোট (পুরনো order-এ যা আছে তা-ই)
    Order.objects.update(placed_total_amount=F("total_amount"))

    # পুরনো order-এর ছাড় ও ডেলিভারি ফি চালু Shipment-গুলোতে subtotal-এর অনুপাতে ভাগ
    for order in Order.objects.filter(discount_amount__gt=0) | Order.objects.filter(delivery_fee__gt=0):
        parts = list(
            VendorOrder.objects.filter(order=order).exclude(status="cancelled").order_by("id")
        )
        if not parts:
            continue
        weights = [part.subtotal for part in parts]
        discounts = allocate(order.discount_amount, weights)
        fees = allocate(order.delivery_fee, weights)
        for part, discount, fee in zip(parts, discounts, fees):
            VendorOrder.objects.filter(pk=part.pk).update(
                discount_amount=discount, delivery_charge=fee)


def backwards(apps, schema_editor):
    VendorOrder = apps.get_model("orders", "VendorOrder")
    VendorOrder.objects.filter(status="confirmed").update(status="accepted")


class Migration(migrations.Migration):
    dependencies = [("orders", "0007_shipment_lifecycle")]
    operations = [migrations.RunPython(forwards, backwards)]
