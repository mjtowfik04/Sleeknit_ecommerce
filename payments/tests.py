from decimal import Decimal
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from orders.models import Order
from users.models import User
from . import gateway
from .models import Payment

STORE_PASSWORD = "store-secret"


def signed(tran_id, val_id="V1", tamper=False):
    body = {"tran_id": tran_id, "val_id": val_id, "verify_key": "tran_id,val_id"}
    body["verify_sign"] = gateway.compute_signature(body, STORE_PASSWORD)
    if tamper:
        body["verify_sign"] = "0" * 32
    return body


@override_settings(
    SSLCOMMERZ_STORE_ID="store", SSLCOMMERZ_STORE_PASSWORD=STORE_PASSWORD,
    FRONTEND_URL="",
)
class PaymentSecurityTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            "p@x.com", "pw12345678", name="p", user_name="p"
        )
        self.order = Order.objects.create(
            customer=self.user, full_name="a", phone="01712345678",
            address="d", total_amount=Decimal("200.00"),
        )
        self.payment = Payment.objects.create(
            order=self.order, method="sslcommerz",
            amount=Decimal("200.00"), transaction_id="TRAN1",
        )
        self.client = APIClient()

    def validation(self, **override):
        data = {
            "status": "VALID", "tran_id": "TRAN1",
            "currency_type": "BDT", "amount": "200.00",
        }
        data.update(override)
        return data

    def post(self, body, result):
        with patch("payments.gateway.validate", return_value=result) as validate:
            response = self.client.post("/payments/ipn/", body)
        return response, validate

    def test_valid_sandbox_transaction_marks_correct_order_paid(self):
        response, _ = self.post(signed("TRAN1"), self.validation())
        self.assertEqual(response.status_code, 200)
        self.payment.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(self.payment.status, "success")
        # টাকা এলেও Order নিজে confirm হয় না; Admin যাচাই করে Shipment CONFIRMED করে
        self.assertEqual(self.order.status, "pending")

    def test_invalid_signature_does_not_mark_paid(self):
        response, validate = self.post(
            signed("TRAN1", tamper=True), self.validation()
        )
        self.assertEqual(response.status_code, 400)
        validate.assert_not_called()
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, "pending")

    def test_missing_signature_does_not_mark_paid(self):
        response, _ = self.post(
            {"tran_id": "TRAN1", "val_id": "V1"}, self.validation()
        )
        self.assertEqual(response.status_code, 400)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, "pending")

    def test_tampered_amount_rejected(self):
        response, _ = self.post(signed("TRAN1"), self.validation(amount="1.00"))
        self.assertEqual(response.status_code, 400)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, "pending")

    def test_wrong_tran_id_or_currency_rejected(self):
        for override in ({"tran_id": "OTHER"}, {"currency_type": "USD"},
                         {"status": "FAILED"}):
            response, _ = self.post(signed("TRAN1"), self.validation(**override))
            self.assertEqual(response.status_code, 400, override)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, "pending")

    def test_repeated_callbacks_are_idempotent(self):
        for _ in range(3):
            response, _ = self.post(signed("TRAN1"), self.validation())
            self.assertEqual(response.status_code, 200)
        self.assertEqual(
            Payment.objects.filter(order=self.order, status="success").count(), 1
        )
        self.assertEqual(Payment.objects.filter(order=self.order).count(), 1)

    def test_frontend_redirect_alone_never_marks_paid(self):
        # success_url এ শুধু tran_id আসা (signature/val_id ছাড়া) paid করে না
        with patch("payments.gateway.validate") as validate:
            self.client.post("/payments/success/", {"tran_id": "TRAN1"})
        validate.assert_not_called()
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, "pending")

    def test_amount_cannot_be_sent_by_client_when_starting_payment(self):
        client = APIClient()
        client.force_authenticate(self.user)
        with patch("payments.gateway.create_session", return_value="https://gw.test/1"):
            response = client.post(
                "/payments/start/",
                {"order": self.order.id, "method": "sslcommerz", "amount": "1.00"},
                format="json",
            )
        self.assertEqual(response.status_code, 201)
        new = Payment.objects.exclude(pk=self.payment.pk).get()
        self.assertEqual(new.amount, Decimal("200.00"))
