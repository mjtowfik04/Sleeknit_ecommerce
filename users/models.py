from django.db import models
from django.contrib.auth.models import AbstractUser
from phonenumber_field.modelfields import PhoneNumberField
from users.managers import CustomUserManager

class User (AbstractUser):

    ROLE_CHOICES=[
        ("customer",'CUSTOMER'),
        ("vendor",'VENDOR')

    ]
    username=None
    role=models.CharField(
    choices=ROLE_CHOICES,
    default='customer')
    name=models.CharField(
    max_length=255,
    blank=False,
    null=False
    )
    email=models.EmailField(
    unique=True,
    blank=False,
    null=False
    )
    user_name=models.CharField(
    max_length=155,
    blank=False,
    null=False
    )
    phone=PhoneNumberField(
        region="BD",
        blank=True,
        null=True
    )
    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []
    objects = CustomUserManager()

    def __str__(self):
        return self.email



from django.conf import settings
from django.db import models


class EmailOTP(models.Model):

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="email_otp"
    )

    otp = models.CharField(max_length=128)

    created_at = models.DateTimeField(auto_now_add=True)

    expires_at = models.DateTimeField()

    attempts = models.PositiveSmallIntegerField(default=0)

    def __str__(self):
        return f"OTP - {self.user.email}"
