from django.db.models import ProtectedError
from django.http import FileResponse, Http404
from rest_framework import mixins, serializers
from rest_framework.decorators import action
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet
from django.db.models import Q
from rest_framework.exceptions import NotFound
from rest_framework.permissions import (
    SAFE_METHODS, BasePermission, IsAuthenticated, IsAuthenticatedOrReadOnly,
)
from rest_framework.viewsets import ModelViewSet

from .models import Store
from .serializers import AdminStoreSerializer, StoreSerializer


class IsVendor(BasePermission):
    """দোকান খোলার যোগ্যতা: শুধু vendor role (customer/admin না)"""
    message = "এটা শুধু vendor অ্যাকাউন্টের জন্য।"

    def has_permission(self, request, view):
        return request.user.is_authenticated and request.user.role == "vendor"


class IsOwnerOrReadOnly(BasePermission):
    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        if obj.user != request.user:
            raise NotFound()  # queryset আগেই আটকায়; এটা দ্বিতীয় প্রতিরক্ষা (নীতি: products/views.py owner_scope)
        return True


class StoreViewSet(ModelViewSet):
    serializer_class = StoreSerializer
    permission_classes = [IsAuthenticatedOrReadOnly, IsOwnerOrReadOnly]

    def get_permissions(self):
        if self.action == "create":
            return [IsAuthenticated(), IsVendor()]
        if self.action == "me":
            return [IsAuthenticated(), IsVendor()]
        return super().get_permissions()

    def get_queryset(self):
        if self.request.method not in SAFE_METHODS:
            # লেখার request-এ শুধু নিজের দোকান; অন্যেরটা (প্রকাশিত হলেও) 404
            return Store.objects.filter(user=self.request.user)
        # সবাই active দোকান দেখবে, মালিক নিজেরটা সবসময় দেখবে
        q = Q(is_active=True)
        if self.request.user.is_authenticated:
            q |= Q(user=self.request.user)
        return Store.objects.filter(q).order_by("-created_at")

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

    @action(detail=False, methods=["get", "put", "patch"])
    def me(self, request):
        """GET/PUT/PATCH /stores/me/ — vendor শুধু নিজের দোকান দেখবে ও বদলাবে"""
        store = Store.objects.filter(user=request.user).first()
        if not store:
            raise NotFound("আপনার এখনো কোনো দোকান নেই।")

        if request.method == "GET":
            return Response(self.get_serializer(store).data)

        serializer = self.get_serializer(
            store, data=request.data, partial=request.method == "PATCH"
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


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