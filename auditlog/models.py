from django.conf import settings
from django.db import models


class AppendOnlyError(Exception):
    """Audit Log একবার লেখা হলে বদলানো বা মোছা যায় না"""


class AuditQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise AppendOnlyError("Audit Log বদলানো যাবে না।")

    def delete(self):
        raise AppendOnlyError("Audit Log মোছা যাবে না।")

    def bulk_update(self, *args, **kwargs):
        raise AppendOnlyError("Audit Log বদলানো যাবে না।")


class AuditLog(models.Model):
    """কে, কখন, কী, আগের ও পরের মান, IP — append-only (requirements §16)"""

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )
    # user পরে মুছে গেলেও কে করেছিল জানা যাবে
    actor_email = models.CharField(max_length=254, blank=True, default="")
    actor_role = models.CharField(max_length=20, blank=True, default="")  # admin/vendor/customer/system
    action = models.CharField(max_length=60, db_index=True)  # যেমন shipment.status_changed
    target_type = models.CharField(max_length=40, db_index=True)
    target_id = models.CharField(max_length=40, db_index=True)
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField(null=True, blank=True)
    reason = models.TextField(blank=True, default="")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    objects = AuditQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-id"]

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise AppendOnlyError("Audit Log বদলানো যাবে না।")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Audit Log মোছা যাবে না।")

    def __str__(self):
        return f"{self.action} {self.target_type}#{self.target_id}"
