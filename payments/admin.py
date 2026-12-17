from django.contrib import admin

# Register your models here.
from django.contrib import admin

from .models import Payment


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ["id", "order", "method", "amount", "status", "refund_amount", "created_at"]
    list_filter = ["method", "status"]
    search_fields = ["transaction_id", "order__order_number"]