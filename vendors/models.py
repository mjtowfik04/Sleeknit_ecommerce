from django.db import models
from django.conf import settings
from django.core.files.storage import FileSystemStorage


def private_storage():
    return FileSystemStorage(location=settings.PRIVATE_MEDIA_ROOT)


class Store(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        SUSPENDED = "suspended", "Suspended"

    nid=models.ImageField(
        upload_to="stores/nid/",
        blank=True,
        null=True
    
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
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING
    )
    # status থেকে নিজে থেকেই সেট হয়
    is_active = models.BooleanField(default=False, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    def save(self, *args, **kwargs):
        self.is_active = self.status == self.Status.APPROVED
        if kwargs.get("update_fields") is not None:
            kwargs["update_fields"] = {*kwargs["update_fields"], "is_active"}
        super().save(*args, **kwargs)

    def __str__(self):
        return self.business_name