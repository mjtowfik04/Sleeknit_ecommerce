from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from orders.models import Order
from orders.views import cancel_vendor_order


class Command(BaseCommand):
    help = "Cancel old unpaid orders and restore stock"

    def add_arguments(self, parser):
        parser.add_argument("--hours", type=int, default=24)

    def handle(self, *args, **options):
        limit = timezone.now() - timedelta(hours=options["hours"])
        ids = Order.objects.filter(
            status="pending", created_at__lt=limit
        ).values_list("pk", flat=True)
        count = 0
        for pk in list(ids):
            with transaction.atomic():
                order = Order.objects.select_for_update().get(pk=pk)
                paid_or_cod = order.payments.filter(status="success") | order.payments.filter(
                    method="cod", status="pending"
                )
                if order.status != "pending" or paid_or_cod.exists():
                    continue
                for part in order.vendor_orders.exclude(status="cancelled"):
                    cancel_vendor_order(part)
                order.status = "cancelled"
                order.save(update_fields=["status"])
                order.payments.filter(status="pending").update(status="failed")
                count += 1
        self.stdout.write(f"Cancelled {count} order(s)")
