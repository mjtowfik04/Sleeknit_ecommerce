from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.db.models import (
    Avg, Case, Count, Exists, F, IntegerField, Max, Min, OuterRef, Q, Subquery,
    Sum, When,
)
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import (
    SAFE_METHODS, AllowAny, BasePermission, IsAdminUser,
)
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet

from vendors.models import Store
from .models import (
    Category, Product, ProductAttribute, ProductImage,
    ProductSize, ProductVariant,
)
from .paginations import OptionalPagination
from .serializers import (
    CategorySerializer, ProductAttributeSerializer, ProductImageSerializer,
    ProductSerializer, ProductSizeSerializer, ProductVariantSerializer,
    visible_products_q,
)

OWNER = "user"


def owns(user, store):
    return getattr(store, OWNER) == user


def visible(user, prefix=""):
    """কে কোন প্রোডাক্ট দেখতে পাবে"""
    q = Q(**{f"{prefix}status": "approved", f"{prefix}is_active": True,
           f"{prefix}store__is_active": True})
    if user.is_authenticated:
        q |= Q(**{f"{prefix}store__{OWNER}": user})
    return q


class IsStoreOwnerOrReadOnly(BasePermission):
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


# --------------------------------------------------------------------------
# Category
# --------------------------------------------------------------------------
class CategoryViewSet(ModelViewSet):
    serializer_class = CategorySerializer
    lookup_field = "slug"

    def get_queryset(self):
        live = visible_products_q("products__")
        child_live = visible_products_q("subcategories__products__")
        return Category.objects.annotate(
            annotated_direct_count=Count("products", filter=live, distinct=True),
            annotated_child_count=Count(
                "subcategories__products", filter=child_live, distinct=True
            ),
        ).order_by("name")

    def get_permissions(self):
        if self.action in ["list", "retrieve"]:
            return [AllowAny()]
        return [IsAdminUser()]


# --------------------------------------------------------------------------
# Product: annotate + filter + sort
# --------------------------------------------------------------------------
def annotate_products(queryset):
    """বিক্রি, রেটিং, স্টক — সব subquery দিয়ে, যাতে join-এ সংখ্যা দ্বিগুণ না হয়"""
    from orders.models import OrderItem
    from reviews.models import Review

    sold = (
        OrderItem.objects.filter(product=OuterRef("pk"))
        .exclude(vendor_order__status="cancelled")
        .order_by().values("product")
        .annotate(t=Sum("quantity")).values("t")
    )
    reviews = Review.objects.filter(product=OuterRef("pk"), status="approved").order_by()
    rating_avg = reviews.values("product").annotate(a=Avg("rating")).values("a")
    rating_count = reviews.values("product").annotate(c=Count("id")).values("c")
    variants = ProductVariant.objects.filter(product=OuterRef("pk")).order_by()
    variant_total = variants.values("product").annotate(c=Count("id")).values("c")
    variant_stock = (
        variants.filter(is_active=True).values("product")
        .annotate(s=Sum("stock")).values("s")
    )

    return queryset.annotate(
        annotated_sold=Coalesce(Subquery(sold, output_field=IntegerField()), 0),
        annotated_rating_avg=Subquery(rating_avg),
        annotated_rating_count=Coalesce(Subquery(rating_count, output_field=IntegerField()), 0),
        _variant_total=Coalesce(Subquery(variant_total, output_field=IntegerField()), 0),
        _variant_stock=Coalesce(Subquery(variant_stock, output_field=IntegerField()), 0),
    ).annotate(
        annotated_stock=Case(
            When(_variant_total__gt=0, then=F("_variant_stock")),
            default=F("stock"),
            output_field=IntegerField(),
        )
    )


def active_discount_q():
    now = timezone.now()
    return (
        Q(has_discount=True, discount_percentage__gt=0)
        & (Q(discount_expired_at__isnull=True) | Q(discount_expired_at__gt=now))
    )


def category_ids(slug):
    """একটা category ও তার সব সন্তান category-র id"""
    root = Category.objects.filter(slug=slug).values_list("pk", flat=True).first()
    if root is None:
        return []
    ids, frontier = {root}, [root]
    while frontier:
        children = list(
            Category.objects.filter(parent_id__in=frontier)
            .exclude(pk__in=ids).values_list("pk", flat=True)
        )
        ids.update(children)
        frontier = children
    return list(ids)


def to_decimal(value):
    try:
        return Decimal(value)
    except (InvalidOperation, TypeError):
        return None


SORTS = {
    "newest": ("-created_at",),
    "oldest": ("created_at",),
    "price-asc": ("price", "-created_at"),
    "price-desc": ("-price", "-created_at"),
    "best-selling": ("-annotated_sold", "-created_at"),
    "name": ("name",),
}


def filter_products(queryset, params):
    search = (params.get("search") or params.get("q") or "").strip()
    if search:
        variant_match = ProductVariant.objects.filter(
            product=OuterRef("pk"), sku__icontains=search
        )
        queryset = queryset.filter(
            Q(name__icontains=search) | Q(brand__icontains=search)
            | Q(sku__icontains=search) | Q(description__icontains=search)
            | Q(category__name__icontains=search)
            | Q(Exists(variant_match))
        )

    if params.get("category"):
        queryset = queryset.filter(category_id__in=category_ids(params["category"]))
    if params.get("brand"):
        brands = [b.strip() for b in params["brand"].split(",") if b.strip()]
        brand_q = Q()
        for brand in brands:
            brand_q |= Q(brand__iexact=brand)
        queryset = queryset.filter(brand_q)
    if params.get("store"):
        queryset = queryset.filter(store_id=params["store"]) if params["store"].isdigit() else queryset.none()

    low, high = to_decimal(params.get("min_price")), to_decimal(params.get("max_price"))
    if low is not None:
        queryset = queryset.filter(price__gte=low)
    if high is not None:
        queryset = queryset.filter(price__lte=high)

    if params.get("in_stock", "").lower() in ("1", "true", "yes"):
        queryset = queryset.filter(annotated_stock__gt=0)
    if params.get("discount", "").lower() in ("1", "true", "yes"):
        queryset = queryset.filter(active_discount_q())

    # ?option=Color:Black&option=Storage:128GB — সবগুলো একই variant-এ মিলতে হবে
    options = [o for o in params.getlist("option") if ":" in o]
    if options:
        match = ProductVariant.objects.filter(product=OuterRef("pk"), is_active=True)
        for option in options:
            name, value = option.split(":", 1)
            token = f"|{' '.join(name.split()).lower()}={' '.join(value.split()).lower()}|"
            match = match.filter(options_key__contains=token)
        queryset = queryset.filter(Exists(match))

    sort = (params.get("sort") or params.get("ordering") or "newest").replace("_", "-").lower()
    if sort == "rating":
        return queryset.order_by(F("annotated_rating_avg").desc(nulls_last=True), "-created_at")
    return queryset.order_by(*SORTS.get(sort, SORTS["newest"]))


class ProductViewSet(ModelViewSet):
    serializer_class = ProductSerializer
    lookup_field = "slug"
    permission_classes = [IsStoreOwnerOrReadOnly]
    pagination_class = OptionalPagination

    def base_queryset(self):
        return annotate_products(
            Product.objects.filter(visible(self.request.user))
            .select_related("store", "category")
            .prefetch_related("images", "sizes", "attributes", "variants")
        )

    def get_queryset(self):
        queryset = self.base_queryset()
        if self.action == "list":
            return filter_products(queryset, self.request.query_params)
        return queryset.order_by("-created_at")

    def perform_create(self, serializer):
        store = Store.objects.filter(**{OWNER: self.request.user}).first()
        if not store:
            raise PermissionDenied("আপনার কোনো দোকান নেই।")
        serializer.save(store=store)

    # ---------- সাইটের বিভিন্ন সেকশন ----------
    def _respond(self, queryset, default_limit=20):
        page = self.paginate_queryset(queryset)
        if page is not None:
            return self.get_paginated_response(self.get_serializer(page, many=True).data)
        limit = self.request.query_params.get("limit", "")
        limit = min(int(limit), 100) if limit.isdigit() and int(limit) > 0 else default_limit
        return Response(self.get_serializer(queryset[:limit], many=True).data)

    @action(detail=False, url_path="flash-sale")
    def flash_sale(self, request):
        """মেয়াদসহ চালু discount আছে, যেটা আগে শেষ হবে সেটা আগে"""
        now = timezone.now()
        queryset = filter_products(self.base_queryset(), request.query_params).filter(
            active_discount_q(), discount_expired_at__gt=now, annotated_stock__gt=0,
        ).order_by("discount_expired_at")
        return self._respond(queryset)

    @action(detail=False, url_path="new-arrivals")
    def new_arrivals(self, request):
        days = request.query_params.get("days", "")
        days = int(days) if days.isdigit() and int(days) > 0 else 30
        queryset = self.base_queryset().filter(
            created_at__gte=timezone.now() - timedelta(days=days)
        ).order_by("-created_at")
        return self._respond(queryset)

    @action(detail=False, url_path="best-sellers")
    def best_sellers(self, request):
        queryset = self.base_queryset().filter(annotated_sold__gt=0).order_by(
            "-annotated_sold", "-created_at"
        )
        return self._respond(queryset)

    @action(detail=False)
    def facets(self, request):
        """শপ পেজের সাইডবারের জন্য: ব্র্যান্ড, option-এর মান, দামের সীমা"""
        queryset = Product.objects.filter(visible(request.user))
        if request.query_params.get("category"):
            queryset = queryset.filter(category_id__in=category_ids(request.query_params["category"]))
        brands = sorted(
            {b for b in queryset.values_list("brand", flat=True) if b}, key=str.lower
        )
        groups = {}
        for options in ProductVariant.objects.filter(
            product__in=queryset, is_active=True
        ).values_list("options", flat=True):
            for name, value in options.items():
                values = groups.setdefault(name, [])
                if value not in values:
                    values.append(value)
        price = queryset.aggregate(min=Min("price"), max=Max("price"))
        return Response({
            "brands": brands,
            "options": [{"name": n, "values": v} for n, v in groups.items()],
            "price": {
                "min": f"{price['min']:.2f}" if price["min"] is not None else None,
                "max": f"{price['max']:.2f}" if price["max"] is not None else None,
            },
        })

    @action(detail=True, url_path="rating-summary")
    def rating_summary(self, request, slug=None):
        """গড় রেটিং, মোট review ও ৫ থেকে ১ স্টার পর্যন্ত আলাদা গণনা"""
        product = self.get_object()
        approved = product.reviews.filter(status="approved")
        stats = approved.aggregate(average=Avg("rating"), count=Count("id"))
        breakdown = {str(star): 0 for star in range(5, 0, -1)}
        for row in approved.values("rating").annotate(n=Count("id")):
            breakdown[str(row["rating"])] = row["n"]
        average = stats["average"]
        return Response({
            "average": round(float(average), 1) if average is not None else None,
            "count": stats["count"],
            "breakdown": breakdown,
        })


# --------------------------------------------------------------------------
# প্রোডাক্টের অধীনের জিনিস (ছবি, সাইজ, attribute, variant)
# --------------------------------------------------------------------------
class ProductChildViewSet(ModelViewSet):
    permission_classes = [IsStoreOwnerOrReadOnly]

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


class ProductSizeViewSet(ProductChildViewSet):
    model = ProductSize
    serializer_class = ProductSizeSerializer


class ProductAttributeViewSet(ProductChildViewSet):
    model = ProductAttribute
    serializer_class = ProductAttributeSerializer


class ProductVariantViewSet(ProductChildViewSet):
    model = ProductVariant
    serializer_class = ProductVariantSerializer

    def get_queryset(self):
        queryset = super().get_queryset()
        user = self.request.user
        live = Q(is_active=True)
        if user.is_authenticated:
            live |= Q(product__store__user=user)
        queryset = queryset.filter(live)
        product = self.request.query_params.get("product")
        if product and product.isdigit():
            queryset = queryset.filter(product_id=product)
        return queryset

    def perform_destroy(self, instance):
        # অর্ডারের ইতিহাস থাকলে মোছা হয় না, শুধু বন্ধ করা হয়
        if instance.order_items.exists():
            instance.is_active = False
            instance.save()
        else:
            instance.delete()


class AttributeSuggestionView(APIView):
    """ভেন্ডরের ড্রপডাউনের জন্য: ডিফল্ট নাম + আগে ব্যবহার হওয়া নাম (ফ্রি-টেক্সটও চলবে)"""
    permission_classes = [AllowAny]

    def get(self, request):
        names = {n.lower(): n for n in ProductAttribute.SUGGESTED_NAMES}
        used = ProductAttribute.objects.filter(
            visible(request.user, "product__")
        ).values_list("name", flat=True)
        for n in used:
            names.setdefault(n.lower(), n)
        for options in ProductVariant.objects.filter(
            visible(request.user, "product__"), is_active=True
        ).values_list("options", flat=True):
            for n in options:
                names.setdefault(n.lower(), n)
        return Response(sorted(names.values(), key=str.lower))
