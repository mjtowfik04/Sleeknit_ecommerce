from django.db.models import Q
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import (
    SAFE_METHODS, AllowAny, BasePermission,
    IsAdminUser, IsAuthenticatedOrReadOnly,
)
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework.viewsets import ModelViewSet
from rest_framework.filters import SearchFilter, OrderingFilter
from .paginations import DefaultPagination
from vendors.models import Store
from .models import Category, Product, ProductImage, ProductSize
from .serializers import (
    CategorySerializer, ProductImageSerializer,
    ProductSerializer, ProductSizeSerializer,
)

def owns(user, store):
    return getattr(store, OWNER) == user


def visible(user, prefix=""):
    """কে কোন প্রোডাক্ট দেখতে পাবে"""
    q = Q(**{f"{prefix}status": "approved", f"{prefix}is_active": True})
    if user.is_authenticated:
        q |= Q(**{f"{prefix}store__{OWNER}": user})
    return q

OWNER = "user"

class IsStoreOwnerOrReadOnly(BasePermission):
    # "শুধু vendor এই কাজ করতে পারবে।"

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        return request.user.is_authenticated and Store.objects.filter(
            user=request.user, is_active=True
        ).exists()

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        product = obj if isinstance(obj, Product) else obj.product
        return owns(request.user, product.store)


class CategoryViewSet(ModelViewSet):
    queryset = Category.objects.all()
    serializer_class = CategorySerializer

    def get_permissions(self):
        if self.action in ["list", "retrieve"]:
            return [AllowAny()]
        return [IsAdminUser()]


class ProductViewSet(ModelViewSet):
    serializer_class = ProductSerializer
    permission_classes = [IsStoreOwnerOrReadOnly]
    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    pagination_class = DefaultPagination
    search_fields = ['name']
    ordering_fields = ['price', 'updated_at']

    def get_queryset(self):
        return (
            Product.objects.filter(visible(self.request.user))
            .select_related("store", "category")
            .prefetch_related("images", "sizes")
            .order_by("-created_at")
        )

    def perform_create(self, serializer):
        store = Store.objects.filter(**{OWNER: self.request.user}).first()
        if not store:
            raise PermissionDenied("আপনার কোনো দোকান নেই।")
        serializer.save(store=store)


class ProductChildViewSet(ModelViewSet):
    permission_classes = [ IsStoreOwnerOrReadOnly]
    pagination_class = DefaultPagination

    def get_queryset(self):
        return (
            self.model.objects.filter(visible(self.request.user, "product__"))
            .select_related("product__store")
            .order_by("id")
        )

    def perform_create(self, serializer):
        product = serializer.validated_data.get("product")
        if product and not owns(self.request.user, product.store):
            raise PermissionDenied("এটা আপনার প্রোডাক্ট না।")
        serializer.save()

    perform_update = perform_create


class ProductImageViewSet(ProductChildViewSet):
    model = ProductImage
    serializer_class = ProductImageSerializer
    pagination_class = DefaultPagination

class ProductSizeViewSet(ProductChildViewSet):
    model = ProductSize
    serializer_class = ProductSizeSerializer
    pagination_class = DefaultPagination