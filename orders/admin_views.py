"""শুধু admin (is_staff): dashboard পরিসংখ্যান ও সব অর্ডারের তালিকা/বিস্তারিত।"""
from datetime import timedelta

from django.db.models import Count, F, Q, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework import mixins, serializers
from rest_framework.decorators import action
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import GenericViewSet

from auditlog import service as audit
from payments.models import Payment
from products.models import Product
from products.paginations import DefaultPagination
from reviews.models import Review
from users.models import User
from vendors.models import Store

from . import services
from .admin_serializers import (
    AdminCouponSerializer,
    AdminOrderDetailSerializer, AdminOrderEditSerializer, AdminOrderListSerializer,
    AdminShipmentListSerializer, AdminVendorOrderSerializer,
)
from .models import Coupon, Order, OrderItem, VendorOrder
from .serializers import ShipmentStatusInputSerializer

LOW_STOCK = 5


def count_by(queryset, field):
    return {row[field]: row["n"] for row in queryset.values(field).annotate(n=Count("id"))}


class AdminDashboardView(APIView):
    """GET /admin-api/dashboard/?days=30 (১–৩৬৫)

    revenue = সফল পেমেন্ট − ফেরত (অনলাইন + delivered COD); cancelled অর্ডার sales এ ধরা হয় না।
    """
    permission_classes = [IsAdminUser]

    def get(self, request):
        raw = request.query_params.get("days", "30")
        days = min(max(int(raw), 1), 365) if raw.isdigit() else 30
        now = timezone.now()
        since = now - timedelta(days=days)

        period_orders = Order.objects.filter(created_at__gte=since)
        live_orders = period_orders.exclude(status="cancelled")
        revenue = (
            Payment.objects.filter(status="success", created_at__gte=since)
            .aggregate(v=Sum(F("amount") - F("refund_amount")))["v"] or 0
        )

        daily = {
            row["day"]: row
            for row in live_orders.annotate(day=TruncDate("created_at"))
            .values("day").annotate(orders=Count("id"), sales=Sum("total_amount"))
        }
        series = []
        for offset in range(days):
            day = timezone.localtime(since + timedelta(days=offset + 1)).date()
            row = daily.get(day)
            series.append({
                "date": day.isoformat(),
                "orders": row["orders"] if row else 0,
                "sales": str(row["sales"]) if row else "0.00",
            })

        refunds_due = Payment.objects.filter(status="refund_due")
        top_products = (
            OrderItem.objects.filter(vendor_order__order__created_at__gte=since)
            .exclude(vendor_order__status="cancelled")
            .values("product_id", "product_name")
            .annotate(quantity=Sum("quantity"), sales=Sum("subtotal"))
            .order_by("-quantity")[:5]
        )
        top_stores = (
            VendorOrder.objects.filter(order__created_at__gte=since)
            .exclude(status="cancelled")
            .values("store_id", "store__business_name")
            .annotate(orders=Count("id"), sales=Sum("subtotal"))
            .order_by("-sales")[:5]
        )

        return Response({
            "period_days": days,
            "generated_at": now,
            "orders": {
                "total_all_time": Order.objects.count(),
                "in_period": period_orders.count(),
                "by_status_all_time": count_by(Order.objects.all(), "status"),
                "sales_in_period": str(live_orders.aggregate(v=Sum("total_amount"))["v"] or 0),
            },
            "revenue_in_period": str(revenue),
            "users": {
                "total": User.objects.count(),
                "new_in_period": User.objects.filter(date_joined__gte=since).count(),
                "by_role": count_by(User.objects.all(), "role"),
            },
            "stores": {"by_status": count_by(Store.objects.all(), "status")},
            "shipments": {"by_status": count_by(VendorOrder.objects.all(), "status")},
            "products": {
                "by_status": count_by(Product.objects.all(), "status"),
                "low_stock": Product.objects.filter(status="approved", stock__lte=LOW_STOCK).count(),
            },
            "needs_attention": {
                "stores_pending": Store.objects.filter(status="pending").count(),
                "products_pending": Product.objects.filter(status="pending").count(),
                "reviews_pending": Review.objects.filter(status="pending").count(),
                "cancel_requests": VendorOrder.objects.filter(
                    cancel_requested_at__isnull=False
                ).exclude(status__in=["cancelled", "delivered", "returned"]).count(),
                "refunds_due_count": refunds_due.count(),
                "refunds_due_amount": str(refunds_due.aggregate(v=Sum("refund_amount"))["v"] or 0),
            },
            "daily": series,
            "top_products": list(top_products),
            "top_stores": [
                {"store_id": r["store_id"], "store_name": r["store__business_name"],
                 "orders": r["orders"], "sales": str(r["sales"])}
                for r in top_stores
            ],
        })


def parse_date_param(params, name):
    raw = params.get(name)
    if not raw:
        return None
    value = parse_date(raw)
    if value is None:
        raise serializers.ValidationError({name: "YYYY-MM-DD ফরম্যাটে তারিখ দিন।"})
    return value


class AdminOrderViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin,
                        mixins.UpdateModelMixin, GenericViewSet):
    """GET /admin-api/orders/ ও /admin-api/orders/{id}/

    PATCH /admin-api/orders/{id}/            যোগাযোগের তথ্য শুধরানো (Audit Log-এ)
    POST  /admin-api/orders/{id}/cancel/     {"reason"} — কারণসহ, যেসব Shipment এখনো cancel করা যায়
    POST  /admin-api/orders/{id}/archive/    শেষ হওয়া order তালিকা থেকে সরানো (unarchive/ও আছে)
    DELETE নেই — Order কখনো মোছা যায় না।

    ফিল্টার: status, payment_status, method, store, customer, date_from, date_to, search,
    ordering, archived (ডিফল্ট: archived বাদ; true = শুধু archived; all = সব)
    """
    permission_classes = [IsAdminUser]
    pagination_class = DefaultPagination
    ORDERING = {"created_at", "total_amount", "order_number", "status"}
    http_method_names = ["get", "patch", "post", "head", "options"]  # PUT/DELETE নেই

    def get_serializer_class(self):
        if self.action == "partial_update":
            return AdminOrderEditSerializer
        return AdminOrderDetailSerializer if self.action == "retrieve" else AdminOrderListSerializer

    def get_queryset(self):
        queryset = Order.objects.select_related("customer").prefetch_related(
            "payments", "vendor_orders__store", "vendor_orders__items",
            "vendor_orders__courier", "vendor_orders__history",
        )
        if self.action != "list":
            return queryset
        params = self.request.query_params

        archived = params.get("archived", "false").lower()
        if archived in ("true", "1"):
            queryset = queryset.filter(is_archived=True)
        elif archived != "all":
            queryset = queryset.filter(is_archived=False)

        if params.get("status") in {s for s, _ in Order.Status.choices}:
            queryset = queryset.filter(status=params["status"])
        if params.get("customer", "").isdigit():
            queryset = queryset.filter(customer_id=params["customer"])
        if params.get("store", "").isdigit():
            queryset = queryset.filter(vendor_orders__store_id=params["store"])
        payment_filter = Q()
        if params.get("payment_status") in {s for s, _ in Payment.Status.choices}:
            payment_filter &= Q(payments__status=params["payment_status"])
        if params.get("method") in {m for m, _ in Payment.Method.choices}:
            payment_filter &= Q(payments__method=params["method"])
        if payment_filter:
            queryset = queryset.filter(payment_filter)
        start, end = parse_date_param(params, "date_from"), parse_date_param(params, "date_to")
        if start:
            queryset = queryset.filter(created_at__date__gte=start)
        if end:
            queryset = queryset.filter(created_at__date__lte=end)
        search = (params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(
                Q(order_number__icontains=search) | Q(full_name__icontains=search)
                | Q(phone__icontains=search) | Q(customer__email__icontains=search)
                | Q(customer__name__icontains=search)
            )

        ordering = params.get("ordering", "-created_at")
        if ordering.lstrip("-") not in self.ORDERING:
            ordering = "-created_at"
        return queryset.distinct().order_by(ordering, "-id")

    def perform_update(self, serializer):
        order = serializer.instance
        if order.status == Order.Status.CANCELLED:
            raise serializers.ValidationError("Cancel হওয়া order-এর তথ্য বদলানো যাবে না।")
        fields = list(serializer.validated_data)
        before = {f: str(getattr(order, f)) for f in fields}
        order = serializer.save()
        after = {f: str(getattr(order, f)) for f in fields}
        if before != after:
            audit.record("order.edited", order, request=self.request, before=before, after=after)

    def partial_update(self, request, *args, **kwargs):
        super().partial_update(request, *args, **kwargs)
        order = self.get_queryset().get(pk=kwargs["pk"])
        return Response(AdminOrderDetailSerializer(order).data)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        order = self.get_object()
        services.admin_cancel_order(
            order.pk, reason=request.data.get("reason", ""), actor=request.user, request=request)
        return Response(AdminOrderDetailSerializer(self.get_queryset().get(pk=order.pk)).data)

    def _set_archived(self, request, value):
        order = self.get_object()
        if value and order.status not in services.TERMINAL_ORDER:
            raise serializers.ValidationError(
                "শুধু শেষ হওয়া (delivered/cancelled) order archive করা যায়।")
        before = {"is_archived": order.is_archived}
        order.is_archived = value
        order.archived_at = timezone.now() if value else None
        order.save(update_fields=["is_archived", "archived_at"])
        audit.record(
            "order.archived" if value else "order.unarchived", order, request=request,
            before=before, after={"is_archived": value},
        )
        return Response(AdminOrderDetailSerializer(self.get_queryset().get(pk=order.pk)).data)

    @action(detail=True, methods=["post"])
    def archive(self, request, pk=None):
        return self._set_archived(request, True)

    @action(detail=True, methods=["post"])
    def unarchive(self, request, pk=None):
        return self._set_archived(request, False)


class AdminShipmentViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin,
                           GenericViewSet):
    """GET /admin-api/shipments/?status=&store=&cancel_requested=true&search=
    PATCH /admin-api/shipments/{id}/status/ — Admin সব ধাপ করতে পারে (নিয়ম মেনে):
    PENDING→CONFIRMED (Payment যাচাইসহ), →PROCESSING, →SHIPPED (tracking সহ), →DELIVERED,
    এবং cancelled (কারণ বাধ্যতামূলক: "reason")।"""
    permission_classes = [IsAdminUser]
    pagination_class = DefaultPagination

    def get_serializer_class(self):
        return AdminVendorOrderSerializer if self.action == "retrieve" else AdminShipmentListSerializer

    def get_queryset(self):
        queryset = VendorOrder.objects.select_related("order", "store", "courier").prefetch_related(
            "items", "history")
        params = self.request.query_params
        if params.get("status") in {s for s, _ in VendorOrder.Status.choices}:
            queryset = queryset.filter(status=params["status"])
        if params.get("store", "").isdigit():
            queryset = queryset.filter(store_id=params["store"])
        if params.get("cancel_requested", "").lower() in ("1", "true"):
            queryset = queryset.filter(cancel_requested_at__isnull=False).exclude(
                status__in=["cancelled", "delivered", "returned"])
        search = (params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(
                Q(order__order_number__icontains=search) | Q(store__business_name__icontains=search)
                | Q(tracking_number__icontains=search))
        return queryset.order_by("-id")

    @action(detail=True, methods=["patch", "post"])
    def status(self, request, pk=None):
        shipment = self.get_object()
        body = ShipmentStatusInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        services.change_shipment_status(
            shipment.pk, data["status"], actor=request.user, role=services.ADMIN,
            request=request, note=body.note_text(),
            tracking_number=data.get("tracking_number", ""), courier=data.get("courier"),
        )
        return Response(AdminVendorOrderSerializer(self.get_queryset().get(pk=shipment.pk)).data)


class AdminCouponViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, GenericViewSet):
    """GET /admin-api/coupons/?status=active|inactive|scheduled|expired|exhausted
    &is_active=true|false&expired=true|false&search=

    status = coupon_state() (checkout-এর validation-ও এটাই)। per-user সীমা ও ন্যূনতম অর্ডার
    ক্রেতা/cart-ভেদে আলাদা, তাই "active" কুপনও কারো ক্ষেত্রে validate না হতে পারে।
    """
    serializer_class = AdminCouponSerializer
    permission_classes = [IsAdminUser]
    pagination_class = DefaultPagination

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "now": self.now}

    def initial(self, request, *args, **kwargs):
        self.now = timezone.now()  # filter ও status একই সময় ধরে
        super().initial(request, *args, **kwargs)

    def get_queryset(self):
        queryset = Coupon.objects.order_by("-created_at", "-id")
        if self.action != "list":
            return queryset
        params = self.request.query_params
        inactive = Q(is_active=False)
        scheduled = Q(starts_at__isnull=False, starts_at__gt=self.now)
        expired = Q(expires_at__isnull=False, expires_at__lte=self.now)
        exhausted = Q(usage_limit__isnull=False, used_count__gte=F("usage_limit"))
        states = {
            "inactive": inactive,
            "scheduled": ~inactive & scheduled,
            "expired": ~inactive & ~scheduled & expired,
            "exhausted": ~inactive & ~scheduled & ~expired & exhausted,
            "active": ~inactive & ~scheduled & ~expired & ~exhausted,
        }
        status = params.get("status")
        if status:
            if status not in states:
                raise serializers.ValidationError({"status": "অজানা status।"})
            queryset = queryset.filter(states[status])
        for name, condition in (("is_active", ~inactive), ("expired", expired)):
            value = params.get(name, "").lower()
            if value in ("true", "1"):
                queryset = queryset.filter(condition)
            elif value in ("false", "0"):
                queryset = queryset.filter(~condition)
        search = (params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(Q(code__icontains=search) | Q(description__icontains=search))
        return queryset
