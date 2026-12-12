from rest_framework import generics, permissions, status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.exceptions import TokenError
from .models import User,EmailOTP
from django.utils import timezone
from django.contrib.auth.hashers import check_password

from .serializer import VerifyOTPSerializer
from .utils import generate_and_send_otp
from .models import User
from .serializer import (
    UserRegistrationSerializer,
    UserSerializer,
    LoginSerializer,
)




class UserRegistrationView(generics.CreateAPIView):

    queryset = User.objects.all()

    serializer_class = UserRegistrationSerializer

    permission_classes = [permissions.AllowAny]

    def perform_create(self, serializer):

        user = serializer.save()

        generate_and_send_otp(user)

    def create(self, request, *args, **kwargs):

        response = super().create(request, *args, **kwargs)

        return Response({
            "message": "Registration successful. OTP sent to your email.",
            "email": response.data["email"]
        }, status=status.HTTP_201_CREATED)



# Login
class LoginView(APIView):

    permission_classes = [permissions.AllowAny]

    def post(self, request):

        serializer = LoginSerializer(
            data=request.data,
            context={"request": request}
        )

        serializer.is_valid(raise_exception=True)

        user = serializer.validated_data["user"]

        refresh = RefreshToken.for_user(user)

        return Response({
            "message": "Login successful",

            "user": {
                "id": user.id,
                "name": user.name,
                "email": user.email,
                "role": user.role,
            },

            "refresh": str(refresh),

            "access": str(refresh.access_token),

        }, status=status.HTTP_200_OK)


# User List
class UserListView(generics.ListAPIView):

    queryset = User.objects.all()

    serializer_class = UserSerializer

    permission_classes = [permissions.IsAdminUser]


# My Profile
class MyProfileView(generics.RetrieveUpdateAPIView):

    serializer_class = UserSerializer

    permission_classes = [permissions.IsAuthenticated]

    def get_object(self):
        return self.request.user


# Refresh Token
class RefreshTokenView(APIView):

    permission_classes = [permissions.AllowAny]

    def post(self, request):

        refresh_token = request.data.get("refresh")

        if not refresh_token:
            return Response(
                {"error": "Refresh token is required"},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            refresh = RefreshToken(refresh_token)

            return Response({
                "access": str(refresh.access_token)
            })

        except TokenError:
            return Response(
                {"error": "Invalid or expired refresh token"},
                status=status.HTTP_401_UNAUTHORIZED
            )


# Logout
class LogoutView(APIView):

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):

        refresh_token = request.data.get("refresh")

        if not refresh_token:
            return Response(
                {"error": "Refresh token is required"},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            token = RefreshToken(refresh_token)
            token.blacklist()

            return Response(
                {"message": "Logout successful"},
                status=status.HTTP_200_OK
            )

        except TokenError:
            return Response(
                {"error": "Invalid refresh token"},
                status=status.HTTP_400_BAD_REQUEST
            )




class VerifyOTPView(APIView):

    permission_classes = [permissions.AllowAny]

    def post(self, request):

        serializer = VerifyOTPSerializer(data=request.data)

        serializer.is_valid(raise_exception=True)

        email = serializer.validated_data["email"]
        otp = serializer.validated_data["otp"]

        try:
            user = User.objects.get(email__iexact=email)
            otp_obj = EmailOTP.objects.get(user=user)

        except (User.DoesNotExist, EmailOTP.DoesNotExist):

            return Response({
                "error": "Invalid email or OTP"
            }, status=status.HTTP_400_BAD_REQUEST)

        if user.is_active:
            return Response({
                "message": "Account already verified"
            })

        if otp_obj.attempts >= 5:
            return Response({
                "error": "Too many attempts. Request a new OTP."
            }, status=status.HTTP_429_TOO_MANY_REQUESTS)

        if timezone.now() > otp_obj.expires_at:

            otp_obj.delete()

            return Response({
                "error": "OTP expired. Request a new OTP."
            }, status=status.HTTP_400_BAD_REQUEST)

        if not check_password(otp, otp_obj.otp):

            otp_obj.attempts += 1
            otp_obj.save(update_fields=["attempts"])

            return Response({
                "error": "Invalid OTP"
            }, status=status.HTTP_400_BAD_REQUEST)

        user.is_active = True
        user.save(update_fields=["is_active"])

        otp_obj.delete()

        return Response({
            "message": "Email verified successfully. You can login now."
        }, status=status.HTTP_200_OK)
