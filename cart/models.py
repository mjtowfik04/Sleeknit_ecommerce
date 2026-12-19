from django.conf import settings
from django.db import models
from django.db.models import Q

from products.models import Product, ProductSize


class Cart(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="cart"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user.email}'s Cart"


class CartItem(models.Model):
    cart = models.ForeignKey(Cart, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="cart_items"
    )
    size = models.ForeignKey(
        ProductSize, on_delete=models.CASCADE, null=False, blank=False
    )
    quantity = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["cart", "product", "size"],
                condition=Q(size__isnull=False),
                name="unique_product_size_per_cart",
            ),
            models.UniqueConstraint(
                fields=["cart", "product"],
                condition=Q(size__isnull=True),
                name="unique_product_without_size_per_cart",
            ),
        ]

    def __str__(self):
        return self.product.name

    @property
    def subtotal(self):
        return self.product.final_price * self.quantity