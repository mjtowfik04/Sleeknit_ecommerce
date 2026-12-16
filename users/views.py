from django.contrib.auth.hashers import check_password
from django.contrib.auth.models import update_last_login
from django.db import transaction
from django.db.models import ProtectedError
from django.utils import timezone
from rest_framework import generics, permissions, serializers, status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenRefreshView

from products.paginations import DefaultPagination
from .models import User, EmailOTP
from .serializer import (
    UserRegistrationSerializer,
    UserSerializer,
    LoginSerializer,
    VerifyOTPSerializer,
)
from .utils import generate_and_send_otp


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

        return Response(
            {
                "message": "Login successful",
                "user": {
                    "id": user.id,
                    "name": user.name,
                    "email": user.email,
                    "role": user.role,
                },
                "refresh": str(refresh),
                "access": str(refresh.access_token),
            },
            status=status.HTTP_200_OK,
        )


# User List (শুধু admin)
class UserListView(generics.ListAPIView):
    queryset = User.objects.all().order_by("id")
    serializer_class = UserSerializer
    permission_classes = [permissions.IsAdminUser]
    pagination_class = DefaultPagination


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
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "refresh"


# Logout
class LogoutView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        refresh_token = request.data.get("refresh")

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

        return Response(
            {"message": "Logout successful"},
            status=status.HTTP_200_OK,
        )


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