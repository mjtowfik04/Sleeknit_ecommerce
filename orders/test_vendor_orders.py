"""suspended দোকানের আচরণ এবং Shipment বাতিলে কুপন/ডেলিভারি চার্জের আনুপাতিক ফেরত।"""
from decimal import Decimal as D
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from payments import gateway
from products.models import Category, Product
from users.models import User
from vendors.models import Store
from .models import Coupon, Order


def client_for(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(user).access_token}")
    return client


def mk(email, **extra):
    return User.objects.create_user(email, "pw12345678", name=email, user_name=email.split("@")[0], **extra)


@override_settings(SSLCOMMERZ_STORE_ID="x", SSLCOMMERZ_STORE_PASSWORD="y", FRONTEND_URL="")
class VendorOrderBase(TestCase):
    def setUp(self):
        cache.clear()
        self.category = Category.objects.create(name="c")
        self.users = {name: mk(f"{name}@x.com", role="vendor") for name in "abc"}
        self.stores, self.products = {}, {}
        for name, user in self.users.items():
            self.stores[name] = Store.objects.create(
                user=user, business_name=name, address="x", status="approved")
        self.customer = mk("cust@x.com")
        self.cust = client_for(self.customer)
        self.admin = User.objects.create_superuser("adm@x.com", "pw12345678", name="adm", user_name="adm")
        self.adm = client_for(self.admin)
        self.clients = {name: client_for(user) for name, user in self.users.items()}

    def product(self, name, price):
        self.products[name] = Product.objects.create(
            store=self.stores[name], name=f"p-{name}", category=self.category,
            description="d", price=price, stock=50)
        return self.products[name]

    def place(self, lines, coupon=None, district="Dhaka"):
        """lines = [(store_name, price, qty)] ; Order ফেরত"""
        for name, price, qty in lines:
            product = self.products.get(name) or self.product(name, price)
            self.cust.post("/cart/items/", {"product": product.id, "quantity": qty}, format="json")
        body = {"full_name": "n", "phone": "01712345678", "address": "d", "district": district}
        if coupon:
            body["coupon_code"] = coupon
        res = self.cust.post("/orders/", body, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        return Order.objects.get(pk=res.data["id"])

    def pay_online(self, order):
        with patch("payments.gateway.create_session", return_value="https://gw.test/1"):
            tran = self.cust.post("/payments/start/", {"order": order.id, "method": "sslcommerz"}, format="json").data["transaction_id"]
        result = {"status": "VALID", "tran_id": tran, "currency_type": "BDT", "amount": str(order.total_amount)}
        body = {"tran_id": tran, "val_id": "1", "verify_key": "tran_id,val_id"}
        body["verify_sign"] = gateway.compute_signature(body, "y")
        with patch("payments.gateway.validate", return_value=result):
            APIClient().post("/payments/success/", body)

    def start_cod(self, order):
        self.cust.post("/payments/start/", {"order": order.id, "method": "cod"}, format="json")

    def part(self, order, name):
        return order.vendor_orders.get(store=self.stores[name])

    def admin_status(self, order, name, status, **extra):
        return self.adm.patch(
            f"/admin-api/shipments/{self.part(order, name).id}/status/",
            {"status": status, **extra}, format="json")

    def cancel_part(self, order, name, reason="test"):
        return self.admin_status(order, name, "cancelled", reason=reason)


class SuspendedStoreTests(VendorOrderBase):
    def setUp(self):
        super().setUp()
        self.order = self.place([("a", 100, 2)])
        self.start_cod(self.order)
        self.shipment = self.order.vendor_orders.get()
        self.url = f"/vendor/shipments/{self.shipment.id}/status/"

    def confirm(self):  # Admin confirm করে, তারপর Vendor-এর কাজ শুরু
        self.assertEqual(self.admin_status(self.order, "a", "confirmed").status_code, 200)

    def suspend(self):
        self.stores["a"].status = "suspended"
        self.stores["a"].save()

    def test_active_store_works_the_order_after_admin_confirms(self):
        self.confirm()
        res = self.clients["a"].patch(self.url, {"status": "processing"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)

    def test_suspended_store_cannot_change_status(self):
        self.confirm()
        self.suspend()
        res = self.clients["a"].patch(self.url, {"status": "processing"}, format="json")
        self.assertEqual(res.status_code, 403, res.data)
        self.shipment.refresh_from_db()
        self.assertEqual(self.shipment.status, "confirmed")
        self.assertEqual(Product.objects.get(pk=self.products["a"].pk).stock, 48)

    def test_store_suspended_midway_is_blocked_from_the_next_step(self):
        self.confirm()
        self.assertEqual(self.clients["a"].patch(self.url, {"status": "processing"}, format="json").status_code, 200)
        self.suspend()
        res = self.clients["a"].patch(self.url, {"status": "shipped", "tracking_number": "T1"}, format="json")
        self.assertEqual(res.status_code, 403)
        self.shipment.refresh_from_db()
        self.assertEqual(self.shipment.status, "processing")

    def test_suspended_store_can_still_see_its_order_history(self):
        self.suspend()
        listed = self.clients["a"].get("/vendor-orders/").data
        rows = listed["results"] if isinstance(listed, dict) else listed
        self.assertEqual([r["id"] for r in rows], [self.shipment.id])
        self.assertEqual(self.clients["a"].get(f"/vendor/shipments/{self.shipment.id}/").status_code, 200)

    def test_reinstated_store_works_again(self):
        self.confirm()
        self.suspend()
        self.stores["a"].status = "approved"
        self.stores["a"].save()
        self.assertEqual(self.clients["a"].patch(self.url, {"status": "processing"}, format="json").status_code, 200)

    def test_pending_store_and_storeless_user_are_403_not_404(self):
        self.stores["a"].status = "pending"
        self.stores["a"].save()
        self.assertEqual(self.clients["a"].patch(self.url, {"status": "processing"}, format="json").status_code, 403)
        self.assertEqual(self.cust.patch(self.url, {"status": "processing"}, format="json").status_code, 403)

    def test_other_active_vendor_is_still_404_for_this_order(self):
        self.assertEqual(self.clients["b"].patch(self.url, {"status": "processing"}, format="json").status_code, 404)


class ShipmentCancelMoneyTests(VendorOrderBase):
    """Shipment বাতিলে শুধু তার নিজের পণ্য, ছাড়ের ভাগ ও ডেলিভারি চার্জ ফেরত (§7)"""

    def coupon(self, **kw):
        defaults = dict(code="SAVE", discount_type="fixed", value=D("100"))
        return Coupon.objects.create(**{**defaults, **kw})

    def test_two_vendors_cancel_one_refunds_its_goods_discount_share_and_delivery(self):
        self.coupon()                                                # ফিক্সড ১০০
        order = self.place([("a", 600, 1), ("b", 400, 1)], "SAVE")   # ১০০০ − ১০০ + ৮০×২ = ১০৬০
        self.assertEqual((order.subtotal, order.discount_amount, order.delivery_fee, order.total_amount),
                         (D("1000"), D("100"), D("160"), D("1060")))
        self.assertEqual(self.part(order, "a").discount_amount, D("60.00"))
        self.assertEqual(self.part(order, "b").discount_amount, D("40.00"))
        self.pay_online(order)

        self.assertEqual(self.cancel_part(order, "b").status_code, 200)
        order.refresh_from_db()
        # b: ৪০০ − ছাড় ৪০ + ডেলিভারি ৮০ = ৪৪০ ফেরত
        self.assertEqual((order.subtotal, order.discount_amount, order.delivery_fee), (D("600"), D("60.00"), D("80.00")))
        self.assertEqual(order.total_amount, D("620.00"))
        self.assertEqual(order.total_amount, order.subtotal - order.discount_amount + order.delivery_fee)
        self.assertEqual(order.payments.get().refund_amount, D("440.00"))
        self.assertEqual(order.placed_total_amount, D("1060.00"))  # Place-এর মোট অপরিবর্তিত
        self.assertEqual(order.status, "pending")                  # a এখনো চলছে

    def test_percent_coupon_with_cap(self):
        self.coupon(discount_type="percent", value=D("20"), max_discount=D("150"))
        order = self.place([("a", 600, 1), ("b", 400, 1)], "SAVE")
        self.assertEqual(order.discount_amount, D("150.00"))
        self.pay_online(order)
        self.cancel_part(order, "a")
        order.refresh_from_db()
        self.assertEqual(order.discount_amount, D("60.00"))              # ১৫০ − ৯০
        self.assertEqual(order.payments.get().refund_amount, D("590.00"))  # ৬০০ − ৯০ + ৮০

    def test_cancel_order_does_not_change_the_split(self):
        self.coupon()
        results = []
        for first, second in (("a", "b"), ("b", "a")):
            order = self.place([("a", 600, 1), ("b", 400, 1)], "SAVE")
            self.pay_online(order)
            self.cancel_part(order, first)
            self.cancel_part(order, second)
            order.refresh_from_db()
            self.assertEqual(order.status, "cancelled")
            self.assertEqual((order.subtotal, order.discount_amount, order.delivery_fee, order.total_amount),
                             (D("0"), D("0.00"), D("0.00"), D("0.00")))
            results.append(order.payments.get().refund_amount)
            self.assertEqual(results[-1], D("1060.00"))  # যা দেওয়া হয়েছিল তার পুরোটাই, বেশিও না কমও না
        self.assertEqual(results[0], results[1])

    def test_three_vendors_rounding_never_drifts(self):
        self.coupon(value=D("100"))
        order = self.place([("a", 100, 1), ("b", 100, 1), ("c", 100, 1)], "SAVE")  # ৩০০ − ১০০ + ২৪০ = ৪৪০
        shares = sorted(p.discount_amount for p in order.vendor_orders.all())
        self.assertEqual(sum(shares), D("100.00"))
        self.pay_online(order)
        for name in "abc":
            self.assertEqual(self.cancel_part(order, name).status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.payments.get().refund_amount, D("440.00"))
        self.assertEqual((order.subtotal, order.discount_amount, order.delivery_fee), (D("0"), D("0.00"), D("0.00")))

    def test_cod_amount_follows_the_reduced_total(self):
        self.coupon()
        order = self.place([("a", 600, 1), ("b", 400, 1)], "SAVE")
        self.start_cod(order)
        self.cancel_part(order, "b")
        order.refresh_from_db()
        cod = order.payments.get(method="cod")
        self.assertEqual(cod.amount, D("620.00"))
        self.assertEqual(cod.amount, order.total_amount)

    def test_order_without_coupon_refunds_goods_plus_own_delivery(self):
        order = self.place([("a", 600, 1), ("b", 400, 1)])
        self.pay_online(order)
        self.cancel_part(order, "b")
        order.refresh_from_db()
        self.assertEqual((order.subtotal, order.discount_amount, order.total_amount), (D("600"), D("0"), D("680")))
        self.assertEqual(order.payments.get().refund_amount, D("480.00"))  # ৪০০ + ৮০

    def test_customer_sees_consistent_order_after_partial_cancel(self):
        self.coupon()
        order = self.place([("a", 600, 1), ("b", 400, 1)], "SAVE")
        self.start_cod(order)
        self.cancel_part(order, "b")
        data = self.cust.get(f"/orders/{order.id}/").data
        self.assertEqual(
            D(data["total_amount"]),
            D(data["subtotal"]) - D(data["discount_amount"]) + D(data["delivery_fee"]),
        )
        statuses = {v["store_name"]: v["status"] for v in data["vendor_orders"]}
        self.assertEqual(statuses, {"a": "pending", "b": "cancelled"})

    def test_cancelling_restores_that_shipments_stock_only(self):
        order = self.place([("a", 100, 3), ("b", 100, 2)])
        self.cancel_part(order, "b")
        self.assertEqual(Product.objects.get(pk=self.products["a"].pk).stock, 47)
        self.assertEqual(Product.objects.get(pk=self.products["b"].pk).stock, 50)
