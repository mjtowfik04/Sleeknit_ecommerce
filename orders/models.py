import uuid

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from products.models import Product, ProductVariant
from vendors.models import Store


def new_order_number():
    return f"SK-{uuid.uuid4().hex[:10].upper()}"


class DeliveryMethod(models.Model):
    """ডেলিভারি পদ্ধতি ও ফি (admin বদলায়)। free_over পূরণ হলে ফি 0।"""

    name = models.CharField(max_length=100)
    description = models.CharField(max_length=255, blank=True, default="")
    fee = models.DecimalField(
        max_digits=10, decimal_places=2, validators=[MinValueValidator(0)]
    )
    free_over = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(0)],
        help_text="ছাড়ের পরের মোট এর বেশি হলে ডেলিভারি ফ্রি (খালি = কখনো ফ্রি না)",
    )
    estimated_days = models.CharField(max_length=50, blank=True, default="")
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self):
        return self.name


class Coupon(models.Model):
    class Type(models.TextChoices):
        PERCENT = "percent", "Percent"
        FIXED = "fixed", "Fixed amount"

    code = models.CharField(max_length=50, unique=True)
    description = models.CharField(max_length=255, blank=True, default="")
    discount_type = models.CharField(max_length=10, choices=Type.choices)
    value = models.DecimalField(
        max_digits=10, decimal_places=2, validators=[MinValueValidator(0)]
    )
    min_order_amount = models.DecimalField(
        max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)]
    )
    max_discount = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(0)],
        help_text="শতাংশ কুপনের সর্বোচ্চ ছাড় (খালি = সীমা নেই)",
    )
    starts_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    usage_limit = models.PositiveIntegerField(null=True, blank=True)
    per_user_limit = models.PositiveSmallIntegerField(default=1)
    used_count = models.PositiveIntegerField(default=0, editable=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        self.code = self.code.strip().upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.code


class Order(models.Model):
    class Status(models.TextChoices):
        # Shipment-গুলোর status থেকে স্বয়ংক্রিয় হিসাব (orders/services.py derive_order_status)
        PENDING = "pending", "Pending"
        CONFIRMED = "confirmed", "Confirmed"
        PROCESSING = "processing", "Processing"
        SHIPPED = "shipped", "Shipped"
        PARTIALLY_SHIPPED = "partially_shipped", "Partially shipped"
        PARTIALLY_DELIVERED = "partially_delivered", "Partially delivered"
        DELIVERED = "delivered", "Delivered"
        CANCELLED = "cancelled", "Cancelled"
        COMPLETED_WITH_CANCELLATION = (
            "completed_with_cancellation", "Completed with cancellation")

    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="orders",
    )
    order_number = models.CharField(
        max_length=30, unique=True,
        default=new_order_number, editable=False,
    )
    full_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=15)
    address = models.TextField()
    # structured জেলা (delivery/districts.py); ঢাকার ভিতরে/বাইরে এখান থেকেই
    district = models.CharField(max_length=100, blank=True, default="")
    is_inside_dhaka = models.BooleanField(default=False)
    # মোট = subtotal - discount_amount + delivery_fee (সব server-এ হিসাব)
    # delivery_fee = সব Shipment-এর delivery_charge-এর যোগফল
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    delivery_fee = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    coupon = models.ForeignKey(
        Coupon, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="orders",
    )
    coupon_code = models.CharField(max_length=50, blank=True, default="")
    delivery_method = models.ForeignKey(
        DeliveryMethod, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="orders",
    )
    delivery_method_name = models.CharField(max_length=100, blank=True, default="")
    # বাতিল হলে উপরের অঙ্কগুলো কমে; Order Place-এর সময়ের মোট এখানে অপরিবর্তিত থাকে
    placed_total_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    status = models.CharField(
        max_length=40, choices=Status.choices, default=Status.PENDING
    )
    # Hard delete নেই; পুরনো/সম্পন্ন order admin তালিকা থেকে সরাতে archive
    is_archived = models.BooleanField(default=False, db_index=True)
    archived_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.order_number


class CouponRedemption(models.Model):
    """কে কোন অর্ডারে কুপন নিয়েছে (per-user সীমা ও cancel এ ফেরতের জন্য)"""

    coupon = models.ForeignKey(
        Coupon, on_delete=models.PROTECT, related_name="redemptions"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="coupon_redemptions",
    )
    order = models.OneToOneField(
        Order, on_delete=models.CASCADE, related_name="coupon_redemption"
    )
    released = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.coupon.code} - {self.order.order_number}"


class VendorOrder(models.Model):
    """Shipment: একটা Order-এর মধ্যে প্রতি Vendor/Store-এর জন্য একটা"""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        CONFIRMED = "confirmed", "Confirmed"
        PROCESSING = "processing", "Processing"
        SHIPPED = "shipped", "Shipped"
        DELIVERED = "delivered", "Delivered"
        CANCELLED = "cancelled", "Cancelled"
        RETURN_REQUESTED = "return_requested", "Return requested"
        RETURNED = "returned", "Returned"

    order = models.ForeignKey(
        Order, on_delete=models.PROTECT, related_name="vendor_orders"
    )
    store = models.ForeignKey(
        Store, on_delete=models.PROTECT, related_name="vendor_orders"
    )
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    # এই Shipment-এর ভাগের কুপন ছাড় (subtotal-এর অনুপাতে, Order Place-এর সময় snapshot)
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    # এই Shipment-এর ডেলিভারি চার্জ (Order Place-এর সময় snapshot; রেট বদলালেও অপরিবর্তিত)
    delivery_charge = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING
    )
    courier = models.ForeignKey(
        "delivery.Courier", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="shipments",
    )
    tracking_number = models.CharField(max_length=100, blank=True, default="")
    cancel_reason = models.TextField(blank=True, default="")
    # Customer/Vendor সরাসরি cancel করতে পারে না; Admin-কে অনুরোধ পাঠায়
    cancel_requested_at = models.DateTimeField(null=True, blank=True)
    cancel_requested_by = models.CharField(max_length=20, blank=True, default="")
    cancel_request_reason = models.TextField(blank=True, default="")
    delivered_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def total(self):
        """এই Shipment-এর মোট = পণ্য − ছাড়ের ভাগ + ডেলিভারি চার্জ (বাতিলে এটাই refund-যোগ্য)"""
        return self.subtotal - self.discount_amount + self.delivery_charge

    def __str__(self):
        return f"{self.order.order_number} - {self.store.business_name}"


class ShipmentStatusHistory(models.Model):
    """Shipment-এর প্রতিটি status বদল (Customer-এর timeline ও Audit)"""

    shipment = models.ForeignKey(
        VendorOrder, on_delete=models.PROTECT, related_name="history"
    )
    from_status = models.CharField(max_length=20, blank=True, default="")
    to_status = models.CharField(max_length=20)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )
    actor_role = models.CharField(max_length=20, blank=True, default="")
    note = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        verbose_name_plural = "shipment status history"

    def __str__(self):
        return f"{self.shipment_id}: {self.from_status} -> {self.to_status}"


class OrderItem(models.Model):
    vendor_order = models.ForeignKey(
        VendorOrder, on_delete=models.PROTECT, related_name="items"
    )
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="order_items"
    )
    product_name = models.CharField(max_length=200)
    size = models.CharField(max_length=70, blank=True, default="")
    # variant-এর স্ন্যাপশট: পরে variant বদলালে/মুছলেও অর্ডারের তথ্য ঠিক থাকে
    variant = models.ForeignKey(
        ProductVariant, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="order_items",
    )
    sku = models.CharField(max_length=80, blank=True, default="")
    variant_label = models.CharField(max_length=255, blank=True, default="")
    options = models.JSONField(default=dict, blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.PositiveIntegerField()
    subtotal = models.DecimalField(max_digits=12, decimal_places=2)

    def __str__(self):
        return self.product_name