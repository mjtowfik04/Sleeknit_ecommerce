from rest_framework import serializers

from products.models import Product
from .models import Cart, CartItem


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

    def get_size_label(self, obj):
        return obj.size.get_size_display()

    class Meta:
        model = CartItem
        fields = ["id", "product", "product_name", "size", "size_label", "quantity", "subtotal"]

    def validate(self, attrs):
        item = self.instance
        product = attrs.get("product", getattr(item, "product", None))
        size = attrs.get("size", getattr(item, "size", None))

        if item and (product != item.product or size != item.size):
            raise serializers.ValidationError("আপডেটে শুধু quantity বদলানো যাবে।")
        # update এর সময়ও product ও দোকান সক্রিয় কি না দেখতে হবে
        if not (
            product.status == "approved"
            and product.is_active
            and product.store.is_active
        ):
            raise serializers.ValidationError({"product": "এই প্রোডাক্ট এখন পাওয়া যাচ্ছে না।"})
        if size.product_id != product.id:
            raise serializers.ValidationError({"size": "এই সাইজ এই প্রোডাক্টের না।"})

        quantity = attrs.get("quantity", getattr(item, "quantity", 1))
        if not item:
            old = CartItem.objects.filter(
                cart__user=self.context["request"].user,
                product=product, size=size,
            ).first()
            quantity += old.quantity if old else 0
        if quantity > product.stock:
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