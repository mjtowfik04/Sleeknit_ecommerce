from django.db.models import ProtectedError
from django.http import FileResponse, Http404
from rest_framework import mixins, serializers
from rest_framework.decorators import action
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet
from django.db.models import Q
from rest_framework.permissions import (
    SAFE_METHODS, BasePermission, IsAuthenticatedOrReadOnly,
)
from rest_framework.viewsets import ModelViewSet

from .models import Store
from .serializers import AdminStoreSerializer, StoreSerializer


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


# শুধু admin (is_staff) এর জন্য
class AdminStoreViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin,
                        mixins.DestroyModelMixin, GenericViewSet):
    serializer_class = AdminStoreSerializer
    permission_classes = [IsAdminUser]

    def get_queryset(self):
        queryset = Store.objects.select_related("user").order_by("-created_at")
        status = self.request.query_params.get("status")
        if status:
            queryset = queryset.filter(status=status)
        return queryset

    def set_status(self, new_status):
        store = self.get_object()
        store.status = new_status
        store.save(update_fields=["status"])
        return Response(self.get_serializer(store).data)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        return self.set_status(Store.Status.APPROVED)

    @action(detail=True, methods=["post"])
    def suspend(self, request, pk=None):
        return self.set_status(Store.Status.SUSPENDED)

    @action(detail=True, methods=["get"])
    def nid(self, request, pk=None):
        """শুধু admin NID দেখতে পারবে"""
        store = self.get_object()
        if not store.nid or not store.nid.storage.exists(store.nid.name):
            raise Http404
        return FileResponse(store.nid.open("rb"))

    def perform_destroy(self, instance):
        try:
            instance.delete()
        except ProtectedError:
            raise serializers.ValidationError(
                "এই দোকানের order আছে, তাই delete করা যাবে না। suspend করুন।"
            )