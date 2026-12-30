"""কুপন ও ডেলিভারি ফি — সব হিসাব server-এ, ক্লায়েন্টের পাঠানো কোনো সংখ্যা বিশ্বাস করা হয় না।"""
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import F
from django.utils import timezone

from .models import Coupon, CouponRedemption

CENT = Decimal("0.01")


class CouponError(Exception):
    pass


def money(value):
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def coupon_state(coupon, now=None):
    """inactive | scheduled | expired | exhausted | active (এই ক্রমে)"""
    now = now or timezone.now()
    if not coupon.is_active:
        return "inactive"
    if coupon.starts_at and now < coupon.starts_at:
        return "scheduled"
    if coupon.expires_at and now >= coupon.expires_at:
        return "expired"
    if coupon.usage_limit is not None and coupon.used_count >= coupon.usage_limit:
        return "exhausted"
    return "active"


STATE_ERRORS = {
    "inactive": "এই কুপন ব্যবহার করা যাবে না।",
    "scheduled": "এই কুপন এখনো চালু হয়নি।",
    "expired": "এই কুপনের মেয়াদ শেষ।",
    "exhausted": "এই কুপনের ব্যবহারের সীমা শেষ।",
}


def validate_coupon(code, user, subtotal, lock=False):
    """(coupon, discount) ফেরত দেয়, নইলে CouponError। lock=True হলে row lock (order তৈরির সময়)"""
    code = (code or "").strip().upper()
    if not code:
        raise CouponError("কুপন কোড দিন।")
    queryset = Coupon.objects.select_for_update() if lock else Coupon.objects
    coupon = queryset.filter(code=code).first()
    # অজানা কোড ও নিষ্ক্রিয় কোডের একই উত্তর: কোড অনুমান করে খোঁজা কঠিন
    state = coupon_state(coupon) if coupon else "inactive"
    if state != "active":
        raise CouponError(STATE_ERRORS[state])
    used_by_user = CouponRedemption.objects.filter(
        coupon=coupon, user=user, released=False
    ).count()
    if used_by_user >= coupon.per_user_limit:
        raise CouponError("আপনি এই কুপন আগেই ব্যবহার করেছেন।")
    if subtotal <= 0:
        raise CouponError("cart খালি।")
    if subtotal < coupon.min_order_amount:
        raise CouponError(f"কুপনের জন্য ন্যূনতম অর্ডার {coupon.min_order_amount} টাকা।")

    if coupon.discount_type == Coupon.Type.PERCENT:
        discount = money(subtotal * min(coupon.value, Decimal("100")) / Decimal("100"))
        if coupon.max_discount is not None:
            discount = min(discount, coupon.max_discount)
    else:
        discount = money(coupon.value)
    discount = min(discount, subtotal)  # মোট কখনো ঋণাত্মক হবে না
    if discount <= 0:
        raise CouponError("এই কুপনে কোনো ছাড় পাওয়া যাচ্ছে না।")
    return coupon, discount


def allocate(total, weights):
    """total-কে weights-এর অনুপাতে ভাগ করে। শেষ ভাগে বাকিটা যায়, তাই যোগফল হুবহু total
    (রাউন্ডিংয়ে এক পয়সাও জমে না বা হারায় না)। কোনো ভাগ তার সীমার বেশি হয় না।"""
    total = Decimal(total)
    weight_sum = sum(weights)
    if total <= 0 or weight_sum <= 0:
        return [Decimal("0.00")] * len(weights)
    shares, used = [], Decimal("0.00")
    for index, weight in enumerate(weights):
        if index == len(weights) - 1:
            share = total - used
        else:
            share = money(total * weight / weight_sum)
        share = min(max(share, Decimal("0.00")), total - used)
        shares.append(share)
        used += share
    return shares


def release_coupon(order):
    """order cancel হলে কুপনের ব্যবহার ফেরত (per-user ও মোট সীমা দুটোই)"""
    redemption = (
        CouponRedemption.objects.select_for_update()
        .filter(order=order, released=False).first()
    )
    if not redemption:
        return
    redemption.released = True
    redemption.save(update_fields=["released"])
    Coupon.objects.filter(pk=redemption.coupon_id, used_count__gt=0).update(
        used_count=F("used_count") - 1
    )
