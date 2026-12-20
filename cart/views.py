from django.db.models import Prefetch
from rest_framework.generics import RetrieveAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.viewsets import ModelViewSet

from products.paginations import DefaultPagination
from .models import Cart, CartItem
from .serializer import CartItemSerializer, CartSerializer


def items_queryset():
    return CartItem.objects.select_related(
        "product", "product__store", "size", "variant"
    ).prefetch_related("product__sizes", "product__variants")


class CartView(RetrieveAPIView):
    serializer_class = CartSerializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        cart, _ = Cart.objects.get_or_create(user=self.request.user)
        return Cart.objects.prefetch_related(
            Prefetch("items", queryset=items_queryset().order_by("id"))
        ).get(pk=cart.pk)


class CartItemViewSet(ModelViewSet):
    serializer_class = CartItemSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = DefaultPagination

    def get_queryset(self):
        return items_queryset().filter(cart__user=self.request.user).order_by("id")