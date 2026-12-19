from django.db import transaction
from django.db.models import F
from rest_framework import serializers
from phonenumber_field.serializerfields import PhoneNumberField
from cart.models import Cart
from products.models import Product
from .models import Order, OrderItem, VendorOrder


class OrderItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderItem
        fields = ["id", "product", "product_name", "size",
                  "price", "quantity", "subtotal"]


class VendorOrderSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    store_name = serializers.CharField(source="store.business_name", read_only=True)

    class Meta:
        model = VendorOrder
        fields = ["id", "store", "store_name", "status", "subtotal", "items"]


class OrderSerializer(serializers.ModelSerializer):
    vendor_orders = VendorOrderSerializer(many=True, read_only=True)
    phone = PhoneNumberField(region="BD")

    class Meta:
        model = Order
        fields = ["id", "order_number", "full_name", "phone", "address",
                  "total_amount", "status", "vendor_orders", "created_at"]
        read_only_fields = ["order_number", "total_amount", "status"]

    @transaction.atomic
    def create(self, validated_data):
        user = self.context["request"].user
        # একই cart থেকে দুইবার order আটকাতে lock
        cart = Cart.objects.select_for_update().filter(user=user).first()
        items = list(cart.items.select_related("product__store", "size")) if cart else []
        if not items:
            raise serializers.ValidationError("আপনার cart খালি।")

        order = Order.objects.create(customer=user, **validated_data)
        vendor_orders = {}

        for item in items:
            product = item.product
            updated = Product.objects.filter(
                pk=product.pk, status="approved", is_active=True,
                store__is_active=True,
                stock__gte=item.quantity,
            ).update(stock=F("stock") - item.quantity)
            if not updated:
                raise serializers.ValidationError(f"{product.name} এখন পাওয়া যাচ্ছে না।")

            # প্রতিটা দোকানের জন্য একটা VendorOrder
            vendor_order = vendor_orders.get(product.store_id)
            if not vendor_order:
                vendor_order = VendorOrder.objects.create(
                    order=order, store=product.store
                )
                vendor_orders[product.store_id] = vendor_order

            price = product.final_price
            subtotal = price * item.quantity
            # size থাকলে "size - value", না থাকলে খালি
            size_text = (
                f"{item.size.size} - {item.size.value}" if item.size else ""
            )
            OrderItem.objects.create(
                vendor_order=vendor_order, product=product,
                product_name=product.name,
                size=size_text,
                price=price, quantity=item.quantity, subtotal=subtotal,
            )
            vendor_order.subtotal += subtotal
            order.total_amount += subtotal

        for vendor_order in vendor_orders.values():
            vendor_order.save(update_fields=["subtotal"])
        order.save(update_fields=["total_amount"])
        cart.items.all().delete()
        return order