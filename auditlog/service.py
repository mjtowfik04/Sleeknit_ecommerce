from rest_framework.throttling import BaseThrottle

from .models import AuditLog


def client_ip(request):
    if request is None:
        return None
    return BaseThrottle().get_ident(request) or None


def role_of(user):
    if user is None or not getattr(user, "is_authenticated", False):
        return "system"
    if user.is_staff:
        return "admin"
    return getattr(user, "role", "") or "customer"


def record(action, target, *, actor=None, request=None, before=None, after=None,
           reason="", target_type=None, role=None):
    """একটা Audit Log লাইন লেখে। target = model object (নয়তো (type, id) জোড়া)"""
    if actor is None and request is not None and request.user.is_authenticated:
        actor = request.user
    if isinstance(target, tuple):
        kind, target_id = target
    else:
        kind, target_id = target_type or target._meta.model_name, target.pk
    return AuditLog.objects.create(
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        actor_email=getattr(actor, "email", "") or "",
        actor_role=role or role_of(actor),
        action=action, target_type=kind, target_id=str(target_id),
        before=before, after=after, reason=reason or "",
        ip_address=client_ip(request),
    )
