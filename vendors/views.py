from django.db.models import Q
from rest_framework.permissions import (
    SAFE_METHODS, BasePermission, IsAuthenticatedOrReadOnly,
)
from rest_framework.viewsets import ModelViewSet

from .models import Store
from .serializers import StoreSerializer


class IsOwnerOrReadOnly(BasePermission):
    def has_object_permission(self, request, view, obj):
        return request.method in SAFE_METHODS or obj.user == request.user


class StoreViewSet(ModelViewSet):
    serializer_class = StoreSerializer
    permission_classes = [IsAuthenticatedOrReadOnly, IsOwnerOrReadOnly]

    def get_queryset(self):
        # সবাই active দোকান দেখবে, মালিক নিজেরটা সবসময় দেখবে
        q = Q(is_active=True)
        if self.request.user.is_authenticated:
            q |= Q(user=self.request.user)
        return Store.objects.filter(q).order_by("-created_at")

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)