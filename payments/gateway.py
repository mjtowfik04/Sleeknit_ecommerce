"""SSLCommerz v4 API"""
import requests
from django.conf import settings


class GatewayError(Exception):
    pass


def _base_url():
    name = "sandbox" if settings.SSLCOMMERZ_SANDBOX else "securepay"
    return f"https://{name}.sslcommerz.com"


def _credentials():
    if not (settings.SSLCOMMERZ_STORE_ID and settings.SSLCOMMERZ_STORE_PASSWORD):
        raise GatewayError("SSLCommerz store id/password সেট করা নেই।")
    return {
        "store_id": settings.SSLCOMMERZ_STORE_ID,
        "store_passwd": settings.SSLCOMMERZ_STORE_PASSWORD,
    }


def _call(method, path, **kwargs):
    try:
        response = requests.request(method, _base_url() + path, timeout=30, **kwargs)
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as error:
        raise GatewayError("SSLCommerz এর সাথে যোগাযোগ করা যাচ্ছে না।") from error


def create_session(payment, user):
    order = payment.order
    base = settings.BACKEND_URL.rstrip("/")
    data = {
        **_credentials(),
        "total_amount": str(payment.amount),
        "currency": "BDT",
        "tran_id": payment.transaction_id,
        "success_url": f"{base}/payments/success/",
        "fail_url": f"{base}/payments/fail/",
        "cancel_url": f"{base}/payments/cancel/",
        "ipn_url": f"{base}/payments/ipn/",
        "cus_name": order.full_name,
        "cus_email": user.email,
        "cus_phone": order.phone,
        "cus_add1": order.address,
        "cus_city": "Dhaka",
        "cus_country": "Bangladesh",
        "shipping_method": "NO",
        "product_name": order.order_number,
        "product_category": "clothing",
        "product_profile": "general",
    }
    result = _call("POST", "/gwprocess/v4/api.php", data=data)
    if result.get("status") != "SUCCESS" or not result.get("GatewayPageURL"):
        raise GatewayError(result.get("failedreason") or "Payment শুরু করা যায়নি।")
    return result["GatewayPageURL"]


def validate(val_id):
    params = {**_credentials(), "val_id": val_id, "format": "json"}
    return _call("GET", "/validator/api/validationserverAPI.php", params=params)