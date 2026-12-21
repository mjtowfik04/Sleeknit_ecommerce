from rest_framework.exceptions import NotFound
from rest_framework.permissions import BasePermission, SAFE_METHODS


class IsReviewOwnerOrReadOnly(BasePermission):

    def has_object_permission(self, request, view, obj):

        if request.method in SAFE_METHODS:
            return True

        if obj.user != request.user:
            raise NotFound()  # queryset আগেই আটকায়; এটা দ্বিতীয় প্রতিরক্ষা

        return True
