"""HttpOnly কুকি-ভিত্তিক JWT সেশন।

- access/refresh টোকেন কুকিতে (HttpOnly), ব্রাউজারের JavaScript পড়তে পারে না।
- কুকি দিয়ে authenticate হলে unsafe method (POST/PUT/PATCH/DELETE) এ CSRF বাধ্যতামূলক
  (double-submit: `csrftoken` কুকি = `X-CSRFToken` header)।
- Authorization: Bearer header এখনো চলে (server-to-server, টেস্ট) এবং তাতে CSRF লাগে না,
  কারণ ব্রাউজার নিজে থেকে এই header পাঠায় না।
"""
from django.conf import settings
from rest_framework import exceptions
from rest_framework.authentication import CSRFCheck
from rest_framework_simplejwt.authentication import JWTAuthentication

SAFE = ("GET", "HEAD", "OPTIONS", "TRACE")


def enforce_csrf(request):
    check = CSRFCheck(lambda r: None)
    check.process_request(request)
    reason = check.process_view(request, None, (), {})
    if reason:
        raise exceptions.PermissionDenied(f"CSRF Failed: {reason}")


class CookieJWTAuthentication(JWTAuthentication):
    def authenticate(self, request):
        if self.get_header(request) is not None:
            return super().authenticate(request)
        raw = request.COOKIES.get(settings.AUTH_COOKIE_ACCESS)
        if not raw:
            return None
        validated = self.get_validated_token(raw)
        user = self.get_user(validated)  # DB থেকে: নিষ্ক্রিয়/মোছা user সাথে সাথে বাদ
        if request.method not in SAFE:
            enforce_csrf(request)
        return user, validated


def _cookie_args():
    return {
        "httponly": True,
        "secure": settings.AUTH_COOKIE_SECURE,
        "samesite": settings.AUTH_COOKIE_SAMESITE,
        "domain": settings.AUTH_COOKIE_DOMAIN or None,
        "path": "/",
    }


def set_auth_cookies(response, access=None, refresh=None):
    if access:
        response.set_cookie(
            settings.AUTH_COOKIE_ACCESS, access,
            max_age=int(settings.SIMPLE_JWT["ACCESS_TOKEN_LIFETIME"].total_seconds()),
            **_cookie_args(),
        )
    if refresh:
        response.set_cookie(
            settings.AUTH_COOKIE_REFRESH, refresh,
            max_age=int(settings.SIMPLE_JWT["REFRESH_TOKEN_LIFETIME"].total_seconds()),
            **_cookie_args(),
        )


def clear_auth_cookies(response):
    for name in (settings.AUTH_COOKIE_ACCESS, settings.AUTH_COOKIE_REFRESH):
        # delete_cookie() Secure flag বাদ দেয়, তাই নিজে মেয়াদোত্তীর্ণ কুকি সেট করি
        response.set_cookie(
            name, "", max_age=0, expires="Thu, 01 Jan 1970 00:00:00 GMT",
            **_cookie_args(),
        )
