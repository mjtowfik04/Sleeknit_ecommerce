"""Backend Verification Report-এর ৯টি বিষয়ের regression test"""
import json
import os
import re
import subprocess
import sys
from datetime import timedelta
from unittest import mock

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from orders.models import Coupon, Order
from orders.pricing import CouponError, validate_coupon
from payments.models import Payment
from users.models import User
from vendors.models import Store

PW, NEW_PW = "Old-pass-123", "Brand-new-pass-77"


def make(email, **extra):
    return User.objects.create_user(email, PW, name="n", user_name=email.split("@")[0], **extra)


def login(email, password=PW):
    client = APIClient()
    return client, client.post("/login/", {"email": email, "password": password}, format="json")


class Base(TestCase):
    def setUp(self):
        cache.clear()


class CookieAndRoleTests(Base):
    def test_every_cookie_is_secure_on_login_and_logout(self):
        make("a@x.com", is_staff=True)
        client, res = login("a@x.com")
        for name in ("sk_access", "sk_refresh", "csrftoken"):
            self.assertTrue(res.cookies[name]["secure"], name)
        out = client.post("/logout/", HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value)
        self.assertEqual(out.status_code, 200)
        for name in ("sk_access", "sk_refresh"):
            self.assertTrue(out.cookies[name]["secure"], name)
            self.assertEqual(out.cookies[name]["max-age"], 0)

    def test_admin_role_and_flags(self):
        make("a@x.com", is_staff=True)
        make("c@x.com")
        client, res = login("a@x.com")
        self.assertEqual(res.data["user"]["role"], "admin")
        profile = client.get("/profile/").data
        self.assertEqual((profile["role"], profile["is_staff"], profile["is_superuser"]),
                         ("admin", True, False))
        roles = lambda q: {u["email"] for u in client.get(f"/users/?role={q}").data["results"]}
        self.assertEqual(roles("admin"), {"a@x.com"})
        self.assertEqual(roles("customer"), {"c@x.com"})

    def test_profile_patch_cannot_grant_staff(self):
        user = make("c@x.com")
        client, _ = login("c@x.com")
        res = client.patch("/profile/", {"is_staff": True, "is_superuser": True, "role": "admin"},
                           format="json", HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value)
        self.assertEqual(res.status_code, 200)
        user.refresh_from_db()
        self.assertEqual((user.is_staff, user.is_superuser, user.role), (False, False, "customer"))


class MyStoreTests(Base):
    def test_only_own_store(self):
        a, b, empty = (make(f"{n}@x.com", role="vendor") for n in ("a", "b", "e"))
        make("c@x.com")
        for user in (a, b):
            Store.objects.create(user=user, business_name=user.email, address="x")
        self.assertEqual(login("a@x.com")[0].get("/stores/me/").data["business_name"], "a@x.com")
        self.assertEqual(login("e@x.com")[0].get("/stores/me/").status_code, 404)
        self.assertEqual(login("c@x.com")[0].get("/stores/me/").status_code, 403)
        self.assertEqual(APIClient().get("/stores/me/").status_code, 401)


class AdminListTests(Base):
    def setUp(self):
        super().setUp()
        make("a@x.com", is_staff=True)
        self.customer = make("c@x.com")
        self.admin = login("a@x.com")[0]
        self.other = login("c@x.com")[0]

    def test_payments(self):
        order = Order.objects.create(customer=self.customer, full_name="C", phone="017",
                                     address="x", total_amount=100)
        Payment.objects.create(order=order, method="cod", amount=100)
        res = self.admin.get("/admin-api/payments/?method=cod&status=pending")
        self.assertEqual(res.data["count"], 1)
        self.assertEqual(res.data["results"][0]["customer_email"], "c@x.com")
        self.assertEqual(self.admin.get("/admin-api/payments/?status=success").data["count"], 0)
        self.assertEqual(self.other.get("/admin-api/payments/").status_code, 403)
        self.assertEqual(APIClient().get("/admin-api/payments/").status_code, 401)
        with self.settings(SSLCOMMERZ_STORE_ID=""):
            res = self.other.post("/payments/start/", {"order": order.pk, "method": "sslcommerz"},
                                  format="json", HTTP_X_CSRFTOKEN=self.other.cookies["csrftoken"].value)
        self.assertEqual(res.status_code, 400)
        self.assertEqual(Payment.objects.get().status, "pending")

    def test_coupon_status_matches_validation(self):
        now, day = timezone.now(), timedelta(days=1)
        cases = {
            "active": {}, "inactive": {"is_active": False, "expires_at": now - day},
            "scheduled": {"starts_at": now + day}, "expired": {"expires_at": now - day},
            "exhausted": {"usage_limit": 0},
        }
        for state, extra in cases.items():
            Coupon.objects.create(code=state, discount_type="fixed", value=10, **extra)
        rows = self.admin.get("/admin-api/coupons/").data["results"]
        self.assertEqual({r["code"]: r["status"] for r in rows}, {s.upper(): s for s in cases})
        for state in cases:
            found = self.admin.get(f"/admin-api/coupons/?status={state}").data["results"]
            self.assertEqual([r["code"] for r in found], [state.upper()])
            if state == "active":
                validate_coupon(state, self.customer, 100)
            else:
                with self.assertRaises(CouponError):
                    validate_coupon(state, self.customer, 100)
        self.assertEqual(self.admin.get("/admin-api/coupons/?expired=true").data["count"], 2)
        self.assertEqual(self.other.get("/admin-api/coupons/").status_code, 403)


class PasswordSessionTests(Base):
    def test_change_invalidates_old_access_and_refresh(self):
        make("u@x.com")
        first, _ = login("u@x.com")
        second, _ = login("u@x.com")
        res = first.post("/password/change/", {"old_password": PW, "new_password": NEW_PW},
                         format="json", HTTP_X_CSRFTOKEN=first.cookies["csrftoken"].value)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(first.get("/profile/").status_code, 200)
        self.assertEqual(second.get("/profile/").status_code, 401)

    def test_password_changed_elsewhere_blocks_refresh(self):
        user = make("u@x.com")
        client, _ = login("u@x.com")
        refresh = client.cookies["sk_refresh"].value
        user.set_password(NEW_PW)  # যেমন Django admin থেকে
        user.save()
        res = APIClient().post("/token/refresh/", {"refresh": refresh}, format="json")
        self.assertEqual(res.status_code, 401)

    def test_reset_token_expires(self):
        make("u@x.com")
        APIClient().post("/password/forgot/", {"email": "u@x.com"}, format="json")
        uid, token = re.findall(r"(?:uid|token)=([^\s&]+)", mail.outbox[0].body)
        later = default_token_generator._now() + timedelta(seconds=settings.PASSWORD_RESET_TIMEOUT + 1)
        body = {"uid": uid, "token": token, "new_password": NEW_PW}
        with mock.patch.object(default_token_generator, "_now", return_value=later):
            self.assertEqual(APIClient().post("/password/reset/", body, format="json").status_code, 400)

    def test_oversized_uid_is_rejected(self):
        body = {"uid": "OTk5OTk5OTk5OTk5OTk5OTk5OTk5OTk5OTk", "token": "x", "new_password": NEW_PW}
        self.assertEqual(APIClient().post("/password/reset/", body, format="json").status_code, 400)


class DeploymentSettingsTests(SimpleTestCase):
    """settings import-এর সময় ঠিক হয়, তাই আলাদা process-এ যাচাই"""

    def load(self, **env):
        code = ("import json,django;django.setup();from django.conf import settings as s;"
                "from django.test import Client;c=Client();"
                "print(json.dumps([s.DEBUG,s.AUTH_COOKIE_SECURE,s.CSRF_COOKIE_SECURE,"
                "[c.get(u,secure=True,HTTP_HOST='api.test').status_code "
                "for u in ('/schema/','/swagger/','/redoc/')]]))")
        env = {**os.environ, "DJANGO_SETTINGS_MODULE": "Sleeknit.settings", **env}
        return subprocess.run([sys.executable, "-c", code], env=env, cwd=settings.BASE_DIR,
                              capture_output=True, text=True, timeout=60)

    def test_deployed_ignores_debug_true_and_hides_docs(self):
        out = self.load(VERCEL_ENV="production", DEBUG="True", COOKIE_SECURE="False",
                        API_DOCS_ENABLED="False", ALLOWED_HOSTS="api.test")
        self.assertEqual(json.loads(out.stdout), [False, True, True, [404, 404, 404]], out.stderr)

    def test_enabled_docs_are_staff_only_even_in_debug(self):
        out = self.load(VERCEL_ENV="", DEBUG="True", API_DOCS_ENABLED="True", ALLOWED_HOSTS="api.test")
        codes = json.loads(out.stdout)[3]
        self.assertTrue(all(c in (401, 403) for c in codes), (codes, out.stderr))

    def test_wildcard_host_is_refused_in_production(self):
        out = self.load(VERCEL_ENV="production", ALLOWED_HOSTS="*")
        self.assertIn("ImproperlyConfigured", out.stderr)
