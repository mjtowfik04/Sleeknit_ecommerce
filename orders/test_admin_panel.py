"""Admin dashboard, admin order list/detail এবং user search/filter।"""
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from payments.models import Payment
from products.models import Category, Product
from users.models import User
from vendors.models import Store
from .models import Order, OrderItem, VendorOrder

D = Decimal


def client_for(user=None):
    client = APIClient()
    if user:
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(user).access_token}")
    return client


def items(data):
    return data["results"] if isinstance(data, dict) and "results" in data else data


class PanelBase(TestCase):
    def setUp(self):
        cache.clear()
        mk = lambda e, **k: User.objects.create_user(e, "pw12345678", name=e.split("@")[0].title(), user_name=e.split("@")[0], phone="01711111111", **k)
        self.admin = User.objects.create_superuser("admin@x.com", "pw12345678", name="Admin", user_name="admin")
        self.v1, self.v2 = mk("v1@x.com", role="vendor"), mk("v2@x.com", role="vendor")
        self.alice, self.bob = mk("alice@x.com"), mk("bob@x.com")
        self.s1 = Store.objects.create(user=self.v1, business_name="Store One", address="a", status="approved")
        self.s2 = Store.objects.create(user=self.v2, business_name="Store Two", address="b", status="approved")
        cat = Category.objects.create(name="c")
        self.p1 = Product.objects.create(store=self.s1, name="Tee", category=cat, description="d", price=100, stock=50)
        self.p2 = Product.objects.create(store=self.s2, name="Cap", category=cat, description="d", price=50, stock=3)
        self.adm, self.cust, self.vend, self.anon = client_for(self.admin), client_for(self.alice), client_for(self.v1), client_for()

    def order(self, customer, parts, status="pending", pay=None, phone="01712345678", number=None, age_days=0):
        """parts: [(store, product, qty)]"""
        total = sum(p.price * q for _, p, q in parts)
        order = Order.objects.create(customer=customer, full_name=customer.name, phone=phone, address="Road 9", subtotal=total, total_amount=total, status=status)
        if number:
            Order.objects.filter(pk=order.pk).update(order_number=number)
        if age_days:
            Order.objects.filter(pk=order.pk).update(created_at=timezone.now() - timedelta(days=age_days))
        for store, product, qty in parts:
            vo = VendorOrder.objects.create(order=order, store=store, subtotal=product.price * qty, status="cancelled" if status == "cancelled" else "pending")
            OrderItem.objects.create(vendor_order=vo, product=product, product_name=product.name, price=product.price, quantity=qty, subtotal=product.price * qty)
        if pay:
            method, pstatus, refund = pay
            Payment.objects.create(order=order, method=method, status=pstatus, amount=total, refund_amount=refund)
        order.refresh_from_db()
        return order


class DashboardTests(PanelBase):
    def test_only_admin(self):
        for client in (self.cust, self.vend):
            self.assertEqual(client.get("/admin-api/dashboard/").status_code, 403)
        self.assertEqual(self.anon.get("/admin-api/dashboard/").status_code, 401)

    def test_numbers(self):
        self.order(self.alice, [(self.s1, self.p1, 2)], pay=("sslcommerz", "success", D("20")))  # 200
        self.order(self.bob, [(self.s2, self.p2, 1)], status="cancelled")
        self.order(self.bob, [(self.s1, self.p1, 1), (self.s2, self.p2, 2)], status="delivered", pay=("cod", "success", D("0")))  # 200
        Store.objects.create(user=self.alice, business_name="Pending", address="p")
        Payment.objects.create(order=Order.objects.first(), method="sslcommerz", status="refund_due", amount=10, refund_amount=10)

        res = self.adm.get("/admin-api/dashboard/?days=30")
        self.assertEqual(res.status_code, 200, res.data)
        data = res.data
        self.assertEqual(data["orders"]["total_all_time"], 3)
        self.assertEqual(data["orders"]["by_status_all_time"], {"pending": 1, "cancelled": 1, "delivered": 1})
        self.assertEqual(D(data["orders"]["sales_in_period"]), D("400"))  # cancelled বাদ
        self.assertEqual(D(data["revenue_in_period"]), D("380"))  # 200-20 + 200-0
        self.assertEqual(data["needs_attention"]["stores_pending"], 1)
        self.assertEqual(data["needs_attention"]["refunds_due_count"], 1)
        self.assertEqual(data["stores"]["by_status"], {"approved": 2, "pending": 1})
        self.assertEqual(data["users"]["by_role"]["vendor"], 2)
        self.assertEqual(data["top_products"][0]["product_name"], "Tee")
        self.assertEqual(data["top_stores"][0]["store_name"], "Store One")
        self.assertEqual(data["products"]["low_stock"], 1)  # Cap stock=3
        self.assertEqual(len(data["daily"]), 30)
        self.assertEqual(sum(day["orders"] for day in data["daily"]), 2)

    def test_days_parameter_is_clamped(self):
        self.assertEqual(len(self.adm.get("/admin-api/dashboard/?days=9999").data["daily"]), 365)
        self.assertEqual(len(self.adm.get("/admin-api/dashboard/?days=abc").data["daily"]), 30)
        self.assertEqual(len(self.adm.get("/admin-api/dashboard/?days=0").data["daily"]), 1)

    def test_old_orders_fall_outside_period(self):
        self.order(self.alice, [(self.s1, self.p1, 1)], age_days=60)
        data = self.adm.get("/admin-api/dashboard/?days=30").data
        self.assertEqual(data["orders"]["in_period"], 0)
        self.assertEqual(data["orders"]["total_all_time"], 1)


class AdminOrdersTests(PanelBase):
    def setUp(self):
        super().setUp()
        self.o1 = self.order(self.alice, [(self.s1, self.p1, 2)], pay=("sslcommerz", "success", D("0")), number="ORD-AAA111")
        self.o2 = self.order(self.bob, [(self.s1, self.p1, 1), (self.s2, self.p2, 1)], status="cancelled", pay=("cod", "failed", D("0")), phone="01899999999", age_days=10)
        self.o3 = self.order(self.bob, [(self.s2, self.p2, 3)], pay=("cod", "pending", D("0")))

    def ids(self, query=""):
        res = self.adm.get(f"/admin-api/orders/{query}")
        self.assertEqual(res.status_code, 200, res.data)
        return {o["id"] for o in items(res.data)}

    def test_permissions(self):
        for client in (self.cust, self.vend):
            self.assertEqual(client.get("/admin-api/orders/").status_code, 403)
            self.assertEqual(client.get(f"/admin-api/orders/{self.o1.id}/").status_code, 403)
        self.assertEqual(self.anon.get("/admin-api/orders/").status_code, 401)

    def test_list_all_and_filters(self):
        self.assertEqual(self.ids(), {self.o1.id, self.o2.id, self.o3.id})
        self.assertEqual(self.ids("?status=cancelled"), {self.o2.id})
        self.assertEqual(self.ids("?payment_status=success"), {self.o1.id})
        self.assertEqual(self.ids("?method=cod"), {self.o2.id, self.o3.id})
        self.assertEqual(self.ids(f"?customer={self.bob.id}"), {self.o2.id, self.o3.id})
        self.assertEqual(self.ids("?status=bogus"), {self.o1.id, self.o2.id, self.o3.id})  # অচেনা মান উপেক্ষিত

    def test_store_filter_has_no_duplicates(self):
        res = self.adm.get(f"/admin-api/orders/?store={self.s2.id}")
        ids = [o["id"] for o in items(res.data)]
        self.assertEqual(sorted(ids), sorted([self.o2.id, self.o3.id]))
        self.assertEqual(len(ids), len(set(ids)))

    def test_search(self):
        self.assertEqual(self.ids("?search=ORD-AAA"), {self.o1.id})
        self.assertEqual(self.ids("?search=alice@x"), {self.o1.id})
        self.assertEqual(self.ids("?search=01899999999"), {self.o2.id})
        self.assertEqual(self.ids("?search=nothing-here"), set())

    def test_date_filters_and_validation(self):
        today = timezone.localdate()
        self.assertEqual(self.ids(f"?date_from={today.isoformat()}"), {self.o1.id, self.o3.id})
        self.assertEqual(self.ids(f"?date_to={(today - timedelta(days=5)).isoformat()}"), {self.o2.id})
        self.assertEqual(self.adm.get("/admin-api/orders/?date_from=31-12-2026").status_code, 400)

    def test_ordering_whitelist(self):
        res = self.adm.get("/admin-api/orders/?ordering=total_amount")
        totals = [D(o["total_amount"]) for o in items(res.data)]
        self.assertEqual(totals, sorted(totals))
        self.assertEqual(self.adm.get("/admin-api/orders/?ordering=customer__password").status_code, 200)

    def test_detail_has_everything_admin_needs(self):
        data = self.adm.get(f"/admin-api/orders/{self.o2.id}/").data
        self.assertEqual(data["customer"]["email"], "bob@x.com")
        self.assertEqual(data["address"], "Road 9")
        self.assertEqual(len(data["vendor_orders"]), 2)
        names = {i["product_name"] for v in data["vendor_orders"] for i in v["items"]}
        self.assertEqual(names, {"Tee", "Cap"})
        self.assertEqual(data["payments"][0]["method"], "cod")
        self.assertEqual(sorted(data["stores"]), ["Store One", "Store Two"])
        self.assertNotIn("password", str(data))

    def test_no_hard_delete_and_no_wholesale_replace(self):
        # Order কখনো মোছা যায় না; PUT/POST-ও নেই। শুধু PATCH (যোগাযোগের তথ্য) আছে
        for method in ("post", "put", "delete"):
            res = getattr(self.adm, method)(f"/admin-api/orders/{self.o1.id}/", {}, format="json")
            self.assertEqual(res.status_code, 405, method)


class UserSearchTests(PanelBase):
    def names(self, query):
        res = self.adm.get(f"/users/{query}")
        self.assertEqual(res.status_code, 200, res.data)
        return {u["email"] for u in items(res.data)}

    def test_search_filter_ordering(self):
        self.assertEqual(self.names("?search=alice"), {"alice@x.com"})
        self.assertEqual(self.names("?search=BOB"), {"bob@x.com"})
        self.assertEqual(self.names("?role=vendor"), {"v1@x.com", "v2@x.com"})
        User.objects.filter(pk=self.bob.pk).update(is_active=False)
        self.assertEqual(self.names("?is_active=false"), {"bob@x.com"})
        self.assertEqual(self.names("?is_staff=true"), {"admin@x.com"})
        self.assertEqual(self.names("?role=bogus"), {u.email for u in User.objects.all()})
        res = self.adm.get("/users/?ordering=-id")
        ids = [u["id"] for u in items(res.data)]
        self.assertEqual(ids, sorted(ids, reverse=True))
        self.assertEqual(self.adm.get("/users/?ordering=password").status_code, 200)  # সংবেদনশীল field দিয়ে sort নয়

    def test_still_admin_only(self):
        self.assertEqual(self.cust.get("/users/?search=a").status_code, 403)
