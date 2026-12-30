import uuid
from urllib.parse import urlencode
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from django.conf import settings
from django.db import transaction
from django.http import HttpResponseRedirect
from django.utils import timezone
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
        if method == Payment.Method.SSLCOMMERZ and not gateway.is_configured():
            raise serializers.ValidationError("Online payment এখন চালু নেই। Cash On Delivery বেছে নিন।")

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
            # চালু session থাকলে সেটাই ফেরত, নতুন করে খুলবে না
            open_payment = order.payments.filter(
                method=method, status=Payment.Status.PENDING,
                amount=order.total_amount,
                created_at__gte=timezone.now() - timedelta(minutes=30),
            ).exclude(gateway_url="").first()
            if open_payment:
                return Response(
                    {**PaymentSerializer(open_payment).data,
                     "payment_url": open_payment.gateway_url},
                    status=status.HTTP_201_CREATED,
                )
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

        payment.gateway_url = url
        payment.save(update_fields=["gateway_url"])
        return Response(
            {**PaymentSerializer(payment).data, "payment_url": url},
            status=status.HTTP_201_CREATED,
        )


def confirm_payment(tran_id, val_id, callback_data=None):
    """SSLCommerz থেকে যাচাই করার পরই payment success হবে

    ধাপ: ১) callback এর verify_sign মেলানো ২) val_id দিয়ে SSLCommerz Validation API
    ৩) tran_id / currency / amount মেলানো। browser redirect একা কখনো যথেষ্ট না।
    """
    if not gateway.verify_signature(callback_data or {}):
        return None
    payment = Payment.objects.filter(
        transaction_id=tran_id, method=Payment.Method.SSLCOMMERZ
    ).first()
    if not payment or not val_id:
        return None
    if payment.status in (
        Payment.Status.SUCCESS, Payment.Status.REFUND_DUE, Payment.Status.REFUNDED
    ):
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
        payment.refresh_from_db()
        if payment.status != Payment.Status.PENDING and payment.status != Payment.Status.FAILED:
            return payment
        duplicate = order.payments.filter(status=Payment.Status.SUCCESS).exists()
        if duplicate or order.status == Order.Status.CANCELLED:
            # টাকা এসেছে কিন্তু রাখা যাবে না
            payment.status = Payment.Status.REFUND_DUE
            payment.refund_amount = payment.amount
        else:
            payment.status = Payment.Status.SUCCESS
            payment.refund_amount = max(payment.amount - order.total_amount, 0)
            order.payments.filter(
                method=Payment.Method.COD, status=Payment.Status.PENDING
            ).update(status=Payment.Status.FAILED)
            # Order/Shipment CONFIRMED করে Admin (টাকা এসেছে কিনা সে যাচাই করেই)
        payment.save(update_fields=["status", "refund_amount"])
    return payment


class CallbackView(APIView):
    """SSLCommerz এখানে POST করে, তাই login লাগে না"""
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = []


def to_frontend(result, tran_id):
    query = urlencode({"tran_id": tran_id or ""})
    url = f"{settings.FRONTEND_URL.rstrip('/')}/payment/{result}?{query}"
    response = HttpResponseRedirect(url)
    response.status_code = 303
    return response


class IPNView(CallbackView):
    # SSLCommerz server থেকে আসে, তাই JSON
    def post(self, request):
        try:
            payment = confirm_payment(
                request.data.get("tran_id"), request.data.get("val_id"),
                request.data,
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


class ConfirmView(IPNView):
    # গ্রাহকের browser এখানে আসে
    def post(self, request):
        response = super().post(request)
        if not settings.FRONTEND_URL:
            return response
        ok = response.status_code == 200 and response.data["status"] == "success"
        return to_frontend("success" if ok else "review", request.data.get("tran_id"))


class FailView(CallbackView):
    # fail এবং cancel
    def post(self, request):
        tran_id = request.data.get("tran_id")
        Payment.objects.filter(
            transaction_id=tran_id or "-",
            status=Payment.Status.PENDING,
        ).update(status=Payment.Status.FAILED)
        if settings.FRONTEND_URL:
            return to_frontend("failed", tran_id)
        return Response({"message": "Payment সম্পন্ন হয়নি।"})
