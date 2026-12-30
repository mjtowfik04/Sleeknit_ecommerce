from django.db import models
from django.contrib.auth.models import AbstractUser
from phonenumber_field.modelfields import PhoneNumberField
from users.managers import CustomUserManager
from django.conf import settings
from django.db import models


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

    @property
    def api_role(self):
        """API-তে দেখানো role: staff হলে 'admin', নইলে DB-র customer/vendor"""
        return "admin" if self.is_staff else self.role

    def __str__(self):
        return self.email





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


class Address(models.Model):
    """ক্রেতার সংরক্ষিত ডেলিভারি ঠিকানা (প্রতি ইউজারে সর্বোচ্চ ১০টি, একটাই default)"""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="addresses",
    )
    label = models.CharField(max_length=50, blank=True, default="")
    full_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=20)
    address_line = models.TextField()
    city = models.CharField(max_length=100)
    district = models.CharField(max_length=100, blank=True, default="")
    postal_code = models.CharField(max_length=10, blank=True, default="")
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-is_default", "-created_at", "-id"]
        verbose_name_plural = "addresses"
        constraints = [
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(is_default=True),
                name="one_default_address_per_user",
            )
        ]

    def __str__(self):
        return f"{self.user.email} - {self.label or self.city}"

