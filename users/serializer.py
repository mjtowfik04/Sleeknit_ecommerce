
from rest_framework import serializers
from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from phonenumber_field.serializerfields import PhoneNumberField
from .models import User


# Registration Serializer
class UserRegistrationSerializer(serializers.ModelSerializer):
    phone = PhoneNumberField(region="BD")


    password = serializers.CharField(
        write_only=True,
        min_length=8
    )

    class Meta:
        model = User

        fields = [
            "id",
            "role",
            "name",
            "email",
            "user_name",
            "phone",
            "password",
        ]

        read_only_fields = ["id"]

    def validate_email(self, value):
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError(
                "Email already exists"
            )
        return value

    def validate_user_name(self, value):
        if User.objects.filter(user_name__iexact=value).exists():
            raise serializers.ValidationError(
                "Username already exists"
            )
        return value

    def validate(self, attrs):
        data = {k: v for k, v in attrs.items() if k != "password"}
        try:
            validate_password(attrs["password"], User(**data))
        except DjangoValidationError as error:
            raise serializers.ValidationError({"password": error.messages})
        return attrs

    def create(self, validated_data):

        password = validated_data.pop("password")

        user = User.objects.create_user(
        password=password,
        is_active=False,
        **validated_data
    )

        return user


# User Profile Serializer
class UserSerializer(serializers.ModelSerializer):

    class Meta:
        model = User

        fields = [
            "id",
            "role",
            "name",
            "email",
            "user_name",
            "phone",
        ]

        read_only_fields = [
            "id",
            "role",
            "email",
        ]

    def validate_user_name(self, value):
        others = User.objects.exclude(pk=self.instance.pk)
        if others.filter(user_name__iexact=value).exists():
            raise serializers.ValidationError("Username already exists")
        return value


# Login Serializer
class LoginSerializer(serializers.Serializer):

    email = serializers.EmailField()

    password = serializers.CharField(
        write_only=True
    )

    def validate(self, attrs):

        email = attrs.get("email")
        password = attrs.get("password")

        if not User.objects.filter(email=email).exists():
            match = User.objects.filter(email__iexact=email).first()
            email = match.email if match else email

        user = authenticate(
            request=self.context.get("request"),
            email=email,
            password=password
        )

        if not user:
            raise serializers.ValidationError(
                "Invalid email or password"
            )

        if not user.is_active:
            raise serializers.ValidationError(
                "Account is inactive"
            )

        attrs["user"] = user

        return attrs



class VerifyOTPSerializer(serializers.Serializer):

    email = serializers.EmailField()

    otp = serializers.CharField(
        min_length=6,
        max_length=6
    )
