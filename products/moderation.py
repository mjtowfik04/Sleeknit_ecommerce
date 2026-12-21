"""পণ্য আবার admin-এর review-এ পাঠানোর নিয়ম (requirements §5)।

* approved পণ্যে Title, Category, Description বা Image বদলালে -> আবার pending।
  Stock ও সাধারণ দাম বদলে লাগে না। দাম হঠাৎ ৫০%-এর বেশি বদলালে Admin Alert (Audit Log)।
* rejected পণ্য ভেন্ডর সংশোধন করলে -> pending (সংশোধন যেকোনো ফিল্ডে হতে পারে, যেমন কারণ
  "দাম ভুল" হলে দাম ঠিক করাই সংশোধন), তাই সেখানে আরও ফিল্ড ধরা হয়।
"""
from decimal import Decimal

from django.conf import settings
from django.utils import timezone

from auditlog import service as audit

from .models import Product

# approved পণ্যে বদলালে নতুন করে অনুমোদন লাগে
MODERATED_FIELDS = ("name", "category_id", "description")
# rejected পণ্যে এগুলোও "সংশোধন" ধরা হয়
RESUBMIT_FIELDS = MODERATED_FIELDS + (
    "brand", "price", "has_discount", "discount_percentage",
)
PRICE_ALERT_RATIO = Decimal("0.5")  # ৫০%


def product_snapshot(product, fields=MODERATED_FIELDS):
    return tuple(getattr(product, field) for field in fields)


def requeue_for_review(product, *, only_rejected=False):
    """approved/rejected -> pending। বদল হলে True। একটাই conditional UPDATE, তাই admin-এর
    সমান্তরাল সিদ্ধান্তের সাথে race হয় না। only_rejected=True হলে শুধু rejected পণ্য
    (যেখানে বদলটা approved পণ্যে review লাগানোর মতো না, কিন্তু সংশোধন হিসেবে গণ্য)।"""
    if not settings.PRODUCT_APPROVAL_REQUIRED:
        return False
    statuses = [Product.Status.REJECTED] if only_rejected else [
        Product.Status.APPROVED, Product.Status.REJECTED]
    changed = Product.objects.filter(pk=product.pk, status__in=statuses).update(
        status=Product.Status.PENDING, rejection_reason="",
        updated_at=timezone.now(),
    )
    if changed:  # memory-র object-ও মিলিয়ে দিই, যাতে response-এ নতুন status দেখায়
        product.status = Product.Status.PENDING
        product.rejection_reason = ""
    return bool(changed)


def price_jump_alert(product, old_price, new_price, request=None):
    """দাম ৫০%-এর বেশি বদলালে Admin-এর জন্য Audit Log-এ alert লাইন (Notification পরের phase)"""
    if old_price is None or new_price is None or old_price <= 0 or old_price == new_price:
        return False
    if abs(new_price - old_price) / old_price <= PRICE_ALERT_RATIO:
        return False
    audit.record(
        "product.price_alert", product, request=request, target_type="product",
        before={"price": str(old_price)}, after={"price": str(new_price)},
        reason="দাম ৫০%-এর বেশি বদলেছে",
    )
    return True
