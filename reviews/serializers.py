from rest_framework import serializers
from .models import Review


class ReviewSerializer(serializers.ModelSerializer):

    user_name = serializers.CharField(
        source="user.name",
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

    def validate(self, attrs):
        user = self.context["request"].user
        product = attrs.get("product")

        if self.instance:
            if product and product != self.instance.product:
                raise serializers.ValidationError("পণ্য বদলানো যাবে না।")
        elif Review.objects.filter(user=user, product=product).exists():
            raise serializers.ValidationError("আপনি আগেই review দিয়েছেন।")
        elif product.store.user == user:
            raise serializers.ValidationError("নিজের পণ্যে review দেওয়া যাবে না।")

        return attrs