import os
from pathlib import Path
from datetime import timedelta
from decouple import config, Csv
from django.core.exceptions import ImproperlyConfigured
import dj_database_url
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
import cloudinary

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = config('SECRET_KEY')
# Vercel-এর production/preview-তে env ভুল করে DEBUG=True থাকলেও বন্ধ থাকবে
IS_DEPLOYED = os.environ.get('VERCEL_ENV') in ('production', 'preview')
DEBUG = False if IS_DEPLOYED else config('DEBUG', default=False, cast=bool)

ALLOWED_HOSTS = [
    host for host in config('ALLOWED_HOSTS', default='127.0.0.1,localhost', cast=Csv()) if host
]
# Vercel নিজের দেওয়া domain-গুলো (scheme ছাড়া)
ALLOWED_HOSTS += [
    os.environ[name] for name in ('VERCEL_URL', 'VERCEL_PROJECT_PRODUCTION_URL')
    if IS_DEPLOYED and os.environ.get(name)
]
if not DEBUG and '*' in ALLOWED_HOSTS:
    raise ImproperlyConfigured("Production-এ ALLOWED_HOSTS='*' চলবে না; আসল domain দিন।")
AUTH_USER_MODEL = 'users.User'

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'cloudinary',  # cloudinary_storage ইচ্ছাকরেই বাদ: এর collectstatic Django 5.1+ এ ক্র্যাশ করে
    'rest_framework',
    'drf_spectacular',
    'rest_framework_simplejwt.token_blacklist',
    'phonenumber_field',
    'corsheaders',
    'users',
    'vendors',
    'products',
    'cart',
    'orders',
    'payments',
    'reviews',
    'wishlist',
    'auditlog',
    'delivery',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'Sleeknit.middleware.AdminAccessMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'Sleeknit.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'Sleeknit.wsgi.application'


# Database (decouple দিয়েই পড়া হচ্ছে, আলাদা dotenv লাগবে না)
def _database_url():
    """DATABASE_URL, না থাকলে Vercel-Supabase এর POSTGRES_URL"""
    url = config('DATABASE_URL', default='') or config('POSTGRES_URL', default='')
    if not url:
        raise RuntimeError('DATABASE_URL (or POSTGRES_URL) is not set')
    parts = urlsplit(url)
    # Supabase এর ?supa=... পরামিতি psycopg বোঝে না
    query = [(k, v) for k, v in parse_qsl(parts.query) if k != 'supa']
    return urlunsplit(parts._replace(query=urlencode(query))), parts.port


_db_url, _db_port = _database_url()
_pooled = _db_port == 6543  # Supabase transaction pooler

DATABASES = {
    'default': dj_database_url.parse(
        _db_url,
        conn_max_age=0 if _pooled else 600,
        ssl_require=not DEBUG,
    )
}

DATABASES['default']['CONN_HEALTH_CHECKS'] = True
DATABASES['default'].setdefault('OPTIONS', {}).update({
    'connect_timeout': 10,
    'keepalives': 1,
    'keepalives_idle': 30,
    'keepalives_interval': 10,
    'keepalives_count': 5,
})

if _pooled:
    DATABASES['default']['DISABLE_SERVER_SIDE_CURSORS'] = True
    DATABASES['default'].setdefault('OPTIONS', {})['prepare_threshold'] = None

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

# Static files
STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'

# NID এখানে থাকবে, কোনো public URL নেই
# (হোস্টিং-এ ডিস্ক মুছে যেতে পারে, তাই প্রোডাকশনে Cloudinary 'authenticated' টাইপ ভাবুন)
PRIVATE_MEDIA_ROOT = BASE_DIR / 'private'

# Media -> Cloudinary
MEDIA_URL = '/media/'

CLOUDINARY_STORAGE = {
    'CLOUD_NAME': config('CLOUDINARY_CLOUD_NAME'),
    'API_KEY': config('CLOUDINARY_API_KEY'),
    'API_SECRET': config('CLOUDINARY_API_SECRET'),
}

# Django 5.1+ এ DEFAULT_FILE_STORAGE / STATICFILES_STORAGE নেই, STORAGES ব্যবহার করতে হয়
STORAGES = {
    'default': {
        'BACKEND': 'cloudinary_storage.storage.MediaCloudinaryStorage',
    },
    'staticfiles': {
        'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage',
    },
}

# শুধু পুরনো প্যাকেজ কোডের জন্য শিম (STORAGES এর নিচেই থাকতে হবে)
STATICFILES_STORAGE = STORAGES['staticfiles']['BACKEND']

# Email
EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
EMAIL_HOST = config('EMAIL_HOST', default='smtp.gmail.com')
EMAIL_PORT = config('EMAIL_PORT', default=587, cast=int)
EMAIL_USE_TLS = config('EMAIL_USE_TLS', default=True, cast=bool)
EMAIL_USE_SSL = False
EMAIL_HOST_USER = config('EMAIL_HOST_USER')
EMAIL_HOST_PASSWORD = config('EMAIL_HOST_PASSWORD')
DEFAULT_FROM_EMAIL = config('EMAIL_HOST_USER')
# SMTP সাড়া না দিলে request যেন ঝুলে না থাকে
EMAIL_TIMEOUT = config('EMAIL_TIMEOUT', default=10, cast=int)

REST_FRAMEWORK = {
    'EXCEPTION_HANDLER': 'Sleeknit.exceptions.handler',
    'NUM_PROXIES': config('NUM_PROXIES', default=None, cast=lambda v: int(v) if v else None),
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'users.authentication.CookieJWTAuthentication',
    ],
    'DEFAULT_THROTTLE_CLASSES': [
        'Sleeknit.throttling.AnonThrottle',
        'Sleeknit.throttling.UserThrottle',
    ],
    'DEFAULT_THROTTLE_RATES': {
        'anon': config('THROTTLE_ANON', default='20/minute'),
        'user': config('THROTTLE_USER', default='60/minute'),
        'catalog_anon': config('THROTTLE_CATALOG_ANON', default='120/minute'),
        'login': '5/minute',
        'register': '5/minute',
        'otp': '5/minute',
        'refresh': '10/minute',
        'password': '5/minute',
        'coupon': '20/minute',
        'track': '10/minute',
    },
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
}

# Backend ডক ও Django admin: প্রোডাকশনে সার্ভার লেভেলেই সীমিত (Next.js proxy এর ওপর নির্ভর না করে)
API_DOCS_ENABLED = DEBUG or config('API_DOCS_ENABLED', default=False, cast=bool)
DJANGO_ADMIN_PATH = config('DJANGO_ADMIN_PATH', default='admin/')
ADMIN_ALLOWED_IPS = config('ADMIN_ALLOWED_IPS', default='', cast=Csv())
# ভেন্ডরের নতুন পণ্য admin approve না করা পর্যন্ত লাইভ হবে না
PRODUCT_APPROVAL_REQUIRED = config('PRODUCT_APPROVAL_REQUIRED', default=True, cast=bool)
# Next.js server থেকে আসা বিশ্বাসযোগ্য request এর শেয়ার্ড secret (খালি = বন্ধ)
SSR_API_KEY = config('SSR_API_KEY', default='')

SPECTACULAR_SETTINGS = {
    'TITLE': 'Sleeknit E-commerce',
    'DESCRIPTION': 'Bdcalling academy project',
    'VERSION': '1.0.0',
    # সব environment-এ শুধু staff (Django admin session অথবা লগইন কুকি/Bearer)
    'SERVE_PERMISSIONS': ['rest_framework.permissions.IsAdminUser'],
    'SERVE_AUTHENTICATION': [
        'rest_framework.authentication.SessionAuthentication',
        'users.authentication.CookieJWTAuthentication',
    ],
}

SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=15),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=7),
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': True,
    'UPDATE_LAST_LOGIN': True,
    'AUTH_HEADER_TYPES': ('Bearer', 'JWT'),
    # পাসওয়ার্ড বদলালে আগের access/refresh টোকেন সাথে সাথে বাতিল
    'CHECK_REVOKE_TOKEN': True,
}

# পাসওয়ার্ড রিসেট লিংক ১ ঘণ্টা বৈধ
PASSWORD_RESET_TIMEOUT = 3600

# কুকি সেশন
AUTH_COOKIE_ACCESS = 'sk_access'
AUTH_COOKIE_REFRESH = 'sk_refresh'
# সব কুকি Secure; শুধু local HTTP dev-এ (DEBUG=True) COOKIE_SECURE=False দেওয়া যায়
COOKIE_SECURE = config('COOKIE_SECURE', default=True, cast=bool) if DEBUG else True
AUTH_COOKIE_SECURE = COOKIE_SECURE
CSRF_COOKIE_SECURE = COOKIE_SECURE
SESSION_COOKIE_SECURE = COOKIE_SECURE
AUTH_COOKIE_SAMESITE = config('AUTH_COOKIE_SAMESITE', default='Lax')
AUTH_COOKIE_DOMAIN = config('AUTH_COOKIE_DOMAIN', default='')
# পুরনো ফ্রন্টএন্ড মাইগ্রেশনের সময়ই শুধু True; শেষে False (টোকেন JS-এ যাবে না)
AUTH_RETURN_TOKENS_IN_BODY = config('AUTH_RETURN_TOKENS_IN_BODY', default=False, cast=bool)
CSRF_COOKIE_SAMESITE = AUTH_COOKIE_SAMESITE
CSRF_COOKIE_HTTPONLY = False  # double-submit এ JS/BFF কে পড়তে হয়
CORS_ALLOW_CREDENTIALS = config('CORS_ALLOW_CREDENTIALS', default=True, cast=bool)

CORS_ALLOWED_ORIGINS = config('CORS_ALLOWED_ORIGINS', default='', cast=Csv())
CSRF_TRUSTED_ORIGINS = config('CSRF_TRUSTED_ORIGINS', default='', cast=Csv())

# একাধিক worker হলে rate limit ঠিক রাখতে Redis লাগবে
REDIS_URL = config('REDIS_URL', default='')
if REDIS_URL:
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.redis.RedisCache',
            'LOCATION': REDIS_URL,
        }
    }

# HTTPS
if not DEBUG:
    SECURE_SSL_REDIRECT = config('SECURE_SSL_REDIRECT', default=True, cast=bool)
    SECURE_HSTS_SECONDS = config('SECURE_HSTS_SECONDS', default=3600, cast=int)
    if config('BEHIND_PROXY', default=False, cast=bool):
        SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# SSLCommerz
SSLCOMMERZ_STORE_ID = config('SSLCOMMERZ_STORE_ID', default='')
SSLCOMMERZ_STORE_PASSWORD = config('SSLCOMMERZ_STORE_PASSWORD', default='')
SSLCOMMERZ_SANDBOX = config('SSLCOMMERZ_SANDBOX', default=True, cast=bool)
BACKEND_URL = config('BACKEND_URL', default='http://127.0.0.1:8000')
FRONTEND_URL = config('FRONTEND_URL', default='')