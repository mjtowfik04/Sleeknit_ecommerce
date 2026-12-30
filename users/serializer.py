
from rest_framework import serializers
from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from phonenumber_field.serializerfields import PhoneNumberField
from rest_framework_simplejwt.exceptions import InvalidToken
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.utils import get_md5_hash_password
from .models import Address, User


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
            "is_staff",
            "is_superuser",
        ]

        read_only_fields = [
            "id",
            "role",
            "email",
            "is_staff",
            "is_superuser",
        ]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["role"] = instance.api_role
        return data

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


class AddressSerializer(serializers.ModelSerializer):
    phone = PhoneNumberField(region="BD")

    class Meta:
        model = Address
        fields = [
            "id", "label", "full_name", "phone", "address_line",
            "city", "district", "postal_code", "is_default", "created_at",
        ]
        read_only_fields = ["id", "created_at"]


def _check_new_password(value, user):
    try:
        validate_password(value, user)
    except DjangoValidationError as error:
        raise serializers.ValidationError(list(error.messages))
    return value


class PasswordChangeSerializer(serializers.Serializer):
    old_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True, min_length=8)

    def validate_old_password(self, value):
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError("Old password is incorrect")
        return value

    def validate(self, attrs):
        user = self.context["request"].user
        if attrs["old_password"] == attrs["new_password"]:
            raise serializers.ValidationError(
                {"new_password": "New password must be different"}
            )
        _check_new_password(attrs["new_password"], user)
        return attrs


class ForgotPasswordSerializer(serializers.Serializer):
    email = serializers.EmailField()


class ResetPasswordSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = serializers.CharField(write_only=True, min_length=8)

    def validate(self, attrs):
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.encoding import force_str
        from django.utils.http import urlsafe_base64_decode

        invalid = serializers.ValidationError("Invalid or expired reset link")
        try:
            user = User.objects.select_for_update().get(
                pk=force_str(urlsafe_base64_decode(attrs["uid"])))
        except (TypeError, ValueError, OverflowError, User.DoesNotExist):
            raise invalid
        if not user.is_active or not default_token_generator.check_token(user, attrs["token"]):
            raise invalid
        _check_new_password(attrs["new_password"], user)
        attrs["user"] = user
        return attrs


class RefreshSerializer(TokenRefreshSerializer):
    def validate(self, attrs):
        token = self.token_class(attrs["refresh"])
        user = User.objects.filter(pk=token.get(api_settings.USER_ID_CLAIM)).first()
        claim = token.get(api_settings.REVOKE_TOKEN_CLAIM)
        if not user or claim != get_md5_hash_password(user.password):
            raise InvalidToken("Session expired. Please log in again.")
        return super().validate(attrs)
