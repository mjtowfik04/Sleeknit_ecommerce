from rest_framework import viewsets
from rest_framework.permissions import IsAuthenticatedOrReadOnly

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