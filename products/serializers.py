from django.db import transaction
from rest_framework import serializers

from .models import Category, Product, ProductImage, ProductSize


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ["id", "name", "slug", "parent", "image", "is_active"]
        read_only_fields = ["id", "slug"]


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


class ProductSizeSerializer(serializers.ModelSerializer):
    size_display = serializers.CharField(source="get_size_display", read_only=True)

    class Meta:
        model = ProductSize
        fields = ["id", "product", "size", "size_display", "value"]
        read_only_fields = ["id"]


class ProductSerializer(serializers.ModelSerializer):
    category = CategorySerializer(read_only=True)
    category_id = serializers.PrimaryKeyRelatedField(
        source="category",
        queryset=Category.objects.filter(is_active=True),
        write_only=True,
    )
    images = ProductImageSerializer(many=True, read_only=True)
    sizes = ProductSizeSerializer(many=True, read_only=True)
    final_price = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True
    )
    weight_label = serializers.CharField(read_only=True)
    status_display = serializers.CharField(
        source="get_status_display", read_only=True
    )

    class Meta:
        model = Product
        fields = [
            "id", "store", "category", "category_id", "name", "slug",
            "description", "price", "final_price", "has_discount",
            "discount_percentage", "discount_expired_at", "stock", "weight", "weight_unit", "weight_label",
            "mix_design_available", "custom_design_available", "status",
            "status_display", "is_active", "images", "sizes",
            "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "store", "slug", "status", "created_at", "updated_at",
        ]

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