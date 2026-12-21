from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("products", views.ProductViewSet, basename="product")
router.register("categories", views.CategoryViewSet, basename="category")
router.register("admin-api/products", views.AdminProductViewSet, basename="admin-product")
router.register("product-images", views.ProductImageViewSet, basename="product-image")
router.register("product-sizes", views.ProductSizeViewSet, basename="product-size")

router.register("product-variants", views.ProductVariantViewSet, basename="product-variant")
router.register("product-attributes", views.ProductAttributeViewSet, basename="product-attribute")

urlpatterns = [
    path("attribute-suggestions/", views.AttributeSuggestionView.as_view(), name="attribute-suggestions"),
] + router.urls
