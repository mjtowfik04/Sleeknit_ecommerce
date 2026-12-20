from rest_framework import serializers

from products.models import Product
from .models import WishlistItem


class WishlistItemSerializer(serializers.ModelSerializer):
    product = serializers.PrimaryKeyRelatedField(
        queryset=Product.objects.filter(
            status="approved", is_active=True, store__is_active=True
        )
    )
    product_name = serializers.CharField(source="product.name", read_only=True)
    price = serializers.DecimalField(
        source="product.price", max_digits=10, decimal_places=2, read_only=True
    )
    final_price = serializers.DecimalField(
        source="product.final_price", max_digits=10, decimal_places=2,
        read_only=True,
    )
    in_stock = serializers.SerializerMethodField()

    class Meta:
        model = WishlistItem
        fields = [
            "id", "product", "product_name", "price",
            "final_price", "in_stock", "created_at",
        ]

    def get_in_stock(self, obj) -> bool:
        return obj.product.get_available_stock() > 0

    def validate_product(self, product):
        user = self.context["request"].user
        if WishlistItem.objects.filter(user=user, product=product).exists():
            raise serializers.ValidationError("এটা আগেই wishlist এ আছে।")
        return product