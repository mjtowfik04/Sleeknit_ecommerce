"""Throttle: trusted SSR (Next.js server) request কে আলাদা করে, বাকিদের limit ঠিক রাখে।

Next.js server থেকে সব ভিজিটরের request একই IP থেকে আসে, তাই per-IP anon limit
storefront ভেঙে দেয়। SSR_API_KEY মিললে শুধু সেই request throttle থেকে ছাড় পায়।
Header ছাড়া/ভুল key হলে সাধারণ limit-ই খাটে।
"""
import hmac

from django.conf import settings
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle


def is_trusted_ssr(request):
    expected = getattr(settings, "SSR_API_KEY", "")
    given = request.META.get("HTTP_X_SSR_KEY", "")
    return bool(expected) and bool(given) and hmac.compare_digest(given, expected)


class _SSRBypass:
    def allow_request(self, request, view):
        if is_trusted_ssr(request):
            return True
        return super().allow_request(request, view)


class AnonThrottle(_SSRBypass, AnonRateThrottle):
    scope = "anon"


class UserThrottle(_SSRBypass, UserRateThrottle):
    scope = "user"


class CatalogAnonThrottle(_SSRBypass, AnonRateThrottle):
    """পাবলিক catalog (products, categories) এর জন্য আলাদা, বেশি limit"""
    scope = "catalog_anon"
