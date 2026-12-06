
from django.urls import path

from .views import (
    UserRegistrationView,
    LoginView,
    UserListView,
    MyProfileView,
    RefreshTokenView,
    LogoutView,
)

urlpatterns = [

    path("register/", UserRegistrationView.as_view()),

    path("login/", LoginView.as_view()),

    path("users/", UserListView.as_view()),

    path("profile/", MyProfileView.as_view()),

    path("token/refresh/", RefreshTokenView.as_view()),

    path("logout/", LogoutView.as_view()),

]
