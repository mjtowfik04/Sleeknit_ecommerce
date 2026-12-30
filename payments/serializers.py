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


class AdminPaymentListSerializer(PaymentSerializer):
    customer_id = serializers.IntegerField(source="order.customer_id", read_only=True)
    customer_name = serializers.CharField(source="order.full_name", read_only=True)
    customer_email = serializers.EmailField(source="order.customer.email", read_only=True)
    order_status = serializers.CharField(source="order.status", read_only=True)

    class Meta(PaymentSerializer.Meta):
        fields = PaymentSerializer.Meta.fields + [
            "customer_id", "customer_name", "customer_email", "order_status",
        ]
