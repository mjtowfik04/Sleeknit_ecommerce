from django.urls import path
from rest_framework.routers import DefaultRouter
from .views import (
    UserRegistrationView,
    LoginView,
    VerifyOTPView,
    ResendOTPView,
    UserListView,
    UserDetailView,
    MyProfileView,
    RefreshTokenView,
    LogoutView,
    CSRFTokenView,
    AddressViewSet,
    PasswordChangeView,
    ForgotPasswordView,
    ResetPasswordView,
)

router = DefaultRouter()
router.register("addresses", AddressViewSet, basename="address")

urlpatterns = [

    path("register/", UserRegistrationView.as_view()),
    path("verify-otp/", VerifyOTPView.as_view()),
    path("resend-otp/", ResendOTPView.as_view()),
    path("login/", LoginView.as_view()),
    path("users/", UserListView.as_view()),
    path("users/<int:pk>/", UserDetailView.as_view()),
    path("profile/", MyProfileView.as_view()),
    path("token/refresh/", RefreshTokenView.as_view()),
    path("logout/", LogoutView.as_view()),
    path("csrf/", CSRFTokenView.as_view()),
    path("password/change/", PasswordChangeView.as_view()),
    path("password/forgot/", ForgotPasswordView.as_view()),
    path("password/reset/", ResetPasswordView.as_view()),

] + router.urls
