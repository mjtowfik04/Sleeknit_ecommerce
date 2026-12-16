import uuid
from decimal import Decimal, InvalidOperation

from django.db import transaction
from rest_framework import mixins, serializers, status
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import GenericViewSet

from orders.models import Order
from products.paginations import DefaultPagination
from . import gateway
from .models import Payment
from .serializers import PaymentSerializer, PaymentStartSerializer


class PaymentViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin,
                     GenericViewSet):
    serializer_class = PaymentSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = DefaultPagination

    def get_queryset(self):
        return (
            Payment.objects.filter(order__customer=self.request.user)
            .select_related("order")
            .order_by("-created_at", "-id")
        )

    @action(detail=False, methods=["post"])
    def start(self, request):
        data = PaymentStartSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        method = data.validated_data["method"]

        with transaction.atomic():
            order = (
                Order.objects.select_for_update()
                .filter(pk=data.validated_data["order"], customer=request.user)
                .first()
            )
            if not order:
                raise serializers.ValidationError("Order পাওয়া যায়নি।")
            if order.status == Order.Status.CANCELLED:
                raise serializers.ValidationError("Cancel করা order এ payment হবে না।")
            if order.payments.filter(status=Payment.Status.SUCCESS).exists():
                raise serializers.ValidationError("এই order এর payment আগেই হয়েছে।")

            cod = order.payments.filter(
                method=Payment.Method.COD, status=Payment.Status.PENDING
            )
            if method == Payment.Method.COD:
                payment = cod.first() or Payment.objects.create(
                    order=order, method=method, amount=order.total_amount
                )
                return Response(
                    PaymentSerializer(payment).data, status=status.HTTP_201_CREATED
                )

            cod.update(status=Payment.Status.FAILED)
            payment = Payment.objects.create(
                order=order,
                method=method,
                amount=order.total_amount,
                transaction_id=uuid.uuid4().hex[:30],
            )

        try:
            url = gateway.create_session(payment, request.user)
        except gateway.GatewayError as error:
            payment.status = Payment.Status.FAILED
            payment.save(update_fields=["status"])
            return Response({"error": str(error)}, status=status.HTTP_502_BAD_GATEWAY)

        return Response(
            {**PaymentSerializer(payment).data, "payment_url": url},
            status=status.HTTP_201_CREATED,
        )


def confirm_payment(tran_id, val_id):
    """SSLCommerz থেকে যাচাই করার পরই payment success হবে"""
    payment = Payment.objects.filter(
        transaction_id=tran_id, method=Payment.Method.SSLCOMMERZ
    ).first()
    if not payment or not val_id:
        return None
    if payment.status == Payment.Status.SUCCESS:
        return payment

    result = gateway.validate(val_id)
    try:
        amount = Decimal(str(result.get("amount")))
    except InvalidOperation:
        return None

    if not (
        result.get("status") in ("VALID", "VALIDATED")
        and result.get("tran_id") == payment.transaction_id
        and result.get("currency_type", result.get("currency")) == "BDT"
        and amount == payment.amount
    ):
        return None

    # ঝুঁকিপূর্ণ হলে pending থাকবে, admin দেখে সিদ্ধান্ত নেবে
    if str(result.get("risk_level")) == "1":
        return payment

    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=payment.order_id)
        payment.status = Payment.Status.SUCCESS
        payment.save(update_fields=["status"])
        # cancel হওয়া order cancel ই থাকবে (refund দিতে হবে)
        if order.status == Order.Status.PENDING:
            order.status = Order.Status.CONFIRMED
            order.save(update_fields=["status"])
    return payment


class CallbackView(APIView):
    """SSLCommerz এখানে POST করে, তাই login লাগে না"""
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = []


class ConfirmView(CallbackView):
    # success এবং ipn দুটোই এটা ব্যবহার করে
    def post(self, request):
        try:
            payment = confirm_payment(
                request.data.get("tran_id"), request.data.get("val_id")
            )
        except gateway.GatewayError as error:
            return Response({"error": str(error)}, status=status.HTTP_502_BAD_GATEWAY)

        if not payment:
            return Response(
                {"error": "Payment যাচাই করা যায়নি।"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(
            {"transaction_id": payment.transaction_id, "status": payment.status}
        )


class FailView(CallbackView):
    # fail এবং cancel
    def post(self, request):
        Payment.objects.filter(
            transaction_id=request.data.get("tran_id") or "-",
            status=Payment.Status.PENDING,
        ).update(status=Payment.Status.FAILED)
        return Response({"message": "Payment সম্পন্ন হয়নি।"})