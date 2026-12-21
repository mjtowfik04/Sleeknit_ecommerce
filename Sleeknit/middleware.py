from django.conf import settings
from django.http import HttpResponseForbidden


def client_ip(request):
    """NUM_PROXIES বিশ্বাসযোগ্য proxy ধরে আসল IP; X-Forwarded-For এর বাম দিক জাল করা যায়"""
    proxies = settings.REST_FRAMEWORK.get("NUM_PROXIES")
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if proxies and forwarded:
        parts = [p.strip() for p in forwarded.split(",") if p.strip()]
        if len(parts) >= proxies:
            return parts[-proxies]
    return request.META.get("REMOTE_ADDR", "")


class AdminAccessMiddleware:
    """Django admin শুধু ADMIN_ALLOWED_IPS থেকে। প্রোডাকশনে তালিকা খালি থাকলে বন্ধ।"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        prefix = "/" + settings.DJANGO_ADMIN_PATH.strip("/") + "/"
        if request.path.startswith(prefix) and not self.allowed(request):
            return HttpResponseForbidden("Forbidden")
        return self.get_response(request)

    @staticmethod
    def allowed(request):
        allowed = settings.ADMIN_ALLOWED_IPS
        if not allowed:
            return settings.DEBUG
        return client_ip(request) in allowed
