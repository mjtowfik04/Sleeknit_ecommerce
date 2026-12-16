
from rest_framework import serializers
from .models import Review


class ReviewSerializer(serializers.ModelSerializer):

    user_name = serializers.CharField(
        source="user.first_name",
        read_only=True
    )

    class Meta:
        model = Review

        fields = [
            "id",
            "user",
            "user_name",
            "product",
            "rating",
            "comment",
            "status",
            "is_verified_purchase",
            "created_at",
            "updated_at",
        ]

        read_only_fields = [
            "id",
            "user",
            "user_name",
            "status",
            "is_verified_purchase",
            "created_at",
            "updated_at",
        ]
