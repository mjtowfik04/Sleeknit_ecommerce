from rest_framework import serializers

from .models import Store


class StoreSerializer(serializers.ModelSerializer):
    class Meta:
        model = Store
        fields = [
            "id", "user", "business_name", "address",
            "logo", "nid", "is_active", "created_at",
        ]
        read_only_fields = ["id", "user", "is_active", "created_at"]
        # NID জমা দেওয়া যাবে, কিন্তু response এ দেখাবে না
        extra_kwargs = {"nid": {"write_only": True}}

    def validate(self, attrs):
        # একজন user এর একটাই দোকান
        user = self.context["request"].user
        if not self.instance and Store.objects.filter(user=user).exists():
            raise serializers.ValidationError("আপনার আগে থেকেই একটা দোকান আছে।")
        return attrs