from decimal import Decimal

from django.db import transaction
from django.db.models import Avg, Count, Q, Sum
from rest_framework import serializers

from .models import (
    Category, Product, ProductAttribute, ProductImage,
    ProductSize, ProductVariant, make_options_key,
)

MAX_OPTIONS_PER_VARIANT = 5
MAX_VARIANTS_PER_PRODUCT = 100


def visible_products_q(prefix=""):
    return Q(**{
        f"{prefix}status": "approved",
        f"{prefix}is_active": True,
        f"{prefix}store__is_active": True,
    })


# --------------------------------------------------------------------------
# Category
# --------------------------------------------------------------------------
class CategorySerializer(serializers.ModelSerializer):
    product_count = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = ["id", "name", "slug", "parent", "image", "is_active", "product_count"]
        read_only_fields = ["id", "slug", "product_count"]

    def get_product_count(self, obj) -> int:
        # view-তে annotate করা থাকলে সেটাই, নইলে নিজে গুনে নেয়
        direct = getattr(obj, "annotated_direct_count", None)
        children = getattr(obj, "annotated_child_count", None)
        if direct is None:
            direct = Product.objects.filter(visible_products_q(), category=obj).count()
        if children is None:
            children = Product.objects.filter(
                visible_products_q(), category__parent=obj
            ).count()
        return direct + children


class ProductImageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductImage
        fields = ["id", "product", "image", "is_primary", "created_at"]
        read_only_fields = ["id", "created_at"]

    def save(self, **kwargs):
        with transaction.atomic():
            image = super().save(**kwargs)
            if image.is_primary:
                ProductImage.objects.filter(product=image.product).exclude(
                    pk=image.pk
                ).update(is_primary=False)
        return image


# --------------------------------------------------------------------------
# Legacy size (আগের cart/order এর জন্য আগের মতোই চলবে)
# --------------------------------------------------------------------------
class ProductSizeSerializer(serializers.ModelSerializer):
    size_display = serializers.CharField(source="get_size_display", read_only=True)

    class Meta:
        model = ProductSize
        fields = ["id", "product", "size", "size_display", "value"]
        read_only_fields = ["id"]

    def to_internal_value(self, data):
        # পুরনো ক্লায়েন্টের "NULL" / null কে "সাইজ নেই" ধরি
        if hasattr(data, "get") and data.get("size") in (None, "NULL"):
            data = data.copy()
            data["size"] = ""
        return super().to_internal_value(data)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not instance.size:  # "NULL" লেখা নয়, সত্যিকারের null
            data["size"] = None
            data["size_display"] = None
        return data


# --------------------------------------------------------------------------
# Attribute (শুধু তথ্য: Material, Brand, Warranty ...)
# --------------------------------------------------------------------------
class ProductAttributeSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductAttribute
        fields = ["id", "product", "name", "value"]
        read_only_fields = ["id"]

    def validate_name(self, value):
        value = " ".join(value.split())
        if not value:
            raise serializers.ValidationError("Attribute নাম খালি রাখা যাবে না।")
        return value

    def validate_value(self, value):
        value = " ".join(value.split())
        if not value:
            raise serializers.ValidationError("Attribute value খালি রাখা যাবে না।")
        return value

    def validate(self, attrs):
        product = attrs.get("product", getattr(self.instance, "product", None))
        name = attrs.get("name", getattr(self.instance, "name", ""))
        value = attrs.get("value", getattr(self.instance, "value", ""))
        duplicates = ProductAttribute.objects.filter(
            product=product, name__iexact=name, value__iexact=value
        )
        if self.instance:
            duplicates = duplicates.exclude(pk=self.instance.pk)
        if duplicates.exists():
            raise serializers.ValidationError(
                f"এই প্রোডাক্টে '{name}: {value}' আগেই যোগ করা আছে।"
            )
        return attrs


class NestedAttributeSerializer(serializers.Serializer):
    """প্রোডাক্ট তৈরি/এডিটের সময় attribute-এর তালিকা পাঠানোর জন্য"""
    name = serializers.CharField(max_length=50)
    value = serializers.CharField(max_length=100)

    def validate(self, attrs):
        attrs["name"] = " ".join(attrs["name"].split())
        attrs["value"] = " ".join(attrs["value"].split())
        if not attrs["name"] or not attrs["value"]:
            raise serializers.ValidationError("name ও value দুটোই দিতে হবে।")
        return attrs


# --------------------------------------------------------------------------
# Variant
# --------------------------------------------------------------------------
def clean_options(raw):
    """{"Color": " Black ", "Storage": "128GB"} যাচাই করে পরিষ্কার dict ফেরত দেয়"""
    if not isinstance(raw, dict) or not raw:
        raise serializers.ValidationError(
            'options দিতে হবে, যেমন {"Color": "Black", "Storage": "128GB"}'
        )
    if len(raw) > MAX_OPTIONS_PER_VARIANT:
        raise serializers.ValidationError(
            f"একটা variant-এ সর্বোচ্চ {MAX_OPTIONS_PER_VARIANT}টা option দেওয়া যায়।"
        )
    cleaned, seen = {}, set()
    for name, value in raw.items():
        if isinstance(value, (dict, list)) or value is None:
            raise serializers.ValidationError(f"'{name}'-এর value সাধারণ টেক্সট/সংখ্যা হতে হবে।")
        name = " ".join(str(name).split())
        value = " ".join(str(value).split())
        if not name or not value:
            raise serializers.ValidationError("option-এর নাম ও value খালি রাখা যাবে না।")
        if len(name) > 50 or len(value) > 100:
            raise serializers.ValidationError("option-এর নাম সর্বোচ্চ ৫০ ও value সর্বোচ্চ ১০০ অক্ষর।")
        if "|" in name or "|" in value or "=" in name:
            raise serializers.ValidationError("option-এ '|' বা নামে '=' ব্যবহার করা যাবে না।")
        if name.lower() in seen:
            raise serializers.ValidationError(f"'{name}' দুইবার দেওয়া হয়েছে।")
        seen.add(name.lower())
        cleaned[name] = value
    return cleaned


def option_names(options):
    return {n.lower() for n in options}


class ProductVariantSerializer(serializers.ModelSerializer):
    options = serializers.JSONField()
    label = serializers.CharField(read_only=True)
    final_price = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True
    )
    in_stock = serializers.SerializerMethodField()

    class Meta:
        model = ProductVariant
        fields = [
            "id", "product", "sku", "options", "label", "price",
            "final_price", "stock", "in_stock", "image", "is_active",
        ]
        read_only_fields = ["id"]
        extra_kwargs = {"sku": {"required": False}}

    def get_in_stock(self, obj) -> bool:
        return obj.is_active and obj.stock > 0

    def validate_options(self, value):
        return clean_options(value)

    def validate(self, attrs):
        product = attrs.get("product", getattr(self.instance, "product", None))
        if self.instance and product != self.instance.product:
            raise serializers.ValidationError({"product": "প্রোডাক্ট বদলানো যাবে না।"})

        options = attrs.get("options", getattr(self.instance, "options", None))
        key = make_options_key(options)
        siblings = ProductVariant.objects.filter(product=product)
        if self.instance:
            siblings = siblings.exclude(pk=self.instance.pk)

        if siblings.filter(options_key=key).exists():
            raise serializers.ValidationError(
                {"options": "এই সংমিশ্রণের variant আগেই আছে।"}
            )
        other = siblings.first()
        if other and option_names(other.options) != option_names(options):
            raise serializers.ValidationError({
                "options": "এই প্রোডাক্টের সব variant-এ একই option নাম থাকতে হবে "
                           f"({', '.join(other.options)})।"
            })
        if siblings.count() + (0 if self.instance else 1) > MAX_VARIANTS_PER_PRODUCT:
            raise serializers.ValidationError(
                f"একটা প্রোডাক্টে সর্বোচ্চ {MAX_VARIANTS_PER_PRODUCT}টা variant হতে পারে।"
            )
        image = attrs.get("image")
        if image and image.product_id != product.id:
            raise serializers.ValidationError({"image": "এই ছবি এই প্রোডাক্টের না।"})
        return attrs


class VariantInputSerializer(serializers.Serializer):
    """প্রোডাক্ট তৈরি/এডিটের সময় variant-এর তালিকা পাঠানোর জন্য"""
    sku = serializers.CharField(max_length=80, required=False, allow_blank=True)
    options = serializers.JSONField()
    price = serializers.DecimalField(
        max_digits=10, decimal_places=2, min_value=Decimal("0"),
        required=False, allow_null=True,
    )
    stock = serializers.IntegerField(min_value=0, default=0)
    image = serializers.PrimaryKeyRelatedField(
        queryset=ProductImage.objects.all(), required=False, allow_null=True
    )
    is_active = serializers.BooleanField(default=True)

    def validate_options(self, value):
        return clean_options(value)


def sync_variants(product, items):
    """
    পাঠানো তালিকার সাথে প্রোডাক্টের variant মিলিয়ে দেয় (options দিয়ে চিনে):
    আছে -> আপডেট, নেই -> তৈরি, তালিকায় নেই -> অর্ডার থাকলে নিষ্ক্রিয়, না থাকলে মুছে ফেলে।
    """
    existing = {v.options_key: v for v in product.variants.all()}
    seen = set()
    for item in items:
        key = make_options_key(item["options"])
        seen.add(key)
        image = item.get("image")
        if image and image.product_id != product.id:
            raise serializers.ValidationError(
                {"variants_input": "ছবি এই প্রোডাক্টের হতে হবে।"}
            )
        data = {
            "options": item["options"],
            "price": item.get("price"),
            "stock": item.get("stock", 0),
            "image": image,
            "is_active": item.get("is_active", True),
        }
        if item.get("sku"):
            data["sku"] = item["sku"]
        variant = existing.get(key)
        if variant:
            for field, value in data.items():
                setattr(variant, field, value)
            variant.save()
        else:
            ProductVariant.objects.create(product=product, **data)

    for key, variant in existing.items():
        if key in seen:
            continue
        if variant.order_items.exists():  # অর্ডারের ইতিহাস আছে, তাই মোছা যাবে না
            variant.is_active = False
            variant.save()
        else:
            variant.delete()


class RejectionSerializer(serializers.Serializer):
    """admin কেন reject করছে তা বাধ্যতামূলক, যাতে ভেন্ডর জানে কী ঠিক করতে হবে"""
    reason = serializers.CharField(max_length=1000)


# --------------------------------------------------------------------------
# Product
# --------------------------------------------------------------------------
class ProductSerializer(serializers.ModelSerializer):
    category = CategorySerializer(read_only=True)
    category_id = serializers.PrimaryKeyRelatedField(
        source="category",
        queryset=Category.objects.filter(is_active=True),
        write_only=True,
    )
    images = ProductImageSerializer(many=True, read_only=True)
    sizes = ProductSizeSerializer(many=True, read_only=True)
    attributes = ProductAttributeSerializer(many=True, read_only=True)
    attributes_input = NestedAttributeSerializer(
        many=True, write_only=True, required=False
    )
    variants = serializers.SerializerMethodField()
    variants_input = VariantInputSerializer(
        many=True, write_only=True, required=False
    )
    option_groups = serializers.SerializerMethodField()
    has_variants = serializers.SerializerMethodField()
    final_price = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True
    )
    min_final_price = serializers.SerializerMethodField()
    max_final_price = serializers.SerializerMethodField()
    available_stock = serializers.SerializerMethodField()
    in_stock = serializers.SerializerMethodField()
    rating_average = serializers.SerializerMethodField()
    rating_count = serializers.SerializerMethodField()
    sold_count = serializers.SerializerMethodField()
    store_name = serializers.CharField(source="store.business_name", read_only=True)
    weight_label = serializers.CharField(read_only=True)
    status_display = serializers.CharField(
        source="get_status_display", read_only=True
    )

    class Meta:
        model = Product
        fields = [
            "id", "store", "store_name", "category", "category_id", "name",
            "slug", "brand", "sku", "description", "price", "final_price",
            "min_final_price", "max_final_price", "has_discount",
            "discount_percentage", "discount_expired_at", "stock",
            "available_stock", "in_stock", "weight", "weight_unit",
            "weight_label", "mix_design_available", "custom_design_available",
            "status", "status_display", "rejection_reason", "is_active",
            "images", "sizes",
            "attributes", "attributes_input", "has_variants", "option_groups",
            "variants", "variants_input", "rating_average", "rating_count",
            "sold_count", "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "store", "slug", "status", "rejection_reason",
            "created_at", "updated_at",
        ]

    # ---------- helpers ----------
    def _is_owner(self, obj):
        request = self.context.get("request")
        user = getattr(request, "user", None)
        return bool(user and user.is_authenticated and obj.store.user_id == user.id)

    def _visible_variants(self, obj):
        variants = list(obj.variants.all())
        if self._is_owner(obj):
            return variants
        return [v for v in variants if v.is_active]

    # ---------- output ----------
    def get_variants(self, obj):
        return ProductVariantSerializer(
            self._visible_variants(obj), many=True, context=self.context
        ).data

    def get_has_variants(self, obj) -> bool:
        return obj.has_variants

    def get_option_groups(self, obj):
        """প্রোডাক্ট পেজে বাছাইয়ের জন্য: [{"name": "Color", "values": [...]}, ...]"""
        groups = {}
        for variant in obj.variants.all():
            if not variant.is_active:
                continue
            for name, value in variant.options.items():
                values = groups.setdefault(name, [])
                if value not in values:
                    values.append(value)
        return [{"name": n, "values": v} for n, v in groups.items()]

    def _prices(self, obj):
        active = [v for v in obj.variants.all() if v.is_active]
        if active:
            return [v.final_price for v in active]
        return [obj.final_price]

    def get_min_final_price(self, obj):
        return str(min(self._prices(obj)))

    def get_max_final_price(self, obj):
        return str(max(self._prices(obj)))

    def get_available_stock(self, obj) -> int:
        annotated = getattr(obj, "annotated_stock", None)
        return obj.get_available_stock() if annotated is None else annotated

    def get_in_stock(self, obj) -> bool:
        return self.get_available_stock(obj) > 0

    def _rating(self, obj):
        average = getattr(obj, "annotated_rating_avg", "missing")
        count = getattr(obj, "annotated_rating_count", None)
        if count is None:
            agg = obj.reviews.filter(status="approved").aggregate(
                a=Avg("rating"), c=Count("id")
            )
            average, count = agg["a"], agg["c"]
        return average, count

    def get_rating_average(self, obj):
        average, _ = self._rating(obj)
        return round(float(average), 1) if average is not None else None

    def get_rating_count(self, obj) -> int:
        return self._rating(obj)[1]

    def get_sold_count(self, obj) -> int:
        sold = getattr(obj, "annotated_sold", None)
        if sold is None:
            sold = (
                obj.order_items.exclude(vendor_order__status="cancelled")
                .aggregate(t=Sum("quantity"))["t"]
            ) or 0
        return sold

    # ---------- input ----------
    def validate_attributes_input(self, items):
        seen = set()
        for item in items:
            key = (item["name"].lower(), item["value"].lower())
            if key in seen:
                raise serializers.ValidationError(
                    f"'{item['name']}: {item['value']}' দুইবার দেওয়া হয়েছে।"
                )
            seen.add(key)
        return items

    def validate_variants_input(self, items):
        if len(items) > MAX_VARIANTS_PER_PRODUCT:
            raise serializers.ValidationError(
                f"একটা প্রোডাক্টে সর্বোচ্চ {MAX_VARIANTS_PER_PRODUCT}টা variant হতে পারে।"
            )
        keys, skus, names = set(), set(), None
        for item in items:
            key = make_options_key(item["options"])
            if key in keys:
                raise serializers.ValidationError(
                    f"একই সংমিশ্রণ দুইবার দেওয়া হয়েছে: {item['options']}"
                )
            keys.add(key)

            current = option_names(item["options"])
            if names is None:
                names = current
            elif current != names:
                raise serializers.ValidationError(
                    "সব variant-এ একই option নাম থাকতে হবে।"
                )

            sku = item.get("sku")
            if sku:
                if sku.lower() in skus:
                    raise serializers.ValidationError(f"SKU '{sku}' দুইবার দেওয়া হয়েছে।")
                skus.add(sku.lower())
                clash = ProductVariant.objects.filter(sku__iexact=sku)
                if self.instance:
                    clash = clash.exclude(product=self.instance, options_key=key)
                if clash.exists():
                    raise serializers.ValidationError(f"SKU '{sku}' আগেই ব্যবহার হয়েছে।")
        return items

    def validate_sku(self, value):
        value = value.strip()
        if value:
            clash = Product.objects.filter(sku__iexact=value)
            if self.instance:
                clash = clash.exclude(pk=self.instance.pk)
            if clash.exists():
                raise serializers.ValidationError("এই SKU আগেই ব্যবহার হয়েছে।")
        return value

    @staticmethod
    def _replace_attributes(product, items):
        product.attributes.all().delete()
        ProductAttribute.objects.bulk_create(
            [ProductAttribute(product=product, **item) for item in items]
        )

    @transaction.atomic
    def create(self, validated_data):
        attributes = validated_data.pop("attributes_input", [])
        variants = validated_data.pop("variants_input", [])
        product = super().create(validated_data)
        self._replace_attributes(product, attributes)
        sync_variants(product, variants)
        return product

    @transaction.atomic
    def update(self, instance, validated_data):
        # তালিকা পাঠালে সেটাই চূড়ান্ত হয়; না পাঠালে আগেরগুলো যেমন ছিল তেমনই থাকে
        attributes = validated_data.pop("attributes_input", None)
        variants = validated_data.pop("variants_input", None)
        product = super().update(instance, validated_data)
        if attributes is not None:
            self._replace_attributes(product, attributes)
        if variants is not None:
            sync_variants(product, variants)
        # view-এর annotate করা সংখ্যাগুলো এখন পুরনো, মুছে দিলে নতুন করে হিসাব হবে
        for stale in ("annotated_stock", "annotated_sold", "annotated_rating_avg",
                      "annotated_rating_count", "_variant_total", "_variant_stock"):
            product.__dict__.pop(stale, None)
        return product

    def validate(self, attrs):
        has_discount = attrs.get(
            "has_discount", getattr(self.instance, "has_discount", False)
        )
        percentage = attrs.get(
            "discount_percentage",
            getattr(self.instance, "discount_percentage", None),
        )
        if has_discount and not (percentage and percentage > 0):
            raise serializers.ValidationError(
                {"discount_percentage": "Discount থাকলে percentage দিতে হবে।"}
            )
        return attrs
