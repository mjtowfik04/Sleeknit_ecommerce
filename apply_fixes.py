import os
import secrets
import shutil
import sys

if not os.path.exists("manage.py"):
    sys.exit("Run this from the folder that has manage.py")
if "def unique_slug" not in open("products/models.py", encoding="utf-8").read():
    sys.exit("Run apply_slug.py first")
if "refund_amount" in open("payments/models.py", encoding="utf-8").read():
    sys.exit("Already applied")

pending = {}


def read(f):
    if f not in pending:
        with open(f, encoding="utf-8", newline="") as h:
            pending[f] = h.read().replace("\r\n", "\n")
    return pending[f]


def sub(f, old, new):
    text = read(f)
    if old not in text:
        sys.exit(f"Code is different from GitHub, nothing changed: {f}: {old[:60]!r}")
    pending[f] = text.replace(old, new, 1)


def cut(f, start, end, new):
    text = read(f)
    a = text.index(start)
    b = text.index(end, a) if end else len(text)
    pending[f] = text[:a] + new + text[b:]


# ---------- settings ----------
s = "Sleeknit/settings.py"
cut(s, "SIMPLE_JWT = {", "# Build paths", "")
sub(s, "from decouple import config\n", "from decouple import config, Csv\nimport dj_database_url\n")
cut(s, "SECRET_KEY = ", "AUTH_USER_MODEL", """SECRET_KEY = config('SECRET_KEY')

DEBUG = config('DEBUG', default=False, cast=bool)

ALLOWED_HOSTS = config('ALLOWED_HOSTS', default='', cast=Csv())

""")
sub(s, "    'phonenumber_field',\n", "    'phonenumber_field',\n    'corsheaders',\n")
sub(s, "    'django.middleware.security.SecurityMiddleware',\n", """    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'corsheaders.middleware.CorsMiddleware',
""")
cut(s, "DATABASES = {", "# Password validation", """DATABASES = {
    'default': dj_database_url.config(
        default=f"sqlite:///{(BASE_DIR / 'db.sqlite3').as_posix()}",
        conn_max_age=60,
    )
}


""")
sub(s, "STATIC_URL = 'static/'\n", """STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
# NID এখানে থাকবে, কোনো public URL নেই
PRIVATE_MEDIA_ROOT = BASE_DIR / 'private'
""")
sub(s, 'REST_FRAMEWORK = {\n', 'REST_FRAMEWORK = {\n    "EXCEPTION_HANDLER": "Sleeknit.exceptions.handler",\n    "NUM_PROXIES": config("NUM_PROXIES", default=None, cast=lambda v: int(v) if v else None),\n')
sub(s, "timedelta(days=7),\n    'REFRESH", "timedelta(minutes=30),\n    'REFRESH")
sub(s, "('JWT',),\n}\n\n# CORS", "('Bearer', 'JWT'),\n}\n\n# CORS")
cut(s, "# CORS_ALLOWED_ORIGINS", "# SSLCommerz", """CORS_ALLOWED_ORIGINS = config('CORS_ALLOWED_ORIGINS', default='', cast=Csv())
CSRF_TRUSTED_ORIGINS = config('CSRF_TRUSTED_ORIGINS', default='', cast=Csv())

# একাধিক worker হলে rate limit ঠিক রাখতে Redis লাগবে
REDIS_URL = config('REDIS_URL', default='')
if REDIS_URL:
    CACHES = {'default': {
        'BACKEND': 'django.core.cache.backends.redis.RedisCache',
        'LOCATION': REDIS_URL,
    }}

# HTTPS
if not DEBUG:
    SECURE_SSL_REDIRECT = config('SECURE_SSL_REDIRECT', default=True, cast=bool)
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = config('SECURE_HSTS_SECONDS', default=3600, cast=int)
    if config('BEHIND_PROXY', default=False, cast=bool):
        SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

""")
sub(s, "BACKEND_URL = config('BACKEND_URL', default='http://127.0.0.1:8000')", "BACKEND_URL = config('BACKEND_URL', default='http://127.0.0.1:8000')\nFRONTEND_URL = config('FRONTEND_URL', default='')")

sub("Sleeknit/urls.py", "include('payments.urls')),\n", "include('payments.urls')),\n    path('', include('wishlist.urls')),\n")

# ---------- users ----------
u = "users/serializer.py"
sub(u, "from django.contrib.auth import authenticate\n", "from django.contrib.auth import authenticate\nfrom django.contrib.auth.password_validation import validate_password\nfrom django.core.exceptions import ValidationError as DjangoValidationError\n")
sub(u, "    def create(self, validated_data):\n", """    def validate(self, attrs):
        data = {k: v for k, v in attrs.items() if k != "password"}
        try:
            validate_password(attrs["password"], User(**data))
        except DjangoValidationError as error:
            raise serializers.ValidationError({"password": error.messages})
        return attrs

    def create(self, validated_data):
""")
sub(u, '            "email",\n        ]\n\n\n# Login', '''            "email",
        ]

    def validate_user_name(self, value):
        others = User.objects.exclude(pk=self.instance.pk)
        if others.filter(user_name__iexact=value).exists():
            raise serializers.ValidationError("Username already exists")
        return value


# Login''')
sub(u, "        user = authenticate(\n", """        if not User.objects.filter(email=email).exists():
            match = User.objects.filter(email__iexact=email).first()
            email = match.email if match else email

        user = authenticate(
""")

# ---------- vendors ----------
m = "vendors/models.py"
sub(m, "from django.utils.text import slugify\n", """from django.core.files.storage import FileSystemStorage


def private_storage():
    return FileSystemStorage(location=settings.PRIVATE_MEDIA_ROOT)

""")
sub(m, 'upload_to="nid/"\n', 'upload_to="nid/",\n        storage=private_storage,\n')
v = "vendors/serializers.py"
sub(v, "        return attrs\n", """        store = self.instance
        if store and store.status == Store.Status.APPROVED:
            name = attrs.get("business_name", store.business_name)
            if name != store.business_name or "nid" in attrs:
                raise serializers.ValidationError(
                    "অনুমোদিত দোকানের নাম বা NID বদলাতে admin এর সাথে যোগাযোগ করুন।"
                )
        return attrs
""")
sub(v, '"logo", "nid", "status", "created_at",\n        ]', '"logo", "nid", "status", "created_at",\n        ]\n        extra_kwargs = {"nid": {"write_only": True}}')
w = "vendors/views.py"
sub(w, "from django.db.models import ProtectedError\n", "from django.db.models import ProtectedError\nfrom django.http import FileResponse, Http404\n")
sub(w, "    def perform_destroy(self, instance):", '''    @action(detail=True, methods=["get"])
    def nid(self, request, pk=None):
        """শুধু admin NID দেখতে পারবে"""
        store = self.get_object()
        if not store.nid or not store.nid.storage.exists(store.nid.name):
            raise Http404
        return FileResponse(store.nid.open("rb"))

    def perform_destroy(self, instance):''')

# ---------- payments ----------
p = "payments/models.py"
sub(p, '        REFUNDED = "refunded", "Refunded"\n', '        REFUNDED = "refunded", "Refunded"\n        REFUND_DUE = "refund_due", "Refund Due"\n')
sub(p, "    created_at = models", """    # কত টাকা গ্রাহককে ফেরত দিতে হবে
    refund_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    gateway_url = models.URLField(max_length=500, blank=True)

    created_at = models""")
sub("payments/serializers.py", '"amount", "status", "created_at",', '"amount", "status", "refund_amount", "created_at",')
sub("payments/admin.py", '"amount", "status", "created_at"]', '"amount", "status", "refund_amount", "created_at"]')

q = "payments/views.py"
sub(q, "import uuid\n", "import uuid\nfrom datetime import timedelta\n")
sub(q, "from django.db import transaction\n", "from django.conf import settings\nfrom django.db import transaction\nfrom django.http import HttpResponseRedirect\nfrom django.utils import timezone\n")
sub(q, "            cod.update(status=Payment.Status.FAILED)\n", """            cod.update(status=Payment.Status.FAILED)
            # চালু session থাকলে সেটাই ফেরত, নতুন করে খুলবে না
            open_payment = order.payments.filter(
                method=method, status=Payment.Status.PENDING,
                amount=order.total_amount,
                created_at__gte=timezone.now() - timedelta(minutes=30),
            ).exclude(gateway_url="").first()
            if open_payment:
                return Response(
                    {**PaymentSerializer(open_payment).data,
                     "payment_url": open_payment.gateway_url},
                    status=status.HTTP_201_CREATED,
                )
""")
sub(q, "        return Response(\n            {**PaymentSerializer(payment).data, \"payment_url\": url},", "        payment.gateway_url = url\n        payment.save(update_fields=[\"gateway_url\"])\n        return Response(\n            {**PaymentSerializer(payment).data, \"payment_url\": url},")
sub(q, "    if payment.status == Payment.Status.SUCCESS:", "    if payment.status in (\n        Payment.Status.SUCCESS, Payment.Status.REFUND_DUE, Payment.Status.REFUNDED\n    ):")
cut(q, "    with transaction.atomic():\n        order = Order.objects.select_for_update().get(pk=payment.order_id)", "class CallbackView", """    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=payment.order_id)
        payment.refresh_from_db()
        if payment.status != Payment.Status.PENDING and payment.status != Payment.Status.FAILED:
            return payment
        duplicate = order.payments.filter(status=Payment.Status.SUCCESS).exists()
        if duplicate or order.status == Order.Status.CANCELLED:
            # টাকা এসেছে কিন্তু রাখা যাবে না
            payment.status = Payment.Status.REFUND_DUE
            payment.refund_amount = payment.amount
        else:
            payment.status = Payment.Status.SUCCESS
            payment.refund_amount = max(payment.amount - order.total_amount, 0)
            order.payments.filter(
                method=Payment.Method.COD, status=Payment.Status.PENDING
            ).update(status=Payment.Status.FAILED)
            if order.status == Order.Status.PENDING:
                order.status = Order.Status.CONFIRMED
                order.save(update_fields=["status"])
        payment.save(update_fields=["status", "refund_amount"])
    return payment


""")
cut(q, "class ConfirmView(CallbackView):", None, '''def to_frontend(result, tran_id):
    query = urlencode({"tran_id": tran_id or ""})
    url = f"{settings.FRONTEND_URL.rstrip('/')}/payment/{result}?{query}"
    response = HttpResponseRedirect(url)
    response.status_code = 303
    return response


class IPNView(CallbackView):
    # SSLCommerz server থেকে আসে, তাই JSON
    def post(self, request):
        try:
            payment = confirm_payment(
                request.data.get("tran_id"), request.data.get("val_id")
            )
        except gateway.GatewayError as error:
            return Response({"error": str(error)}, status=status.HTTP_502_BAD_GATEWAY)

        if not payment:
            return Response(
                {"error": "Payment যাচাই করা যায়নি।"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(
            {"transaction_id": payment.transaction_id, "status": payment.status}
        )


class ConfirmView(IPNView):
    # গ্রাহকের browser এখানে আসে
    def post(self, request):
        response = super().post(request)
        if not settings.FRONTEND_URL:
            return response
        ok = response.status_code == 200 and response.data["status"] == "success"
        return to_frontend("success" if ok else "review", request.data.get("tran_id"))


class FailView(CallbackView):
    # fail এবং cancel
    def post(self, request):
        tran_id = request.data.get("tran_id")
        Payment.objects.filter(
            transaction_id=tran_id or "-",
            status=Payment.Status.PENDING,
        ).update(status=Payment.Status.FAILED)
        if settings.FRONTEND_URL:
            return to_frontend("failed", tran_id)
        return Response({"message": "Payment সম্পন্ন হয়নি।"})
''')
sub(q, "import uuid\n", "import uuid\nfrom urllib.parse import urlencode\n")
sub("payments/urls.py", "import ConfirmView, FailView,", "import ConfirmView, FailView, IPNView,")
sub("payments/urls.py", '"payments/ipn/", ConfirmView', '"payments/ipn/", IPNView')

# ---------- orders ----------
o = "orders/views.py"
sub(o, "        order.status = \"cancelled\"\n        order.save(update_fields=[\"status\"])\n        return Response(self.get_serializer(order).data)", "        order.status = \"cancelled\"\n        order.save(update_fields=[\"status\"])\n        order.payments.filter(status=\"pending\").update(status=\"failed\")\n        return Response(self.get_serializer(order).data)")
sub(o, "        if new == \"cancelled\":\n", """        paid = order.payments.filter(status="success").first()
        cod = order.payments.filter(method="cod", status="pending")
        if new != "cancelled" and not (paid or cod.exists()):
            raise serializers.ValidationError("Payment না হওয়া order নেওয়া যাবে না।")

        if new == "cancelled":
""")
sub(o, "            order.total_amount -= part.subtotal\n", """            order.total_amount -= part.subtotal
            if paid:  # admin এই টাকা ফেরত দেবে
                paid.refund_amount = min(paid.amount, paid.refund_amount + part.subtotal)
                paid.save(update_fields=["refund_amount"])
            cod.update(amount=order.total_amount)
""")
sub(o, '        order.save(update_fields=["status", "total_amount"])\n', '''        order.save(update_fields=["status", "total_amount"])
        if order.status == "delivered":
            cod.update(status="success", amount=order.total_amount)
        elif order.status == "cancelled":
            cod.update(status="failed")
''')

# ---------- new files ----------
new = {}
new["Sleeknit/exceptions.py"] = '''from django.db.models import ProtectedError
from rest_framework.response import Response
from rest_framework.views import exception_handler


def handler(exc, context):
    if isinstance(exc, ProtectedError):
        return Response(
            {"error": "এর সাথে অন্য তথ্য (যেমন order) যুক্ত, তাই delete করা যাবে না।"},
            status=400,
        )
    return exception_handler(exc, context)
'''
new["orders/management/__init__.py"] = ""
new["orders/management/commands/__init__.py"] = ""
new["orders/management/commands/cancel_unpaid_orders.py"] = '''from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from orders.models import Order
from orders.views import cancel_vendor_order


class Command(BaseCommand):
    help = "Cancel old unpaid orders and restore stock"

    def add_arguments(self, parser):
        parser.add_argument("--hours", type=int, default=24)

    def handle(self, *args, **options):
        limit = timezone.now() - timedelta(hours=options["hours"])
        ids = Order.objects.filter(
            status="pending", created_at__lt=limit
        ).values_list("pk", flat=True)
        count = 0
        for pk in list(ids):
            with transaction.atomic():
                order = Order.objects.select_for_update().get(pk=pk)
                paid_or_cod = order.payments.filter(status="success") | order.payments.filter(
                    method="cod", status="pending"
                )
                if order.status != "pending" or paid_or_cod.exists():
                    continue
                for part in order.vendor_orders.exclude(status="cancelled"):
                    cancel_vendor_order(part)
                order.status = "cancelled"
                order.save(update_fields=["status"])
                order.payments.filter(status="pending").update(status="failed")
                count += 1
        self.stdout.write(f"Cancelled {count} order(s)")
'''

TESTS = 'from datetime import timedelta\nfrom io import StringIO\nfrom unittest.mock import patch\n\nfrom django.core.cache import cache\nfrom django.core.management import call_command\nfrom django.test import TestCase, override_settings\nfrom django.utils import timezone\nfrom rest_framework.test import APIClient\nfrom rest_framework_simplejwt.tokens import RefreshToken\n\nfrom products.models import Category, Product, ProductSize\nfrom users.models import User\nfrom vendors.models import Store\nfrom .models import Order\n\n\n@override_settings(SSLCOMMERZ_STORE_ID="x", SSLCOMMERZ_STORE_PASSWORD="y", FRONTEND_URL="")\nclass SecurityFlowTests(TestCase):\n    def setUp(self):\n        cache.clear()\n        self.vendor = User.objects.create_user("v@x.com", "pw12345678", name="v", user_name="v")\n        self.user = User.objects.create_user("u@x.com", "pw12345678", name="u", user_name="u")\n        self.store = Store.objects.create(user=self.vendor, business_name="S", address="a", status="approved")\n        self.category = Category.objects.create(name="c")\n        self.product = Product.objects.create(\n            store=self.store, name="p", category=self.category,\n            description="d", price=100, stock=10)\n        self.size = ProductSize.objects.create(product=self.product, size="M", value="40")\n        self.c = self.client_for(self.user)\n        self.v = self.client_for(self.vendor)\n\n    def client_for(self, user):\n        client = APIClient()\n        client.credentials(HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(user).access_token}")\n        return client\n\n    def order(self):\n        self.c.post("/cart/items/", {"product": self.product.id, "size": self.size.id, "quantity": 2}, format="json")\n        data = self.c.post("/orders/", {"full_name": "a", "phone": "01712345678", "address": "d"}, format="json").data\n        return Order.objects.get(pk=data["id"])\n\n    def start(self, order, method="sslcommerz"):\n        with patch("payments.gateway.create_session", return_value="https://gw.test/1"):\n            return self.c.post("/payments/start/", {"order": order.id, "method": method}, format="json").data\n\n    def pay(self, tran_id):\n        result = {"status": "VALID", "tran_id": tran_id, "currency_type": "BDT", "amount": "200.00"}\n        with patch("payments.gateway.validate", return_value=result):\n            return APIClient().post("/payments/success/", {"tran_id": tran_id, "val_id": "1"})\n\n    def set_status(self, order, value):\n        part = order.vendor_orders.get()\n        return self.v.post(f"/vendor-orders/{part.id}/set_status/", {"status": value}, format="json")\n\n    def test_no_double_payment(self):\n        order = self.order()\n        first = self.start(order)\n        self.assertEqual(self.start(order)["transaction_id"], first["transaction_id"])\n        order.payments.update(created_at=timezone.now() - timedelta(hours=1))\n        second = self.start(order)\n        self.pay(first["transaction_id"])\n        self.pay(second["transaction_id"])\n        self.assertEqual(order.payments.filter(status="success").count(), 1)\n        self.assertEqual(order.payments.get(status="refund_due").refund_amount, 200)\n\n    def test_unpaid_blocked_and_paid_cancel_records_refund(self):\n        order = self.order()\n        self.assertEqual(self.set_status(order, "accepted").status_code, 400)\n        self.pay(self.start(order)["transaction_id"])\n        self.assertEqual(self.set_status(order, "accepted").status_code, 200)\n        self.set_status(order, "cancelled")\n        self.assertEqual(order.payments.get().refund_amount, 200)\n\n    def test_cod_delivered_is_paid(self):\n        order = self.order()\n        self.start(order, "cod")\n        for value in ["accepted", "processing", "shipped", "delivered"]:\n            self.assertEqual(self.set_status(order, value).status_code, 200)\n        self.assertEqual(order.payments.get().status, "success")\n\n    def test_unpaid_orders_cancelled_and_stock_restored(self):\n        order = self.order()\n        Order.objects.update(created_at=timezone.now() - timedelta(days=2))\n        call_command("cancel_unpaid_orders", stdout=StringIO())\n        order.refresh_from_db()\n        self.product.refresh_from_db()\n        self.assertEqual((order.status, self.product.stock), ("cancelled", 10))\n\n    def test_bugs(self):\n        self.assertEqual(self.c.get("/wishlist/").status_code, 200)\n        self.order()\n        self.assertEqual(self.v.delete(f"/products/{self.product.slug}/").status_code, 400)\n        self.assertEqual(self.v.delete(f"/stores/{self.store.id}/").status_code, 400)\n        admin = User.objects.create_superuser("a@x.com", "pw12345678", name="a", user_name="a")\n        self.assertEqual(self.client_for(admin).delete(f"/categories/{self.category.slug}/").status_code, 400)\n        rename = self.v.patch(f"/stores/{self.store.id}/", {"business_name": "Fake"}, format="json")\n        self.assertEqual(rename.status_code, 400)\n        self.assertEqual(self.c.patch("/profile/", {"user_name": "V"}, format="json").status_code, 400)\n        login = APIClient().post("/login/", {"email": "U@X.COM", "password": "pw12345678"})\n        self.assertEqual(login.status_code, 200)\n        weak = APIClient().post("/register/", {\n            "name": "n", "email": "n@x.com", "user_name": "n",\n            "phone": "01712345678", "password": "password"})\n        self.assertIn("password", weak.data)\n'
MIGRATIONS = {'payments/migrations/0002_payment_gateway_url_payment_refund_amount_and_more.py': "# Generated by Django 6.1.4 on 2026-12-17 17:08\n\nfrom django.db import migrations, models\n\n\nclass Migration(migrations.Migration):\n\n    dependencies = [\n        ('payments', '0001_initial'),\n    ]\n\n    operations = [\n        migrations.AddField(\n            model_name='payment',\n            name='gateway_url',\n            field=models.URLField(blank=True, max_length=500),\n        ),\n        migrations.AddField(\n            model_name='payment',\n            name='refund_amount',\n            field=models.DecimalField(decimal_places=2, default=0, max_digits=12),\n        ),\n        migrations.AlterField(\n            model_name='payment',\n            name='status',\n            field=models.CharField(choices=[('pending', 'Pending'), ('success', 'Success'), ('failed', 'Failed'), ('refunded', 'Refunded'), ('refund_due', 'Refund Due')], default='pending', max_length=20),\n        ),\n    ]\n", 'vendors/migrations/0003_alter_store_nid.py': "# Generated by Django 6.1.4 on 2026-12-17 17:08\n\nimport vendors.models\nfrom django.db import migrations, models\n\n\nclass Migration(migrations.Migration):\n\n    dependencies = [\n        ('vendors', '0002_store_status_alter_store_is_active'),\n    ]\n\n    operations = [\n        migrations.AlterField(\n            model_name='store',\n            name='nid',\n            field=models.ImageField(storage=vendors.models.private_storage, upload_to='nid/'),\n        ),\n    ]\n"}

new["orders/tests.py"] = TESTS
new["requirements.txt"] = """Django==6.1.4
djangorestframework==3.18.3
djangorestframework_simplejwt==5.5.1
drf-spectacular==0.30.0
python-decouple==3.8
django-phonenumber-field==9.1.0
phonenumbers==9.0.45
pillow==13.0.0
requests==2.34.2
urllib3==2.8.1
PyJWT==2.15.1
sqlparse==0.6.1
django-cors-headers==4.9.0
dj-database-url==3.1.2
psycopg[binary]==3.3.10
redis==8.2.1
whitenoise==6.12.0
gunicorn==27.0.1
"""
new.update(MIGRATIONS)

ignore = read(".gitignore").rstrip("\n")
new[".gitignore"] = ignore + "\nprivate/\n"

env = read(".env").rstrip("\n") if os.path.exists(".env") else ""
keys = {line.split("=")[0].strip() for line in env.split("\n")}
add = {
    "SECRET_KEY": secrets.token_urlsafe(50),
    "DEBUG": "True",
    "ALLOWED_HOSTS": "127.0.0.1,localhost",
}
lines = [f"{k}={v}" for k, v in add.items() if k not in keys]
new[".env"] = "\n".join(([env] if env else []) + lines) + "\n"

# সব মিলে গেলে তবেই লেখা শুরু
for path, text in {**pending, **new}.items():
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as out:
        out.write(text)

if os.path.isdir("media/nid"):
    os.makedirs("private", exist_ok=True)
    shutil.move("media/nid", "private/nid")
print("DONE")