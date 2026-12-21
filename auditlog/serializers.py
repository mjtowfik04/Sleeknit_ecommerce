from rest_framework import serializers

from .models import AuditLog


class AuditLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditLog
        fields = ["id", "created_at", "action", "target_type", "target_id",
                  "actor", "actor_email", "actor_role", "before", "after",
                  "reason", "ip_address"]
        read_only_fields = fields
