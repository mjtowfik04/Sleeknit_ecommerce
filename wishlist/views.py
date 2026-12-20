from django.shortcuts import render

# Create your views here.
from rest_framework import mixins
from rest_framework.permissions import IsAuthenticated
from rest_framework.viewsets import GenericViewSet

from products.paginations import DefaultPagination
from .models import WishlistItem
from .serializers import WishlistItemSerializer


class WishlistViewSet(mixins.ListModelMixin, mixins.CreateModelMixin,
                      mixins.DestroyModelMixin, GenericViewSet):
    serializer_class = WishlistItemSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = DefaultPagination

    def get_queryset(self):
        # নিষ্ক্রিয় product বা দোকান list এ দেখাবে না
        queryset = WishlistItem.objects.filter(
            user=self.request.user
        ).select_related("product").prefetch_related("product__variants")
        if self.action == "list":
            queryset = queryset.filter(
                product__status="approved",
                product__is_active=True,
                product__store__is_active=True,
            )
        return queryset

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)