
from django.db import models
from django.conf import settings
from django.utils.text import slugify

class Store(models.Model):
    nid=models.ImageField(
        upload_to="nid/"
    )
    user = models.OneToOneField(
            settings.AUTH_USER_MODEL,
            on_delete=models.CASCADE,
            related_name="vendor_profile"
        )
    business_name = models.CharField(max_length=200)
    address = models.TextField()
    logo = models.ImageField(
        upload_to="stores/logos/",
        blank=True,
        null=True
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    def __str__(self):
        return self.business_name
