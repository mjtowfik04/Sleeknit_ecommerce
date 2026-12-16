from django.urls import path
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
)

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

]