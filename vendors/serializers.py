from rest_framework import serializers

from .models import Store


class StoreSerializer(serializers.ModelSerializer):
    class Meta:
        model = Store
        fields = [
            "id", "business_name", "address",
            "logo", "nid", "status", "is_active", "created_at",
        ]
        # মালিকের user id পাবলিক response-এ নেই (admin serializer-এ আছে)
        read_only_fields = ["id", "status", "is_active", "created_at"]
        # NID জমা দেওয়া যাবে, কিন্তু response এ দেখাবে না
        extra_kwargs = {"nid": {"write_only": True}}

    def validate(self, attrs):
        # একজন user এর একটাই দোকান
        user = self.context["request"].user
        if not self.instance and Store.objects.filter(user=user).exists():
            raise serializers.ValidationError("আপনার আগে থেকেই একটা দোকান আছে।")
        store = self.instance
        if store and store.status == Store.Status.APPROVED:
            name = attrs.get("business_name", store.business_name)
            if name != store.business_name or "nid" in attrs:
                raise serializers.ValidationError(
                    "অনুমোদিত দোকানের নাম বা NID বদলাতে admin এর সাথে যোগাযোগ করুন।"
                )
        return attrs


class AdminStoreSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source="user.email", read_only=True)

    class Meta:
        model = Store
        fields = [
            "id", "user", "email", "business_name", "address",
            "logo", "nid", "status", "created_at",
        ]
        extra_kwargs = {"nid": {"write_only": True}}