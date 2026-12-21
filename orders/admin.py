from django.contrib import admin

from .models import (
    Coupon, CouponRedemption, DeliveryMethod, Order, OrderItem,
    ShipmentStatusHistory, VendorOrder,
)


@admin.register(DeliveryMethod)
class DeliveryMethodAdmin(admin.ModelAdmin):
    list_display = ("name", "fee", "free_over", "estimated_days", "is_active", "sort_order")
    list_editable = ("is_active", "sort_order")


@admin.register(Coupon)
class CouponAdmin(admin.ModelAdmin):
    list_display = ("code", "discount_type", "value", "min_order_amount",
                    "used_count", "usage_limit", "expires_at", "is_active")
    list_filter = ("is_active", "discount_type")
    search_fields = ("code",)
    readonly_fields = ("used_count",)


@admin.register(CouponRedemption)
class CouponRedemptionAdmin(admin.ModelAdmin):
    list_display = ("coupon", "user", "order", "released", "created_at")


class NoDeleteAdmin(admin.ModelAdmin):
    """Order, Shipment ও Item Django admin থেকেও মোছা যায় না (হিসাব ও Audit সুরক্ষা)"""

    def has_delete_permission(self, request, obj=None):
        return False

    def get_actions(self, request):
        actions = super().get_actions(request)
        actions.pop("delete_selected", None)
        return actions


admin.site.register(Order, NoDeleteAdmin)
admin.site.register(VendorOrder, NoDeleteAdmin)
admin.site.register(OrderItem, NoDeleteAdmin)
admin.site.register(ShipmentStatusHistory, NoDeleteAdmin)
