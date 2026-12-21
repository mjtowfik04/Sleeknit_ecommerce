from django.conf import settings
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken

from .models import User


class CookieSessionTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            "c@x.com", "pw12345678", name="c", user_name="c"
        )
        self.client = APIClient(enforce_csrf_checks=True)

    def login(self):
        return self.client.post(
            "/login/", {"email": "c@x.com", "password": "pw12345678"}, format="json"
        )

    def csrf(self):
        return {"HTTP_X_CSRFTOKEN": self.client.cookies["csrftoken"].value}

    def test_login_sets_httponly_cookies_and_no_tokens_in_body(self):
        response = self.login()
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("access", response.data)
        self.assertNotIn("refresh", response.data)
        for name in (settings.AUTH_COOKIE_ACCESS, settings.AUTH_COOKIE_REFRESH):
            self.assertTrue(response.cookies[name]["httponly"])
            self.assertEqual(response.cookies[name]["samesite"], "Lax")
        self.assertIn("csrftoken", response.cookies)

    def test_cookie_authenticates_safe_requests(self):
        self.login()
        self.assertEqual(self.client.get("/profile/").status_code, 200)

    def test_unsafe_cookie_request_needs_csrf(self):
        self.login()
        denied = self.client.patch("/profile/", {"name": "n"}, format="json")
        self.assertEqual(denied.status_code, 403)
        ok = self.client.patch("/profile/", {"name": "n"}, format="json", **self.csrf())
        self.assertEqual(ok.status_code, 200)

    def test_refresh_rotates_via_cookie_and_requires_csrf(self):
        self.login()
        old = self.client.cookies[settings.AUTH_COOKIE_REFRESH].value
        self.assertEqual(self.client.post("/token/refresh/").status_code, 403)
        response = self.client.post("/token/refresh/", **self.csrf())
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("refresh", response.data)
        self.assertNotEqual(self.client.cookies[settings.AUTH_COOKIE_REFRESH].value, old)
        # পুরনো refresh blacklist হয়েছে
        reuse = APIClient().post("/token/refresh/", {"refresh": old}, format="json")
        self.assertEqual(reuse.status_code, 401)

    def test_logout_blacklists_and_clears_cookies(self):
        self.login()
        response = self.client.post("/logout/", **self.csrf())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(BlacklistedToken.objects.count(), 1)
        self.assertEqual(
            response.cookies[settings.AUTH_COOKIE_ACCESS].value, ""
        )
        self.assertEqual(
            response.cookies[settings.AUTH_COOKIE_REFRESH].value, ""
        )

    def test_deactivated_user_loses_access_immediately(self):
        self.login()
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertEqual(self.client.get("/profile/").status_code, 401)

    def test_bearer_header_still_works_without_csrf(self):
        from rest_framework_simplejwt.tokens import RefreshToken

        api = APIClient(enforce_csrf_checks=True)
        api.credentials(
            HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(self.user).access_token}"
        )
        self.assertEqual(api.patch("/profile/", {"name": "x"}, format="json").status_code, 200)
