from rest_framework import serializers

from orders.models import Order
from .models import Payment


class PaymentSerializer(serializers.ModelSerializer):
    order_number = serializers.CharField(source="order.order_number", read_only=True)

    class Meta:
        model = Payment
        fields = [
            "id", "order", "order_number", "method", "transaction_id",
            "amount", "status", "refund_amount", "created_at",
        ]


class PaymentStartSerializer(serializers.Serializer):
    order = serializers.IntegerField()
    # bKash, Nagad, card সবই SSLCommerz এর পেজে পাওয়া যায়
    method = serializers.ChoiceField(
        choices=[Payment.Method.SSLCOMMERZ, Payment.Method.COD]
    )