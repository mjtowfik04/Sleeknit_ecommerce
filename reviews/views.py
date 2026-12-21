from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import (
    SAFE_METHODS, IsAdminUser, IsAuthenticatedOrReadOnly,
)
from rest_framework.response import Response

from products.paginations import DefaultPagination

from .models import Review
from .serializers import ReviewSerializer
from .permissions import IsReviewOwnerOrReadOnly


class ReviewViewSet(viewsets.ModelViewSet):

    serializer_class = ReviewSerializer

    permission_classes = [
        IsAuthenticatedOrReadOnly,
        IsReviewOwnerOrReadOnly,
    ]

    def get_queryset(self):

        if self.request.method not in SAFE_METHODS:
            # লেখার request-এ শুধু নিজের review; অন্যেরটা (প্রকাশিত হলেও) 404
            return Review.objects.filter(user=self.request.user)

        queryset = Review.objects.filter(
            status=Review.Status.APPROVED
        )

        if self.request.user.is_authenticated:

            if self.request.user.is_staff:
                return Review.objects.all()

            return Review.objects.filter(
                user=self.request.user
            ) | queryset

        return queryset

    def perform_create(self, serializer):

        serializer.save(
            user=self.request.user,
            is_verified_purchase=False
        )

    # বদলানো review আবার admin approval এর জন্য যাবে
    def perform_update(self, serializer):
        serializer.save(status=Review.Status.PENDING)


class AdminReviewViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin,
                         viewsets.GenericViewSet):
    """শুধু admin: review তালিকা (?status=pending) এবং approve / reject"""
    serializer_class = ReviewSerializer
    permission_classes = [IsAdminUser]
    pagination_class = DefaultPagination

    def get_queryset(self):
        queryset = Review.objects.select_related("user", "product").order_by("-created_at")
        status = self.request.query_params.get("status")
        if status in {s for s, _ in Review.Status.choices}:
            queryset = queryset.filter(status=status)
        return queryset

    def set_status(self, new_status):
        review = self.get_object()
        review.status = new_status
        review.save(update_fields=["status", "updated_at"])
        return Response(self.get_serializer(review).data)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        return self.set_status(Review.Status.APPROVED)

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        return self.set_status(Review.Status.REJECTED)
