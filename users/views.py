from django.contrib.auth.hashers import check_password
from django.contrib.auth.models import update_last_login
from django.db import transaction
from django.db.models import ProtectedError
from django.utils import timezone
from django.conf import settings
from django.db.models import Q
from django.middleware.csrf import get_token
from rest_framework import generics, permissions, serializers, status
from rest_framework.response import Response
from rest_framework.viewsets import ModelViewSet
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenRefreshView

from products.paginations import DefaultPagination
from .authentication import clear_auth_cookies, enforce_csrf, set_auth_cookies
from .models import Address, EmailOTP, User
from .serializer import (
    UserRegistrationSerializer,
    UserSerializer,
    LoginSerializer,
    VerifyOTPSerializer,
    AddressSerializer,
    ForgotPasswordSerializer,
    PasswordChangeSerializer,
    ResetPasswordSerializer,
    RefreshSerializer,
)
from .utils import generate_and_send_otp, revoke_all_sessions, send_password_reset_email


# Registration
class UserRegistrationView(generics.CreateAPIView):
    queryset = User.objects.all()
    serializer_class = UserRegistrationSerializer
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "register"

    # email পাঠাতে ব্যর্থ হলে user তৈরিও বাতিল হবে
    @transaction.atomic
    def perform_create(self, serializer):
        user = serializer.save()
        generate_and_send_otp(user)

    def create(self, request, *args, **kwargs):
        response = super().create(request, *args, **kwargs)

        return Response(
            {
                "message": "Registration successful. OTP sent to your email.",
                "email": response.data["email"],
            },
            status=status.HTTP_201_CREATED,
        )


# Login
class LoginView(APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = []  # পুরনো/মেয়াদোত্তীর্ণ কুকি লগইন আটকাবে না
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        serializer = LoginSerializer(
            data=request.data,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)

        user = serializer.validated_data["user"]
        refresh = RefreshToken.for_user(user)
        update_last_login(None, user)

        body = {
            "message": "Login successful",
            "user": {
                "id": user.id,
                "name": user.name,
                "email": user.email,
                "role": user.api_role,
                "is_staff": user.is_staff,
                "is_superuser": user.is_superuser,
            },
        }
        if settings.AUTH_RETURN_TOKENS_IN_BODY:
            body.update(refresh=str(refresh), access=str(refresh.access_token))
        response = Response(body, status=status.HTTP_200_OK)
        set_auth_cookies(response, str(refresh.access_token), str(refresh))
        get_token(request)  # csrftoken কুকি সেট হবে
        return response


class CSRFTokenView(APIView):
    """ফ্রন্টএন্ড/BFF লগইনের আগে csrftoken কুকি পাওয়ার জন্য"""
    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def get(self, request):
        get_token(request)
        return Response({"message": "CSRF cookie set"})


# User List (শুধু admin)
class UserListView(generics.ListAPIView):
    """?search= (name/email/user_name/phone), ?role=, ?is_active=, ?is_staff=, ?ordering="""
    serializer_class = UserSerializer
    permission_classes = [permissions.IsAdminUser]
    pagination_class = DefaultPagination
    ORDERING = {"id", "name", "email", "last_login"}

    def get_queryset(self):
        queryset = User.objects.all()
        params = self.request.query_params
        # response-এর role-এর সাথে মিল রেখে: admin = staff, বাকিরা non-staff
        if params.get("role") == "admin":
            queryset = queryset.filter(is_staff=True)
        elif params.get("role") in {r for r, _ in User.ROLE_CHOICES}:
            queryset = queryset.filter(role=params["role"], is_staff=False)
        for flag in ("is_active", "is_staff"):
            value = params.get(flag, "").lower()
            if value in ("true", "1", "false", "0"):
                queryset = queryset.filter(**{flag: value in ("true", "1")})
        search = (params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(
                Q(name__icontains=search) | Q(email__icontains=search)
                | Q(user_name__icontains=search) | Q(phone__icontains=search)
            )
        ordering = params.get("ordering", "id")
        if ordering.lstrip("-") not in self.ORDERING:
            ordering = "id"
        return queryset.order_by(ordering, "id")


# একজন user দেখা, update, delete (শুধু admin)
class UserDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = User.objects.all()
    serializer_class = UserSerializer
    permission_classes = [permissions.IsAdminUser]

    def perform_destroy(self, instance):
        if instance == self.request.user:
            raise serializers.ValidationError("নিজেকে delete করা যাবে না।")
        try:
            instance.delete()
        except ProtectedError:
            raise serializers.ValidationError(
                "এই user এর order আছে, তাই delete করা যাবে না।"
            )


# My Profile
class MyProfileView(generics.RetrieveUpdateAPIView):
    serializer_class = UserSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_object(self):
        return self.request.user


# Refresh Token (simplejwt এর নিজের view, rotation ও blacklist সামলায়)
class RefreshTokenView(TokenRefreshView):
    serializer_class = RefreshSerializer
    permission_classes = [permissions.AllowAny]
    authentication_classes = []  # access কুকি মেয়াদোত্তীর্ণ হলেও refresh চলবে
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "refresh"

    def post(self, request, *args, **kwargs):
        body_token = request.data.get("refresh")
        cookie_token = request.COOKIES.get(settings.AUTH_COOKIE_REFRESH)
        use_cookie = not body_token and bool(cookie_token)
        if use_cookie:
            enforce_csrf(request)  # কুকি দিয়ে হলে CSRF বাধ্যতামূলক
        serializer = self.get_serializer(
            data={"refresh": body_token or cookie_token or ""}
        )
        try:
            serializer.is_valid(raise_exception=True)
        except TokenError as error:
            raise InvalidToken(error.args[0])
        data = serializer.validated_data
        if not use_cookie:  # পুরনো (body) ক্লায়েন্ট
            return Response(data, status=status.HTTP_200_OK)

        body = {"message": "Token refreshed"}
        if settings.AUTH_RETURN_TOKENS_IN_BODY:
            body.update(data)
        response = Response(body, status=status.HTTP_200_OK)
        set_auth_cookies(response, data.get("access"), data.get("refresh"))
        return response


# Logout
class LogoutView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        refresh_token = (
            request.data.get("refresh")
            or request.COOKIES.get(settings.AUTH_COOKIE_REFRESH)
        )

        if not refresh_token:
            return Response(
                {"error": "Refresh token is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            token = RefreshToken(refresh_token)
            # অন্য user এর token দিয়ে logout করানো যাবে না
            if str(token.get("user_id")) != str(request.user.id):
                raise TokenError("Token does not belong to this user")
            token.blacklist()
        except TokenError:
            return Response(
                {"error": "Invalid refresh token"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        response = Response(
            {"message": "Logout successful"},
            status=status.HTTP_200_OK,
        )
        clear_auth_cookies(response)
        return response


# Verify OTP
class VerifyOTPView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "otp"

    # lock থাকায় একসাথে অনেক request দিয়ে attempt limit এড়ানো যাবে না
    @transaction.atomic
    def post(self, request):
        serializer = VerifyOTPSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        email = serializer.validated_data["email"]
        otp = serializer.validated_data["otp"]

        otp_obj = (
            EmailOTP.objects.select_for_update()
            .select_related("user")
            .filter(user__email__iexact=email)
            .first()
        )

        if not otp_obj:
            return Response(
                {"error": "Invalid email or OTP"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if otp_obj.attempts >= 5:
            return Response(
                {"error": "Too many attempts. Request a new OTP."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        # record মুছছি না, resend এর জন্য লাগবে
        if timezone.now() > otp_obj.expires_at:
            return Response(
                {"error": "OTP expired. Request a new OTP."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not check_password(otp, otp_obj.otp):
            otp_obj.attempts += 1
            otp_obj.save(update_fields=["attempts"])
            return Response(
                {"error": "Invalid OTP"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user = otp_obj.user
        user.is_active = True
        user.save(update_fields=["is_active"])
        otp_obj.delete()

        return Response(
            {"message": "Email verified successfully. You can login now."},
            status=status.HTTP_200_OK,
        )


# Resend OTP
class ResendOTPView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "otp"

    @transaction.atomic
    def post(self, request):
        email = serializers.EmailField().run_validation(
            request.data.get("email", "")
        )

        # শুধু যারা এখনও verify করেনি
        user = User.objects.filter(
            email__iexact=email,
            is_active=False,
            email_otp__isnull=False,
        ).first()

        if user:
            generate_and_send_otp(user)

        return Response(
            {"message": "If the account is unverified, a new OTP has been sent."},
            status=status.HTTP_200_OK,
        )


# Address CRUD (শুধু নিজের)
class AddressViewSet(ModelViewSet):
    serializer_class = AddressSerializer
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = None
    MAX_ADDRESSES = 10

    def get_queryset(self):
        return Address.objects.filter(user=self.request.user)

    @staticmethod
    def make_only_default(address):
        Address.objects.filter(user=address.user, is_default=True).exclude(
            pk=address.pk
        ).update(is_default=False)

    @transaction.atomic
    def perform_create(self, serializer):
        user = self.request.user
        User.objects.select_for_update().get(pk=user.pk)  # একসাথে অনেক request এ সীমা এড়ানো ঠেকায়
        existing = Address.objects.filter(user=user)
        if existing.count() >= self.MAX_ADDRESSES:
            raise serializers.ValidationError(
                f"সর্বোচ্চ {self.MAX_ADDRESSES}টি ঠিকানা রাখা যাবে।"
            )
        wants_default = serializer.validated_data.get("is_default", False)
        if wants_default:  # unique constraint এড়াতে আগে পুরনো default নামাই
            existing.filter(is_default=True).update(is_default=False)
        serializer.save(user=user, is_default=wants_default or not existing.exists())

    @transaction.atomic
    def perform_update(self, serializer):
        user = self.request.user
        if serializer.validated_data.get("is_default"):
            Address.objects.filter(user=user, is_default=True).exclude(
                pk=serializer.instance.pk
            ).update(is_default=False)
        address = serializer.save()
        if not Address.objects.filter(user=user, is_default=True).exists():
            address.is_default = True  # সবসময় একটা default থাকবে
            address.save(update_fields=["is_default"])

    @transaction.atomic
    def perform_destroy(self, instance):
        was_default = instance.is_default
        user = instance.user
        instance.delete()
        if was_default:
            nxt = Address.objects.filter(user=user).order_by("-created_at", "-id").first()
            if nxt:
                nxt.is_default = True
                nxt.save(update_fields=["is_default"])


# Password change (লগইন করা অবস্থায়)
class PasswordChangeView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password"

    @transaction.atomic
    def post(self, request):
        serializer = PasswordChangeSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        user = request.user
        user.set_password(serializer.validated_data["new_password"])
        user.save(update_fields=["password"])
        revoke_all_sessions(user)  # অন্য সব ডিভাইসের refresh token বাতিল

        # এই ডিভাইসের জন্য নতুন session
        refresh = RefreshToken.for_user(user)
        body = {"message": "Password changed"}
        if settings.AUTH_RETURN_TOKENS_IN_BODY:
            body.update(refresh=str(refresh), access=str(refresh.access_token))
        response = Response(body, status=status.HTTP_200_OK)
        set_auth_cookies(response, str(refresh.access_token), str(refresh))
        return response


# Forgot password (সবসময় একই উত্তর, account আছে কিনা বোঝা যাবে না)
class ForgotPasswordView(APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password"

    def post(self, request):
        serializer = ForgotPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = User.objects.filter(
            email__iexact=serializer.validated_data["email"], is_active=True
        ).first()
        if user:
            send_password_reset_email(user)
        return Response(
            {"message": "If an account exists, a reset link has been sent."},
            status=status.HTTP_200_OK,
        )


# Reset password (ইমেইলের uid + token দিয়ে, একবারই চলে)
class ResetPasswordView(APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password"

    @transaction.atomic
    def post(self, request):
        serializer = ResetPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        user.set_password(serializer.validated_data["new_password"])
        user.save(update_fields=["password"])
        revoke_all_sessions(user)
        return Response(
            {"message": "Password reset successful. You can login now."},
            status=status.HTTP_200_OK,
        )

