"""Vendor A vs Vendor B আইসোলেশন, admin authorization ও role-escalation টেস্ট।

সব attack বাস্তব JWT (Bearer) দিয়ে করা হয়; প্রতিটা টেস্ট শেষে DB-তে ডেটা অপরিবর্তিত কিনাও দেখা হয়।
এই ফাইলে অননুমোদিত প্রবেশ "403 বা 404" ধরা হয়; সঠিক নীতি (কোথায় ঠিক কোনটা) test_access_policy.py-তে কঠোরভাবে যাচাই হয়।
"""
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from orders.models import Order, OrderItem, VendorOrder
from payments.models import Payment
from products.models import Category, Product, ProductImage, ProductSize
from users.models import User
from vendors.models import Store

PASSWORD = "pw12345678"
DENIED = (403, 404)


def rows(data):
    """paginated হোক বা সাধারণ তালিকা, সারিগুলো ফেরত দেয়"""
    return data["results"] if isinstance(data, dict) else data


def client_for(user=None):
    client = APIClient()
    if user:
        token = RefreshToken.for_user(user).access_token
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


def make_user(email, role="customer", **extra):
    return User.objects.create_user(
        email, PASSWORD, name=email, user_name=email.split("@")[0], role=role, **extra
    )


class BaseCase(TestCase):
    def setUp(self):
        cache.clear()
        self.category = Category.objects.create(name="Cat")

        self.vendor_a = make_user("a@x.com", "vendor")
        self.vendor_b = make_user("b@x.com", "vendor")
        self.customer = make_user("c@x.com")
        self.customer2 = make_user("c2@x.com")
        self.admin = User.objects.create_superuser(
            "admin@x.com", PASSWORD, name="admin", user_name="admin"
        )

        self.store_a = Store.objects.create(
            user=self.vendor_a, business_name="A", address="a", status="approved")
        self.store_b = Store.objects.create(
            user=self.vendor_b, business_name="B", address="b", status="approved")

        self.product_a = self.product(self.store_a, "Product A")
        self.product_b = self.product(self.store_b, "Product B")
        self.product_b_pending = self.product(self.store_b, "Pending B", status="pending")

        self.image_b = ProductImage.objects.create(
            product=self.product_b, image="products/images/b.jpg")
        self.size_b = ProductSize.objects.create(
            product=self.product_b, size="M", value="40")

        self.a = client_for(self.vendor_a)
        self.b = client_for(self.vendor_b)
        self.cust = client_for(self.customer)
        self.cust2 = client_for(self.customer2)
        self.adm = client_for(self.admin)
        self.anon = client_for()

    def product(self, store, name, **extra):
        return Product.objects.create(
            store=store, name=name, category=self.category,
            description="d", price=100, stock=10, **extra)

    def assertDenied(self, response, msg=None):
        self.assertIn(response.status_code, DENIED, msg or response.data)


class VendorIsolationTests(BaseCase):
    # ---------- Products ----------
    def test_vendor_a_cannot_edit_or_delete_vendor_b_product(self):
        slug = self.product_b.slug
        self.assertDenied(self.a.patch(f"/products/{slug}/", {"name": "Hacked"}, format="json"))
        self.assertDenied(self.a.delete(f"/products/{slug}/"))
        self.product_b.refresh_from_db()
        self.assertEqual(self.product_b.name, "Product B")
        self.assertTrue(Product.objects.filter(pk=self.product_b.pk).exists())

    def test_vendor_a_cannot_read_vendor_b_private_product(self):
        slug = self.product_b_pending.slug
        self.assertDenied(self.a.get(f"/products/{slug}/"))
        self.assertEqual(self.b.get(f"/products/{slug}/").status_code, 200)
        listed = self.a.get("/products/").data
        names = [p["name"] for p in rows(listed)]
        self.assertNotIn("Pending B", names)

    # ---------- Images / sizes ----------
    def test_vendor_a_cannot_modify_vendor_b_images(self):
        url = f"/product-images/{self.image_b.pk}/"
        self.assertDenied(self.a.patch(url, {"is_primary": True}, format="json"))
        self.assertDenied(self.a.delete(url))
        self.assertTrue(ProductImage.objects.filter(pk=self.image_b.pk).exists())
        self.image_b.refresh_from_db()
        self.assertFalse(self.image_b.is_primary)

    def test_vendor_a_cannot_modify_vendor_b_sizes(self):
        url = f"/product-sizes/{self.size_b.pk}/"
        self.assertDenied(self.a.patch(url, {"value": "99"}, format="json"))
        self.assertDenied(self.a.delete(url))
        self.size_b.refresh_from_db()
        self.assertEqual(self.size_b.value, "40")

    def test_vendor_a_cannot_attach_size_to_vendor_b_product(self):
        response = self.a.post(
            "/product-sizes/",
            {"product": self.product_b.pk, "size": "L", "value": "42"},
            format="json",
        )
        self.assertDenied(response)
        self.assertEqual(self.product_b.sizes.count(), 1)

    def test_vendor_a_cannot_move_own_size_to_vendor_b_product(self):
        own = ProductSize.objects.create(product=self.product_a, size="S", value="1")
        response = self.a.patch(
            f"/product-sizes/{own.pk}/", {"product": self.product_b.pk}, format="json")
        self.assertDenied(response)
        own.refresh_from_db()
        self.assertEqual(own.product_id, self.product_a.pk)

    def test_customer_and_pending_vendor_cannot_create_products(self):
        payload = {
            "name": "X", "category_id": self.category.pk,
            "description": "d", "price": "10.00", "stock": 1,
        }
        self.assertDenied(self.cust.post("/products/", payload, format="json"))
        pending = make_user("p@x.com", "vendor")
        Store.objects.create(user=pending, business_name="P", address="p")  # pending
        self.assertDenied(client_for(pending).post("/products/", payload, format="json"))
        self.assertFalse(Product.objects.filter(name="X").exists())

    # ---------- Stores ----------
    def test_vendor_a_cannot_modify_vendor_b_store(self):
        url = f"/stores/{self.store_b.pk}/"
        self.assertDenied(self.a.patch(url, {"address": "pwned"}, format="json"))
        self.assertDenied(self.a.delete(url))
        self.store_b.refresh_from_db()
        self.assertEqual(self.store_b.address, "b")

    def test_vendor_cannot_self_approve_store(self):
        pending = make_user("p@x.com", "vendor")
        store = Store.objects.create(user=pending, business_name="P", address="p")
        response = client_for(pending).patch(
            f"/stores/{store.pk}/", {"status": "approved", "is_active": True}, format="json")
        self.assertEqual(response.status_code, 200)
        store.refresh_from_db()
        self.assertEqual((store.status, store.is_active), ("pending", False))

    # ---------- Orders ----------
    def make_order_for_store_b(self):
        order = Order.objects.create(
            customer=self.customer, full_name="n", phone="01712345678",
            address="d", total_amount=100)
        part = VendorOrder.objects.create(order=order, store=self.store_b, subtotal=100)
        OrderItem.objects.create(
            vendor_order=part, product=self.product_b, product_name="Product B",
            price=100, quantity=1, subtotal=100)
        return order, part

    def test_vendor_a_cannot_view_or_update_vendor_b_orders(self):
        order, part = self.make_order_for_store_b()
        listed = self.a.get("/vendor-orders/").data
        self.assertEqual(len(rows(listed)), 0)
        self.assertDenied(self.a.get(f"/vendor-orders/{part.pk}/"))
        self.assertDenied(self.a.post(
            f"/vendor-orders/{part.pk}/set_status/", {"status": "accepted"}, format="json"))
        part.refresh_from_db()
        self.assertEqual(part.status, "pending")
        # মালিক দেখতে পারে
        self.assertEqual(self.b.get(f"/vendor-orders/{part.pk}/").status_code, 200)

    def test_customer_cannot_use_vendor_orders(self):
        _, part = self.make_order_for_store_b()
        self.assertDenied(self.cust.get(f"/vendor-orders/{part.pk}/"))
        self.assertDenied(self.cust.post(
            f"/vendor-orders/{part.pk}/set_status/", {"status": "accepted"}, format="json"))

    def test_customer_cannot_see_or_cancel_other_customers_order(self):
        order, _ = self.make_order_for_store_b()
        self.assertDenied(self.cust2.get(f"/orders/{order.pk}/"))
        self.assertDenied(self.cust2.post(f"/orders/{order.pk}/cancel/"))
        order.refresh_from_db()
        self.assertEqual(order.status, "pending")

    def test_customer_cannot_pay_or_read_other_customers_payment(self):
        order, _ = self.make_order_for_store_b()
        payment = Payment.objects.create(order=order, method="cod", amount=100)
        response = self.cust2.post(
            "/payments/start/", {"order": order.pk, "method": "cod"}, format="json")
        self.assertIn(response.status_code, (400,) + DENIED)
        self.assertDenied(self.cust2.get(f"/payments/{payment.pk}/"))
        self.assertEqual(Payment.objects.filter(order=order).count(), 1)

    def test_anonymous_gets_401_on_private_endpoints(self):
        for method, url in [
            ("get", "/vendor-orders/"), ("get", "/orders/"), ("get", "/profile/"),
            ("get", "/payments/"), ("post", "/products/"),
        ]:
            self.assertEqual(getattr(self.anon, method)(url).status_code, 401, url)


class AdminAuthorizationTests(BaseCase):
    def admin_calls(self):
        """(method, url, body) — কেবল admin পারবে"""
        return [
            ("get", "/users/", None),
            ("get", f"/users/{self.customer.pk}/", None),
            ("patch", f"/users/{self.customer.pk}/", {"name": "Renamed"}),
            ("delete", f"/users/{self.customer2.pk}/", None),
            ("get", "/admin-api/stores/", None),
            ("get", f"/admin-api/stores/{self.store_a.pk}/", None),
            ("post", f"/admin-api/stores/{self.store_a.pk}/suspend/", {}),
            ("post", f"/admin-api/stores/{self.store_a.pk}/approve/", {}),
            ("delete", f"/admin-api/stores/{self.store_a.pk}/", None),
            ("post", "/categories/", {"name": "New"}),
            ("patch", f"/categories/{self.category.slug}/", {"name": "Edited"}),
            ("delete", f"/categories/{self.category.slug}/", None),
        ]

    def call(self, client, method, url, body):
        kwargs = {"format": "json"} if body is not None else {}
        return getattr(client, method)(url, *([body] if body is not None else []), **kwargs)

    def test_customer_and_vendor_get_403_on_every_admin_operation(self):
        for name, client in (("customer", self.cust), ("vendor", self.a)):
            for method, url, body in self.admin_calls():
                response = self.call(client, method, url, body)
                self.assertEqual(response.status_code, 403, f"{name} {method} {url}")
        # কিছুই বদলায়নি
        self.store_a.refresh_from_db()
        self.assertEqual(self.store_a.status, "approved")
        self.assertTrue(User.objects.filter(pk=self.customer2.pk).exists())
        self.assertTrue(Category.objects.filter(pk=self.category.pk).exists())

    def test_anonymous_gets_401_on_admin_operations(self):
        for method, url, body in self.admin_calls():
            response = self.call(self.anon, method, url, body)
            self.assertEqual(response.status_code, 401, f"{method} {url}")

    def test_admin_can_perform_admin_operations(self):
        for method, url, body in self.admin_calls()[:7]:
            response = self.call(self.adm, method, url, body)
            self.assertIn(response.status_code, (200, 201, 204), f"{method} {url} {response.data}")
        self.store_a.refresh_from_db()
        self.assertEqual(self.store_a.status, "suspended")

    def test_store_suspension_hides_vendor_products(self):
        self.adm.post(f"/admin-api/stores/{self.store_b.pk}/suspend/", {}, format="json")
        listed = self.anon.get("/products/").data
        names = [p["name"] for p in rows(listed)]
        self.assertNotIn("Product B", names)
        self.assertIn("Product A", names)

    # ---------- Role escalation ----------
    def test_profile_update_cannot_escalate_role_or_staff(self):
        response = self.cust.patch(
            "/profile/",
            {"role": "vendor", "is_staff": True, "is_superuser": True, "name": "ok"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.role, "customer")
        self.assertFalse(self.customer.is_staff or self.customer.is_superuser)
        self.assertEqual(self.customer.name, "ok")
        self.assertEqual(self.cust.get("/users/").status_code, 403)

    def test_registration_cannot_create_staff_or_unknown_role(self):
        base = {
            "name": "n", "email": "n@x.com", "user_name": "nn",
            "phone": "01712345678", "password": "Str0ng-pass-99",
        }
        evil = APIClient().post("/register/", {**base, "role": "admin", "is_staff": True}, format="json")
        self.assertEqual(evil.status_code, 400)
        ok = APIClient().post("/register/", {**base, "is_staff": True, "is_superuser": True}, format="json")
        self.assertEqual(ok.status_code, 201)
        created = User.objects.get(email="n@x.com")
        self.assertFalse(created.is_staff or created.is_superuser)

    def test_forged_jwt_claims_do_not_grant_admin(self):
        token = RefreshToken.for_user(self.customer).access_token
        token["is_staff"] = True
        token["is_superuser"] = True
        token["role"] = "admin"
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")  # সঠিক signature, জাল claim
        self.assertEqual(client.get("/users/").status_code, 403)
        # signature ভাঙা token অগ্রহণযোগ্য
        tampered = APIClient()
        tampered.credentials(HTTP_AUTHORIZATION=f"Bearer {str(token)[:-3]}abc")
        self.assertEqual(tampered.get("/profile/").status_code, 401)
