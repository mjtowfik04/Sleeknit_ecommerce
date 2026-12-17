
from django.db import models
from orders.models import Order


class Payment(models.Model):

    class Method(models.TextChoices):
        BKASH = "bkash", "bKash"
        NAGAD = "nagad", "Nagad"
        SSLCOMMERZ = "sslcommerz", "SSLCommerz"
        COD = "cod", "Cash On Delivery"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SUCCESS = "success", "Success"
        FAILED = "failed", "Failed"
        REFUNDED = "refunded", "Refunded"
        REFUND_DUE = "refund_due", "Refund Due"

    order = models.ForeignKey(
        Order,
        on_delete=models.PROTECT,
        related_name="payments"
    )

    method = models.CharField(
        max_length=20,
        choices=Method.choices
    )

    transaction_id = models.CharField(
        max_length=200,
        unique=True,
        null=True,
        blank=True
    )

    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING
    )

    # কত টাকা গ্রাহককে ফেরত দিতে হবে
    refund_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    gateway_url = models.URLField(max_length=500, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.order.order_number} - {self.status}"
