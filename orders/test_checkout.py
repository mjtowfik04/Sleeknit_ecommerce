"""কুপন, ডেলিভারি ফি ও অতিথি ট্র্যাকিং। মোট দাম সবসময় server-এ হিসাব হয়।"""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from payments.models import Payment
from products.models import Category, Product, ProductSize
from users.models import User
from vendors.models import Store
from delivery.models import DeliverySettings
from .models import Coupon, CouponRedemption, Order, VendorOrder

D = Decimal


def client_for(user=None):
    client = APIClient()
    if user:
        token = RefreshToken.for_user(user).access_token
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


@override_settings(SSLCOMMERZ_STORE_ID="x", SSLCOMMERZ_STORE_PASSWORD="y", FRONTEND_URL="")
class CheckoutBase(TestCase):
    def setUp(self):
        cache.clear()
        mk = lambda e: User.objects.create_user(e, "pw12345678", name=e, user_name=e.split("@")[0])
        self.vendor, self.user, self.user2 = mk("v@x.com"), mk("u@x.com"), mk("u2@x.com")
        self.store = Store.objects.create(user=self.vendor, business_name="S", address="a", status="approved")
        self.product = Product.objects.create(
            store=self.store, name="Tee", category=Category.objects.create(name="c"),
            description="d", price=100, stock=50)
        self.size = ProductSize.objects.create(product=self.product, size="M", value="40")
        self.c, self.c2, self.anon = client_for(self.user), client_for(self.user2), client_for()

    def coupon(self, code="SAVE10", **extra):
        data = dict(code=code, discount_type="percent", value=10)
        data.update(extra)
        return Coupon.objects.create(**data)

    def fill_cart(self, client, qty=2):
        res = client.post("/cart/items/", {"product": self.product.id, "size": self.size.id, "quantity": qty}, format="json")
        self.assertIn(res.status_code, (200, 201), res.data)

    def place(self, client=None, qty=2, **extra):
        client = client or self.c
        self.fill_cart(client, qty)
        body = {"full_name": "A", "phone": "01712345678", "address": "Road 1", "district": "Dhaka"}
        body.update(extra)
        return client.post("/orders/", body, format="json")


class PricingTests(CheckoutBase):
    def test_plain_order_total_is_server_computed(self):
        res = self.place()
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(D(res.data["total_amount"]), D("280.00"))  # ২০০ + ঢাকার ভিতরে ৮০
        self.assertEqual(D(res.data["delivery_fee"]), D("80"))
        self.assertEqual(D(res.data["placed_total_amount"]), D("280.00"))

    def test_client_cannot_send_money_fields(self):
        res = self.place(total_amount="1.00", subtotal="1.00", discount_amount="150.00",
                         delivery_fee="0.00", is_inside_dhaka=False, placed_total_amount="1")
        self.assertEqual(D(res.data["total_amount"]), D("280.00"))
        self.assertEqual(D(res.data["discount_amount"]), D("0"))
        self.assertEqual(D(res.data["delivery_fee"]), D("80"))
        self.assertTrue(res.data["is_inside_dhaka"])

    def test_percent_coupon_applies_and_is_recorded(self):
        coupon = self.coupon()
        res = self.place(coupon_code=" save10 ")  # ছোট হাতের/ফাঁকা সহ চলে
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(D(res.data["discount_amount"]), D("20.00"))
        self.assertEqual(D(res.data["total_amount"]), D("260.00"))  # ২০০ − ২০ + ৮০
        coupon.refresh_from_db()
        self.assertEqual(coupon.used_count, 1)
        self.assertEqual(CouponRedemption.objects.filter(coupon=coupon, user=self.user).count(), 1)

    def test_max_discount_cap_and_fixed_never_exceeds_subtotal(self):
        self.coupon("CAP", value=50, max_discount=30)
        self.assertEqual(D(self.place(coupon_code="CAP").data["discount_amount"]), D("30.00"))
        self.coupon("BIG", discount_type="fixed", value=999)
        res = self.place(client=self.c2, coupon_code="BIG")
        self.assertEqual(D(res.data["total_amount"]), D("80.00"))  # পণ্য ফ্রি, ডেলিভারি চার্জ থাকে

    def test_invalid_coupons_fail_atomically(self):
        now = timezone.now()
        self.coupon("MIN", min_order_amount=500)
        self.coupon("OLD", expires_at=now - timedelta(days=1))
        self.coupon("SOON", starts_at=now + timedelta(days=1))
        self.coupon("OFF", is_active=False)
        for code in ("MIN", "OLD", "SOON", "OFF", "NOPE"):
            res = self.place(coupon_code=code)
            self.assertEqual(res.status_code, 400, code)
            self.assertIn("coupon_code", res.data)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 50)  # stock কাটা rollback
        self.assertEqual(Order.objects.count(), 0)

    def test_usage_limits(self):
        self.coupon("ONCE")
        self.assertEqual(self.place(coupon_code="ONCE").status_code, 201)
        again = self.place(coupon_code="ONCE")  # একই ইউজার, per_user_limit=1
        self.assertEqual(again.status_code, 400)
        self.coupon("TOTAL", usage_limit=1, per_user_limit=5)
        self.assertEqual(self.place(client=self.c2, coupon_code="TOTAL").status_code, 201)
        self.assertEqual(self.place(coupon_code="TOTAL").status_code, 400)  # মোট সীমা শেষ

    def test_cancel_releases_coupon(self):
        coupon = self.coupon("ONCE")
        order_id = self.place(coupon_code="ONCE").data["id"]
        self.assertEqual(self.c.post(f"/orders/{order_id}/cancel/").status_code, 200)
        coupon.refresh_from_db()
        self.assertEqual(coupon.used_count, 0)
        self.assertEqual(self.place(coupon_code="ONCE").status_code, 201)  # আবার ব্যবহারযোগ্য


class DeliveryTests(CheckoutBase):
    """প্রতি Shipment-এ আলাদা চার্জ: ঢাকার ভিতরে ৳80, বাইরে ৳120 (requirements §7)"""

    def second_store(self, price=50):
        vendor = User.objects.create_user("v2@x.com", "pw12345678", name="v2", user_name="v2")
        store = Store.objects.create(user=vendor, business_name="S2", address="b", status="approved")
        return Product.objects.create(
            store=store, name="Cap", category=self.product.category,
            description="d", price=price, stock=50)

    def place_two_stores(self, **extra):
        other = self.second_store()
        self.fill_cart(self.c, qty=2)  # S: ২০০
        self.c.post("/cart/items/", {"product": other.id, "quantity": 4}, format="json")  # S2: ২০০
        body = {"full_name": "A", "phone": "01712345678", "address": "Road 1", "district": "Dhaka"}
        body.update(extra)
        return self.c.post("/orders/", body, format="json")

    def test_inside_and_outside_dhaka_rates(self):
        inside = self.place(district="Dhaka")
        self.assertEqual(D(inside.data["delivery_fee"]), D("80.00"))
        self.assertTrue(inside.data["is_inside_dhaka"])
        outside = self.place(client=self.c2, district="Sylhet")
        self.assertEqual(D(outside.data["delivery_fee"]), D("120.00"))
        self.assertEqual(D(outside.data["total_amount"]), D("320.00"))
        self.assertFalse(outside.data["is_inside_dhaka"])

    def test_district_spelling_variants_and_unknown(self):
        for spelling in ("dhaka", " DHAKA ", "ঢাকা"):
            res = self.place(client=self.c2 if spelling == "dhaka" else self.c, district=spelling)
            self.assertEqual(res.status_code, 201, (spelling, res.data))
            self.assertEqual(res.data["district"], "Dhaka")
        bad = self.place(client=self.c2, district="Dhaka City Road 5")  # free text চলবে না
        self.assertEqual(bad.status_code, 400)
        self.assertIn("district", bad.data)
        missing = self.c2.post("/orders/", {"full_name": "A", "phone": "01712345678", "address": "x"}, format="json")
        self.assertEqual(missing.status_code, 400)
        self.assertIn("district", missing.data)

    def test_each_vendor_shipment_gets_its_own_charge(self):
        res = self.place_two_stores()
        self.assertEqual(res.status_code, 201, res.data)
        shipments = res.data["vendor_orders"]
        self.assertEqual(len(shipments), 2)
        self.assertEqual([D(v["delivery_charge"]) for v in shipments], [D("80.00"), D("80.00")])
        self.assertEqual(D(res.data["delivery_fee"]), D("160.00"))
        self.assertEqual(D(res.data["total_amount"]), D("560.00"))  # ৪০০ + ১৬০

    def test_requirements_example_three_vendors(self):
        # §7 উদাহরণ: ১০০০ + ৫০০ + ৭০০ = ২২০০, ডেলিভারি ২৪০, মোট ২৪৪০
        for name, price in (("A", 1000), ("B", 500), ("C", 700)):
            vendor = User.objects.create_user(f"{name}@x.com", "pw12345678", name=name, user_name=name)
            store = Store.objects.create(user=vendor, business_name=name, address="x", status="approved")
            product = Product.objects.create(store=store, name=name, category=self.product.category,
                                             description="d", price=price, stock=5)
            self.c.post("/cart/items/", {"product": product.id, "quantity": 1}, format="json")
        res = self.c.post("/orders/", {"full_name": "A", "phone": "01712345678", "address": "x",
                                       "district": "Dhaka"}, format="json")
        self.assertEqual(D(res.data["subtotal"]), D("2200.00"))
        self.assertEqual(D(res.data["delivery_fee"]), D("240.00"))
        self.assertEqual(D(res.data["total_amount"]), D("2440.00"))

    def test_same_vendor_products_share_one_shipment_and_one_charge(self):
        other = Product.objects.create(store=self.store, name="Cap", category=self.product.category,
                                       description="d", price=50, stock=9)
        self.fill_cart(self.c, qty=1)
        self.c.post("/cart/items/", {"product": other.id, "quantity": 1}, format="json")
        res = self.c.post("/orders/", {"full_name": "A", "phone": "01712345678", "address": "x",
                                       "district": "Dhaka"}, format="json")
        self.assertEqual(len(res.data["vendor_orders"]), 1)
        self.assertEqual(D(res.data["delivery_fee"]), D("80.00"))

    def test_charge_is_snapshotted_when_rates_change(self):
        res = self.place()
        rates = DeliverySettings.current()
        rates.inside_dhaka_fee = D("999")
        rates.save()
        self.assertEqual(D(Order.objects.get(pk=res.data["id"]).delivery_fee), D("80.00"))
        self.assertEqual(VendorOrder.objects.get().delivery_charge, D("80.00"))
        again = self.place(client=self.c2)  # নতুন order নতুন রেট পায়
        self.assertEqual(D(again.data["delivery_fee"]), D("999.00"))

    def test_free_delivery_is_gone_and_client_cannot_zero_it(self):
        self.product.price = 5000
        self.product.save()
        res = self.place(delivery_fee="0", delivery_method=1)
        self.assertEqual(D(res.data["delivery_fee"]), D("80.00"))  # বড় অর্ডারেও চার্জ

    def test_payment_amount_includes_fee_and_discount(self):
        self.coupon("SAVE10")
        order_id = self.place(coupon_code="SAVE10", district="Sylhet").data["id"]
        with patch("payments.gateway.create_session", return_value="https://gw.test/1"):
            res = self.c.post("/payments/start/", {"order": order_id, "method": "sslcommerz"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(Payment.objects.get(order_id=order_id).amount, D("300.00"))  # ২০০−২০+১২০

    def test_public_charge_lookup(self):
        res = self.anon.get("/delivery/charges/?district=dhaka")
        self.assertEqual((res.status_code, res.data["charge_per_shipment"], res.data["is_inside_dhaka"]), (200, "80.00", True))
        self.assertEqual(self.anon.get("/delivery/charges/?district=Rangpur").data["charge_per_shipment"], "120.00")
        self.assertEqual(self.anon.get("/delivery/charges/?district=Nowhere").status_code, 400)
        listing = self.anon.get("/delivery/charges/").data
        self.assertIn("Dhaka", listing["districts"])
        self.assertEqual((listing["inside_dhaka"], listing["outside_dhaka"]), ("80.00", "120.00"))


class QuoteTests(CheckoutBase):
    """Checkout পাতায় প্রতি Shipment-এর চার্জ আলাদা; Order Place-এর হিসাবের সাথে হুবহু মেলে"""

    def second_store(self, price=50):
        vendor = User.objects.create_user("v2@x.com", "pw12345678", name="v2", user_name="v2")
        store = Store.objects.create(user=vendor, business_name="S2", address="b", status="approved")
        return Product.objects.create(
            store=store, name="Cap", category=self.product.category,
            description="d", price=price, stock=50)

    def test_quote_shows_each_shipment_and_matches_the_placed_order(self):
        self.coupon("SAVE10")
        other = self.second_store()
        self.fill_cart(self.c, qty=2)
        self.c.post("/cart/items/", {"product": other.id, "quantity": 4}, format="json")
        quote = self.c.post("/checkout/quote/", {"district": "dhaka", "coupon_code": "SAVE10"}, format="json")
        self.assertEqual(quote.status_code, 200, quote.data)
        self.assertEqual([x["delivery_charge"] for x in quote.data["shipments"]], ["80.00", "80.00"])
        self.assertEqual(quote.data["delivery_fee"], "160.00")
        self.assertEqual(quote.data["discount_amount"], "40.00")
        placed = self.c.post("/orders/", {"full_name": "A", "phone": "01712345678", "address": "x",
                                          "district": "Dhaka", "coupon_code": "SAVE10"}, format="json")
        for field in ("subtotal", "discount_amount", "delivery_fee", "total_amount"):
            self.assertEqual(D(quote.data[field]), D(placed.data[field]), field)
        self.assertEqual(
            sorted(D(x["total"]) for x in quote.data["shipments"]),
            sorted(D(v["total"]) for v in placed.data["vendor_orders"]))

    def test_quote_outside_dhaka_and_errors(self):
        self.fill_cart(self.c)
        self.assertEqual(self.c.post("/checkout/quote/", {"district": "Khulna"}, format="json").data["delivery_fee"], "120.00")
        self.assertEqual(self.c.post("/checkout/quote/", {"district": "Moon"}, format="json").status_code, 400)
        self.assertEqual(self.c.post("/checkout/quote/", {"district": "Dhaka", "coupon_code": "NOPE"}, format="json").status_code, 400)
        self.assertEqual(self.anon.post("/checkout/quote/", {"district": "Dhaka"}, format="json").status_code, 401)
        self.assertEqual(self.c2.post("/checkout/quote/", {"district": "Dhaka"}, format="json").status_code, 400)  # cart খালি
        self.assertEqual(Order.objects.count(), 0)  # quote order বানায় না


class CouponValidateTests(CheckoutBase):
    def test_discount_comes_from_users_cart_not_client(self):
        self.coupon()
        self.fill_cart(self.c, qty=3)
        res = self.c.post("/coupons/validate/", {"code": "save10", "subtotal": "1"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["subtotal"], "300.00")
        self.assertEqual(res.data["discount_amount"], "30.00")
        self.assertEqual(Coupon.objects.get().used_count, 0)  # যাচাই ব্যবহার গণনা করে না

    def test_validate_includes_delivery_quote(self):
        self.coupon()
        self.fill_cart(self.c)
        res = self.c.post("/coupons/validate/", {"code": "SAVE10", "district": "Dhaka"}, format="json")
        self.assertEqual(res.data["delivery_fee"], "80.00")
        self.assertEqual(res.data["total"], "260.00")  # ২০০ − ২০ + ৮০

    def test_invalid_empty_cart_and_auth(self):
        self.coupon()
        self.assertEqual(self.c.post("/coupons/validate/", {"code": "SAVE10"}, format="json").status_code, 400)  # cart খালি
        self.assertEqual(self.c.post("/coupons/validate/", {"code": "NOPE"}, format="json").data["valid"], False)
        self.assertEqual(self.anon.post("/coupons/validate/", {"code": "SAVE10"}, format="json").status_code, 401)

    def test_guessing_is_rate_limited(self):
        codes = [self.c.post("/coupons/validate/", {"code": f"G{i}"}, format="json").status_code for i in range(21)]
        self.assertEqual(codes[-1], 429)


class GuestTrackingTests(CheckoutBase):
    def setUp(self):
        super().setUp()
        self.order = Order.objects.get(pk=self.place().data["id"])

    def track(self, number=None, phone="01712345678"):
        return self.anon.post("/orders/track/", {"order_number": number or self.order.order_number, "phone": phone}, format="json")

    def test_correct_number_and_phone_in_any_format(self):
        for phone in ("01712345678", "+8801712345678", "8801712345678"):
            res = self.track(phone=phone)
            self.assertEqual(res.status_code, 200, phone)
        self.assertEqual(self.track(number=self.order.order_number.lower()).status_code, 200)
        self.assertEqual(res.data["order_number"], self.order.order_number)
        self.assertEqual(res.data["payment_status"], "unpaid")

    def test_response_exposes_no_personal_data(self):
        text = str(self.track().data)
        for secret in ("01712345678", "Road 1", "u@x.com", "full_name", "address", "customer"):
            self.assertNotIn(secret, text, secret)

    def test_wrong_phone_or_number_look_identical(self):
        wrong_phone = self.track(phone="01899999999")
        wrong_number = self.track(number="ORD-NOPE")
        self.assertEqual(wrong_phone.status_code, 404)
        self.assertEqual(wrong_number.status_code, 404)
        self.assertEqual(wrong_phone.data, wrong_number.data)
        self.assertEqual(self.anon.post("/orders/track/", {"order_number": self.order.order_number}, format="json").status_code, 400)

    def test_brute_force_is_throttled(self):
        codes = [self.track(phone=f"0171234{i:04d}").status_code for i in range(11)]
        self.assertEqual(codes[-1], 429)
        self.assertEqual(self.track().status_code, 429)  # ঠিক তথ্য দিলেও সীমার মধ্যে
