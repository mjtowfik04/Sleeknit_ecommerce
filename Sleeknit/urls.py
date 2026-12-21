from django.conf import settings
from django.contrib import admin
from django.urls import path,include
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularSwaggerView,
    SpectacularRedocView,
)

urlpatterns = [
    path(settings.DJANGO_ADMIN_PATH, admin.site.urls),
    path('', include('users.urls')),
    path('', include('products.urls')),
    path('', include('vendors.urls')),
    path('', include('cart.urls')),
    path('', include('orders.urls')),
    path('', include('reviews.urls')),
    path('', include('payments.urls')),
    path('', include('wishlist.urls')),
    path('', include('auditlog.urls')),
    path('', include('delivery.urls')),
]

if settings.API_DOCS_ENABLED:
    urlpatterns += [
        path('schema/', SpectacularAPIView.as_view(), name='schema'),
        path('swagger/', SpectacularSwaggerView.as_view(url_name='schema'), name='swagger-ui'),
        path('redoc/', SpectacularRedocView.as_view(url_name='schema'), name='redoc'),
    ]
