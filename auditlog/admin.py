from django.contrib import admin

from .models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    """শুধু দেখা: যোগ, বদল বা মোছা কিছুই না"""
    list_display = ("created_at", "action", "target_type", "target_id", "actor_email", "actor_role")
    list_filter = ("action", "target_type", "actor_role")
    search_fields = ("actor_email", "target_id", "action")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
