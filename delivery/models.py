from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models

from .districts import INSIDE_DHAKA


class DeliverySettings(models.Model):
    """প্রতি Shipment-এর ডেলিভারি চার্জ — Admin বদলাতে পারে (একটাই সারি)।
    বদলালে শুধু নতুন Order প্রভাবিত হয়; পুরনো Shipment-এ চার্জ snapshot করা আছে।"""

    inside_dhaka_fee = models.DecimalField(
        max_digits=8, decimal_places=2, default=Decimal("80.00"),
        validators=[MinValueValidator(0)],
    )
    outside_dhaka_fee = models.DecimalField(
        max_digits=8, decimal_places=2, default=Decimal("120.00"),
        validators=[MinValueValidator(0)],
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "delivery settings"

    @classmethod
    def current(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def save(self, *args, **kwargs):
        self.pk = 1  # সবসময় একটাই
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("Delivery settings মোছা যাবে না।")

    def __str__(self):
        return f"Dhaka {self.inside_dhaka_fee} / Outside {self.outside_dhaka_fee}"


class Courier(models.Model):
    name = models.CharField(max_length=100, unique=True)
    tracking_url = models.CharField(
        max_length=300, blank=True, default="",
        help_text="{tracking} বসানো যায়, যেমন https://courier.example/track/{tracking}",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


def is_inside_dhaka(district):
    return district == INSIDE_DHAKA


def delivery_charge_for(district):
    """Backend থেকেই হিসাব: ঢাকার ভিতরে/বাইরে। district আগে normalize করা থাকতে হবে।"""
    rates = DeliverySettings.current()
    return rates.inside_dhaka_fee if is_inside_dhaka(district) else rates.outside_dhaka_fee
