from rest_framework import serializers

from products.models import Product, ProductSize, ProductVariant
from .models import Cart, CartItem


class ProductSizeSerializer(serializers.ModelSerializer):
    label = serializers.SerializerMethodField()

    class Meta:
        model = ProductSize
        fields = ["id", "label"]

    def get_label(self, obj):
        return obj.get_size_display()


class CartVariantSerializer(serializers.ModelSerializer):
    label = serializers.CharField(read_only=True)
    final_price = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True
    )
    in_stock = serializers.SerializerMethodField()

    class Meta:
        model = ProductVariant
        fields = ["id", "sku", "options", "label", "final_price", "stock", "in_stock"]

    def get_in_stock(self, obj) -> bool:
        return obj.stock > 0


class CartItemSerializer(serializers.ModelSerializer):
    product = serializers.PrimaryKeyRelatedField(
        queryset=Product.objects.filter(
            status="approved", is_active=True, store__is_active=True
        )
    )
    product_name = serializers.CharField(source="product.name", read_only=True)
    quantity = serializers.IntegerField(min_value=1, default=1)
    subtotal = serializers.DecimalField(
        max_digits=12, decimal_places=2, read_only=True
    )
    size_label = serializers.SerializerMethodField()
    has_sizes = serializers.SerializerMethodField()
    available_sizes = serializers.SerializerMethodField()
    variant_label = serializers.SerializerMethodField()
    variant_options = serializers.SerializerMethodField()
    sku = serializers.SerializerMethodField()
    has_variants = serializers.SerializerMethodField()
    available_variants = serializers.SerializerMethodField()
    unit_price = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True
    )

    class Meta:
        model = CartItem
        fields = [
            "id", "product", "product_name",
            "size", "size_label",
            "has_sizes", "available_sizes",
            "variant", "variant_label", "variant_options", "sku",
            "has_variants", "available_variants",
            "quantity", "unit_price", "subtotal",
        ]
        extra_kwargs = {
            "size": {"required": False, "allow_null": True},
            "variant": {"required": False, "allow_null": True},
        }

    # ---------- output ----------
    def get_size_label(self, obj):
        return obj.size.get_size_display() if obj.size else None

    def get_has_sizes(self, obj):
        # prefetch করা থাকলে .all() extra query করে না
        return len(obj.product.sizes.all()) > 0

    def get_available_sizes(self, obj):
        return ProductSizeSerializer(obj.product.sizes.all(), many=True).data

    def get_variant_label(self, obj):
        return obj.variant.label if obj.variant else None

    def get_variant_options(self, obj):
        return obj.variant.options if obj.variant else None

    def get_sku(self, obj):
        return obj.variant.sku if obj.variant else obj.product.sku

    def get_has_variants(self, obj) -> bool:
        return obj.product.has_variants

    def get_available_variants(self, obj):
        active = [v for v in obj.product.variants.all() if v.is_active]
        return CartVariantSerializer(active, many=True).data

    # ---------- validation ----------
    def validate(self, attrs):
        item = self.instance
        product = attrs.get("product", getattr(item, "product", None))
        size = attrs["size"] if "size" in attrs else getattr(item, "size", None)

        # update-এ শুধু quantity বদলানো যাবে
        variant_now = attrs["variant"] if "variant" in attrs else getattr(item, "variant", None)
        if item and (
            product != item.product or size != item.size or variant_now != item.variant
        ):
            raise serializers.ValidationError("আপডেটে শুধু quantity বদলানো যাবে।")

        # product ও দোকান সক্রিয় কি না
        if not (
            product.status == "approved"
            and product.is_active
            and product.store.is_active
        ):
            raise serializers.ValidationError(
                {"product": "এই প্রোডাক্ট এখন পাওয়া যাচ্ছে না।"}
            )

        variant = attrs["variant"] if "variant" in attrs else getattr(item, "variant", None)

        # ---- variant / size logic ----
        if product.variants.exists():
            # variant-ওয়ালা প্রোডাক্টে variant বাছাই বাধ্যতামূলক, legacy size চলবে না
            if variant is None:
                raise serializers.ValidationError(
                    {"variant": "এই প্রোডাক্টের জন্য অপশন (যেমন Color/Size) সিলেক্ট করতে হবে।"}
                )
            if variant.product_id != product.id:
                raise serializers.ValidationError(
                    {"variant": "এই অপশন এই প্রোডাক্টের না।"}
                )
            if not variant.is_active:
                raise serializers.ValidationError(
                    {"variant": "এই অপশনটি এখন পাওয়া যাচ্ছে না।"}
                )
            size = None
            attrs["size"] = None
            available = variant.stock
        elif product.sizes.exists():
            # legacy: product-এর size আছে -> size দিতেই হবে
            if size is None:
                raise serializers.ValidationError(
                    {"size": "এই প্রোডাক্টের জন্য সাইজ সিলেক্ট করতে হবে।"}
                )
            if size.product_id != product.id:
                raise serializers.ValidationError(
                    {"size": "এই সাইজ এই প্রোডাক্টের না।"}
                )
            variant = None
            attrs["variant"] = None
            available = product.stock
        else:
            # কিছুই নেই -> সবসময় null
            size = None
            variant = None
            attrs["size"] = None
            attrs["variant"] = None
            available = product.stock

        # ---- stock logic ----
        quantity = attrs.get("quantity", getattr(item, "quantity", 1))
        if not item:
            old = CartItem.objects.filter(
                cart__user=self.context["request"].user,
                product=product,
                size=size,  # None হলে Django নিজেই IS NULL দিয়ে খোঁজে
                variant=variant,
            ).first()
            quantity += old.quantity if old else 0
        if quantity > available:
            raise serializers.ValidationError({"quantity": "এত stock নেই।"})
        return attrs

    def create(self, validated_data):
        quantity = validated_data.pop("quantity", 1)
        cart, _ = Cart.objects.get_or_create(user=self.context["request"].user)
        item, created = CartItem.objects.get_or_create(
            cart=cart, **validated_data, defaults={"quantity": quantity}
        )
        if not created:
            item.quantity += quantity
            item.save(update_fields=["quantity"])
        return item


class CartSerializer(serializers.ModelSerializer):
    items = CartItemSerializer(many=True, read_only=True)
    total = serializers.SerializerMethodField()

    class Meta:
        model = Cart
        fields = ["id", "items", "total", "updated_at"]

    def get_total(self, cart):
        return str(sum(item.subtotal for item in cart.items.all()))