from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from payments import gateway
from products.models import Category, Product, ProductSize
from users.models import User
from vendors.models import Store
from .models import Order


@override_settings(SSLCOMMERZ_STORE_ID="x", SSLCOMMERZ_STORE_PASSWORD="y", FRONTEND_URL="")
class SecurityFlowTests(TestCase):
    def setUp(self):
        cache.clear()
        self.vendor = User.objects.create_user("v@x.com", "pw12345678", name="v", user_name="v")
        self.user = User.objects.create_user("u@x.com", "pw12345678", name="u", user_name="u")
        self.store = Store.objects.create(user=self.vendor, business_name="S", address="a", status="approved")
        self.category = Category.objects.create(name="c")
        self.product = Product.objects.create(
            store=self.store, name="p", category=self.category,
            description="d", price=100, stock=10)
        self.size = ProductSize.objects.create(product=self.product, size="M", value="40")
        self.c = self.client_for(self.user)
        self.v = self.client_for(self.vendor)
        self.admin = User.objects.create_superuser("adm@x.com", "pw12345678", name="adm", user_name="adm")
        self.adm = self.client_for(self.admin)

    def client_for(self, user):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(user).access_token}")
        return client

    def order(self):
        self.c.post("/cart/items/", {"product": self.product.id, "size": self.size.id, "quantity": 2}, format="json")
        data = self.c.post("/orders/", {"full_name": "a", "phone": "01712345678", "address": "d", "district": "Dhaka"}, format="json").data
        return Order.objects.get(pk=data["id"])

    def start(self, order, method="sslcommerz"):
        with patch("payments.gateway.create_session", return_value="https://gw.test/1"):
            return self.c.post("/payments/start/", {"order": order.id, "method": method}, format="json").data

    def pay(self, tran_id):
        result = {"status": "VALID", "tran_id": tran_id, "currency_type": "BDT", "amount": "280.00"}
        body = {"tran_id": tran_id, "val_id": "1", "verify_key": "tran_id,val_id"}
        body["verify_sign"] = gateway.compute_signature(body, "y")
        with patch("payments.gateway.validate", return_value=result):
            return APIClient().post("/payments/success/", body)

    def set_status(self, order, value):
        """Vendor নিজের ধাপগুলো (processing/shipped) করে; confirm/deliver/cancel করে Admin"""
        part = order.vendor_orders.get()
        body = {"status": value}
        if value == "shipped":
            body["tracking_number"] = "TRK-1"
        if value == "cancelled":
            body["reason"] = "test"
        if value in ("processing", "shipped"):
            return self.v.patch(f"/vendor/shipments/{part.id}/status/", body, format="json")
        return self.adm.patch(f"/admin-api/shipments/{part.id}/status/", body, format="json")

    def test_no_double_payment(self):
        order = self.order()
        first = self.start(order)
        self.assertEqual(self.start(order)["transaction_id"], first["transaction_id"])
        order.payments.update(created_at=timezone.now() - timedelta(hours=1))
        second = self.start(order)
        self.pay(first["transaction_id"])
        self.pay(second["transaction_id"])
        self.assertEqual(order.payments.filter(status="success").count(), 1)
        self.assertEqual(order.payments.get(status="refund_due").refund_amount, 280)

    def test_unpaid_blocked_and_paid_cancel_records_refund(self):
        order = self.order()
        self.assertEqual(self.set_status(order, "confirmed").status_code, 400)  # টাকা আসেনি
        self.pay(self.start(order)["transaction_id"])
        self.assertEqual(self.set_status(order, "confirmed").status_code, 200)
        self.assertEqual(self.set_status(order, "cancelled").status_code, 200)
        # পণ্য ২০০ + এই Shipment-এর ডেলিভারি ৮০, দুটোই ফেরতযোগ্য
        self.assertEqual(order.payments.get().refund_amount, 280)

    def test_cod_delivered_is_paid(self):
        order = self.order()
        self.start(order, "cod")
        for value in ["confirmed", "processing", "shipped", "delivered"]:
            self.assertEqual(self.set_status(order, value).status_code, 200, value)
        self.assertEqual(order.payments.get().status, "success")
        order.refresh_from_db()
        self.assertEqual(order.status, "delivered")

    def test_unpaid_orders_cancelled_and_stock_restored(self):
        order = self.order()
        Order.objects.update(created_at=timezone.now() - timedelta(days=2))
        call_command("cancel_unpaid_orders", stdout=StringIO())
        order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual((order.status, self.product.stock), ("cancelled", 10))

    def test_bugs(self):
        self.assertEqual(self.c.get("/wishlist/").status_code, 200)
        self.order()
        self.assertEqual(self.v.delete(f"/products/{self.product.slug}/").status_code, 400)
        self.assertEqual(self.v.delete(f"/stores/{self.store.id}/").status_code, 400)
        admin = User.objects.create_superuser("a@x.com", "pw12345678", name="a", user_name="a")
        self.assertEqual(self.client_for(admin).delete(f"/categories/{self.category.slug}/").status_code, 400)
        rename = self.v.patch(f"/stores/{self.store.id}/", {"business_name": "Fake"}, format="json")
        self.assertEqual(rename.status_code, 400)
        self.assertEqual(self.c.patch("/profile/", {"user_name": "V"}, format="json").status_code, 400)
        login = APIClient().post("/login/", {"email": "U@X.COM", "password": "pw12345678"})
        self.assertEqual(login.status_code, 200)
        weak = APIClient().post("/register/", {
            "name": "n", "email": "n@x.com", "user_name": "n",
            "phone": "01712345678", "password": "password"})
        self.assertIn("password", weak.data)
