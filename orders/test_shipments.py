"""Shipment লাইফসাইকেল: Role-ভিত্তিক Transition, History/Audit, Order Status হিসাব, Cancel/Archive।"""
from decimal import Decimal as D

from django.contrib import admin as django_admin
from django.core.management import call_command
from django.test import SimpleTestCase
from io import StringIO

from auditlog.models import AppendOnlyError, AuditLog
from delivery.models import Courier
from products.models import Product
from .models import Order, OrderItem, ShipmentStatusHistory, VendorOrder
from .services import derive_order_status
from .test_vendor_orders import VendorOrderBase


class DeriveOrderStatusTests(SimpleTestCase):
    """requirements §6.5 এর টেবিল"""

    def test_table(self):
        cases = [
            ([], "pending"),
            (["pending", "pending"], "pending"),                       # সব PENDING
            (["confirmed", "confirmed"], "confirmed"),
            (["processing", "processing"], "processing"),
            (["pending", "confirmed"], "pending"),                     # পেছনের ধাপ
            (["confirmed", "processing"], "confirmed"),
            (["shipped", "shipped"], "shipped"),
            (["shipped", "confirmed"], "partially_shipped"),           # কিছু এগিয়েছে, কিছু বাকি
            (["shipped", "pending", "processing"], "partially_shipped"),
            (["shipped", "cancelled"], "shipped"),                     # বাতিল বাদ
            (["delivered", "delivered"], "delivered"),                 # সব DELIVERED
            (["delivered", "shipped"], "partially_delivered"),
            (["delivered", "confirmed"], "partially_delivered"),
            (["delivered", "cancelled"], "completed_with_cancellation"),
            (["delivered", "delivered", "cancelled"], "completed_with_cancellation"),
            (["cancelled", "cancelled"], "cancelled"),                 # সব CANCELLED
            (["cancelled", "confirmed"], "confirmed"),
            (["delivered", "return_requested"], "delivered"),
            (["delivered", "returned", "cancelled"], "completed_with_cancellation"),
        ]
        for statuses, expected in cases:
            self.assertEqual(derive_order_status(statuses), expected, statuses)


class ShipmentBase(VendorOrderBase):
    def setUp(self):
        super().setUp()
        self.order = self.place([("a", 100, 1), ("b", 200, 1)])
        self.start_cod(self.order)

    def shipment_url(self, name, who="vendor"):
        base = "/vendor/shipments" if who == "vendor" else "/admin-api/shipments"
        return f"{base}/{self.part(self.order, name).id}/status/"

    def vendor(self, name, status, **extra):
        return self.clients[name].patch(self.shipment_url(name), {"status": status, **extra}, format="json")

    def admin_do(self, name, status, **extra):
        return self.adm.patch(self.shipment_url(name, "admin"), {"status": status, **extra}, format="json")

    def status_of(self, name):
        return self.part(self.order, name).status

    def order_status(self):
        self.order.refresh_from_db()
        return self.order.status

    def advance(self, name, upto):
        order_of = ["pending", "confirmed", "processing", "shipped", "delivered"]
        steps = [("confirmed", "admin"), ("processing", "vendor"), ("shipped", "vendor"), ("delivered", "admin")]
        for status, who in steps:
            if order_of.index(self.status_of(name)) >= order_of.index(status):
                if status == upto:
                    return
                continue
            extra = {"tracking_number": "TRK-9"} if status == "shipped" else {}
            res = self.admin_do(name, status, **extra) if who == "admin" else self.vendor(name, status, **extra)
            self.assertEqual(res.status_code, 200, (status, res.data))
            if status == upto:
                return


class TransitionRuleTests(ShipmentBase):
    def test_vendor_cannot_confirm_or_deliver_only_admin(self):
        self.assertEqual(self.vendor("a", "confirmed").status_code, 403)
        self.advance("a", "shipped")
        self.assertEqual(self.vendor("a", "delivered").status_code, 403)
        self.assertEqual(self.status_of("a"), "shipped")

    def test_vendor_happy_path_needs_admin_confirm_first(self):
        self.assertEqual(self.vendor("a", "processing").status_code, 400)  # confirm আগে
        self.assertEqual(self.admin_do("a", "confirmed").status_code, 200)
        self.assertEqual(self.vendor("a", "processing").status_code, 200)
        no_tracking = self.vendor("a", "shipped")
        self.assertEqual(no_tracking.status_code, 400)
        self.assertIn("tracking_number", no_tracking.data)
        self.assertEqual(self.vendor("a", "shipped", tracking_number="TRK-1").status_code, 200)
        self.assertEqual(self.part(self.order, "a").tracking_number, "TRK-1")

    def test_vendor_cannot_go_backwards_or_skip(self):
        self.advance("a", "processing")
        self.assertEqual(self.vendor("a", "confirmed").status_code, 400)
        self.assertEqual(self.vendor("a", "pending").status_code, 400)
        self.assertEqual(self.vendor("a", "delivered").status_code, 400)  # skip
        self.assertEqual(self.vendor("a", "processing").status_code, 400)  # একই
        self.assertEqual(self.status_of("a"), "processing")

    def test_vendor_can_never_cancel_or_use_old_accepted(self):
        for target in ("pending", "confirmed", "processing"):
            if target != "pending":
                self.advance("a", target)
            res = self.vendor("a", "cancelled", reason="no stock")
            self.assertEqual(res.status_code, 403, (target, res.data))
        self.assertEqual(self.vendor("a", "accepted").status_code, 400)  # আর নেই
        self.assertNotEqual(self.status_of("a"), "cancelled")

    def test_vendor_cannot_edit_core_fields_through_the_status_endpoint(self):
        self.admin_do("a", "confirmed")
        before = VendorOrder.objects.values().get(pk=self.part(self.order, "a").pk)
        res = self.vendor("a", "processing", subtotal="1", delivery_charge="0", discount_amount="99",
                          total="1", store=self.stores["b"].id, order=999, price="1")
        self.assertEqual(res.status_code, 200)
        after = VendorOrder.objects.values().get(pk=before["id"])
        for field in ("subtotal", "delivery_charge", "discount_amount", "store_id", "order_id"):
            self.assertEqual(before[field], after[field], field)
        item = OrderItem.objects.get(vendor_order_id=before["id"])
        self.assertEqual(item.price, D("100.00"))

    def test_vendor_has_no_edit_or_delete_routes(self):
        url = f"/vendor/shipments/{self.part(self.order, 'a').id}/"
        for method in ("put", "patch", "delete", "post"):
            self.assertEqual(getattr(self.clients["a"], method)(url, {}, format="json").status_code, 405, method)

    def test_other_vendor_gets_404_and_nothing_changes(self):
        self.admin_do("a", "confirmed")
        res = self.clients["b"].patch(self.shipment_url("a"), {"status": "processing"}, format="json")
        self.assertEqual(res.status_code, 404)
        self.assertEqual(self.status_of("a"), "confirmed")

    def test_admin_follows_the_same_order_but_may_skip_the_vendor_role(self):
        self.assertEqual(self.admin_do("a", "processing").status_code, 400)  # confirm আগে
        self.advance("a", "delivered")
        self.assertEqual(self.status_of("a"), "delivered")
        self.assertIsNotNone(self.part(self.order, "a").delivered_at)

    def test_confirm_needs_a_payment_commitment(self):
        order = self.place([("c", 50, 1)])  # কোনো payment শুরু হয়নি
        res = self.adm.patch(f"/admin-api/shipments/{self.part(order, 'c').id}/status/", {"status": "confirmed"}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(self.part(order, "c").status, "pending")

    def test_courier_is_stored_and_inactive_courier_rejected(self):
        good = Courier.objects.create(name="Pathao")
        bad = Courier.objects.create(name="Old", is_active=False)
        self.advance("a", "processing")
        self.assertEqual(self.vendor("a", "shipped", tracking_number="T", courier=bad.id).status_code, 400)
        res = self.vendor("a", "shipped", tracking_number="T", courier=good.id)
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["courier_name"], "Pathao")
        self.assertIn("Pathao", [v["courier_name"] for v in self.anon_track()["vendor_orders"]])

    def anon_track(self):
        from rest_framework.test import APIClient
        res = APIClient().post("/orders/track/", {"order_number": self.order.order_number, "phone": "01712345678"}, format="json")
        self.assertEqual(res.status_code, 200)
        return res.data

    def test_legacy_set_status_path_still_works_for_allowed_steps(self):
        self.admin_do("a", "confirmed")
        res = self.clients["a"].post(f"/vendor-orders/{self.part(self.order, 'a').id}/set_status/", {"status": "processing"}, format="json")
        self.assertEqual(res.status_code, 200)


class CancelRulesTests(ShipmentBase):
    def test_admin_cancel_needs_a_reason(self):
        for body in ({}, {"reason": ""}, {"reason": "   "}):
            self.assertEqual(self.admin_do("a", "cancelled", **body).status_code, 400, body)
        self.assertEqual(self.status_of("a"), "pending")

    def test_admin_can_cancel_from_any_open_step_but_not_after_delivery(self):
        for target in ("pending", "confirmed", "processing", "shipped"):
            order = self.place([("c", 10, 1)])
            self.start_cod(order)
            part = self.part(order, "c")
            steps = ["confirmed", "processing", "shipped"]
            for status in steps[: steps.index(target) + 1] if target != "pending" else []:
                extra = {"tracking_number": "T"} if status == "shipped" else {}
                self.assertEqual(self.adm.patch(f"/admin-api/shipments/{part.id}/status/", {"status": status, **extra}, format="json").status_code, 200)
            res = self.adm.patch(f"/admin-api/shipments/{part.id}/status/", {"status": "cancelled", "reason": "r"}, format="json")
            self.assertEqual(res.status_code, 200, (target, res.data))
        self.advance("a", "delivered")
        self.assertEqual(self.admin_do("a", "cancelled", reason="r").status_code, 400)

    def test_cancelling_stores_the_reason_and_history(self):
        self.admin_do("a", "cancelled", reason="Out of stock")
        part = self.part(self.order, "a")
        self.assertEqual(part.cancel_reason, "Out of stock")
        last = part.history.last()
        self.assertEqual((last.from_status, last.to_status, last.actor_role, last.note), ("pending", "cancelled", "admin", "Out of stock"))

    def test_customer_unpaid_cancel_still_works_and_restores_everything(self):
        order = self.place([("c", 100, 3)])
        self.assertEqual(Product.objects.get(pk=self.products["c"].pk).stock, 47)
        res = self.cust.post(f"/orders/{order.id}/cancel/")
        self.assertEqual(res.status_code, 200, res.data)
        order.refresh_from_db()
        self.assertEqual(order.status, "cancelled")
        self.assertEqual(Product.objects.get(pk=self.products["c"].pk).stock, 50)
        self.assertEqual(order.placed_total_amount, D("380.00"))  # Place-এর মোট থেকে যায়
        self.assertEqual(order.total_amount, D("0.00"))
        row = AuditLog.objects.get(action="shipment.status_changed", target_id=str(self.part(order, "c").id), after__status="cancelled")
        self.assertEqual(row.actor_role, "customer")

    def test_customer_cannot_cancel_after_admin_confirmed(self):
        self.admin_do("a", "confirmed")
        res = self.cust.post(f"/orders/{self.order.id}/cancel/")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(self.status_of("a"), "confirmed")

    def test_auto_cancel_command_goes_through_the_same_path(self):
        from datetime import timedelta
        from django.utils import timezone
        order = self.place([("c", 100, 2)])
        Order.objects.filter(pk=order.pk).update(created_at=timezone.now() - timedelta(days=2))
        call_command("cancel_unpaid_orders", stdout=StringIO())
        order.refresh_from_db()
        self.assertEqual(order.status, "cancelled")
        self.assertEqual(Product.objects.get(pk=self.products["c"].pk).stock, 50)
        self.assertTrue(AuditLog.objects.filter(actor_role="system", action="shipment.status_changed").exists())


class OrderStatusIsDerivedTests(ShipmentBase):
    def test_order_follows_its_shipments(self):
        self.assertEqual(self.order_status(), "pending")
        self.admin_do("a", "confirmed")
        self.assertEqual(self.order_status(), "pending")      # b এখনো pending
        self.admin_do("b", "confirmed")
        self.assertEqual(self.order_status(), "confirmed")
        self.advance("a", "shipped")
        self.assertEqual(self.order_status(), "partially_shipped")
        self.admin_do("a", "delivered")
        self.assertEqual(self.order_status(), "partially_delivered")
        self.advance("b", "delivered")
        self.assertEqual(self.order_status(), "delivered")

    def test_cod_is_marked_paid_only_when_everything_is_delivered(self):
        self.advance("a", "delivered")
        self.assertEqual(self.order.payments.get().status, "pending")
        self.advance("b", "delivered")
        self.assertEqual(self.order.payments.get().status, "success")

    def test_delivered_plus_cancelled_is_completed_with_cancellation(self):
        self.admin_do("b", "cancelled", reason="r")
        self.assertEqual(self.order_status(), "pending")
        self.advance("a", "delivered")
        self.assertEqual(self.order_status(), "completed_with_cancellation")
        payment = self.order.payments.get()
        self.assertEqual((payment.status, payment.amount), ("success", D("180.00")))  # ১০০ + ৮০

    def test_all_cancelled_cancels_the_order(self):
        self.admin_do("a", "cancelled", reason="r")
        self.admin_do("b", "cancelled", reason="r")
        self.assertEqual(self.order_status(), "cancelled")
        self.assertEqual(self.order.payments.get().status, "failed")

    def test_customer_sees_each_shipment_status_separately(self):
        self.advance("a", "shipped")
        data = self.cust.get(f"/orders/{self.order.id}/").data
        self.assertEqual({v["store_name"]: v["status"] for v in data["vendor_orders"]}, {"a": "shipped", "b": "pending"})
        self.assertEqual(data["status"], "partially_shipped")


class HistoryAndAuditTests(ShipmentBase):
    def test_every_change_leaves_history_and_an_audit_row(self):
        self.admin_do("a", "confirmed", note="checked")
        self.vendor("a", "processing")
        history = [(h.from_status, h.to_status, h.actor_role) for h in self.part(self.order, "a").history.all()]
        self.assertEqual(history, [("", "pending", "customer"), ("pending", "confirmed", "admin"), ("confirmed", "processing", "vendor")])
        rows = AuditLog.objects.filter(action="shipment.status_changed", target_id=str(self.part(self.order, "a").id)).order_by("id")
        self.assertEqual([(r.before["status"], r.after["status"], r.actor_role) for r in rows],
                         [("pending", "confirmed", "admin"), ("confirmed", "processing", "vendor")])
        first = rows[0]
        self.assertEqual((first.actor_email, first.ip_address, first.reason, first.target_type),
                         ("adm@x.com", "127.0.0.1", "checked", "shipment"))
        self.assertIsNotNone(first.created_at)

    def test_refused_changes_leave_no_trace(self):
        before = (AuditLog.objects.count(), ShipmentStatusHistory.objects.count())
        self.vendor("a", "confirmed")            # 403
        self.vendor("a", "delivered")            # 400
        self.admin_do("a", "cancelled")          # 400 (কারণ নেই)
        self.assertEqual((AuditLog.objects.count(), ShipmentStatusHistory.objects.count()), before)

    def test_derived_order_status_changes_are_logged(self):
        self.admin_do("a", "confirmed")
        self.admin_do("b", "confirmed")
        row = AuditLog.objects.get(action="order.status_changed", after__status="confirmed")
        self.assertEqual((row.target_type, row.before["status"]), ("order", "pending"))

    def test_customer_timeline_endpoint(self):
        self.admin_do("a", "confirmed")
        res = self.cust.get(f"/my/shipments/{self.part(self.order, 'a').id}/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual([h["to_status"] for h in res.data["history"]], ["pending", "confirmed"])
        self.assertEqual(res.data["order_number"], self.order.order_number)
        self.assertEqual(res.data["delivery_charge"], "80.00")


class AuditLogIsAppendOnlyTests(ShipmentBase):
    def setUp(self):
        super().setUp()
        self.admin_do("a", "confirmed")
        self.row = AuditLog.objects.latest("id")

    def test_cannot_edit_or_delete(self):
        self.row.reason = "tampered"
        with self.assertRaises(AppendOnlyError):
            self.row.save()
        with self.assertRaises(AppendOnlyError):
            self.row.delete()
        with self.assertRaises(AppendOnlyError):
            AuditLog.objects.all().delete()
        with self.assertRaises(AppendOnlyError):
            AuditLog.objects.all().update(reason="x")
        self.assertEqual(AuditLog.objects.get(pk=self.row.pk).reason, "")

    def test_django_admin_is_read_only(self):
        model_admin = django_admin.site._registry[AuditLog]
        self.assertFalse(model_admin.has_add_permission(None))
        self.assertFalse(model_admin.has_change_permission(None))
        self.assertFalse(model_admin.has_delete_permission(None))

    def test_only_admin_can_read_them_and_filters_work(self):
        self.assertEqual(self.cust.get("/admin-api/audit-logs/").status_code, 403)
        self.assertEqual(self.clients["a"].get("/admin-api/audit-logs/").status_code, 403)
        res = self.adm.get("/admin-api/audit-logs/?action=shipment.status_changed&target_type=shipment")
        self.assertEqual(res.status_code, 200)
        rows = res.data["results"] if isinstance(res.data, dict) else res.data
        self.assertTrue(rows and all(r["action"] == "shipment.status_changed" for r in rows))
        for method in ("post", "put", "patch", "delete"):
            self.assertEqual(getattr(self.adm, method)(f"/admin-api/audit-logs/{self.row.pk}/", {}, format="json").status_code, 405)


class CancelRequestTests(ShipmentBase):
    def customer_request(self, name="a", reason="mind changed"):
        return self.cust.post(f"/my/shipments/{self.part(self.order, name).id}/cancel-request/", {"reason": reason}, format="json")

    def test_customer_can_request_before_processing_and_admin_decides(self):
        res = self.customer_request()
        self.assertEqual(res.status_code, 200, res.data)
        self.assertTrue(res.data["cancel_requested"])
        self.assertEqual(self.status_of("a"), "pending")  # শুধু অনুরোধ, বাতিল না
        queue = self.adm.get("/admin-api/shipments/?cancel_requested=true").data
        rows = queue["results"] if isinstance(queue, dict) else queue
        self.assertEqual([r["id"] for r in rows], [self.part(self.order, "a").id])
        self.assertEqual(rows[0]["cancel_requested_by"], "customer")
        self.assertEqual(self.admin_do("a", "cancelled", reason="approved request").status_code, 200)
        self.assertEqual(self.adm.get("/admin-api/shipments/?cancel_requested=true").data["results"], [])

    def test_customer_cannot_request_from_processing_on(self):
        self.advance("a", "processing")
        self.assertEqual(self.customer_request().status_code, 400)

    def test_request_rules(self):
        self.assertEqual(self.customer_request(reason="").status_code, 400)
        self.assertEqual(self.customer_request().status_code, 200)
        self.assertEqual(self.customer_request().status_code, 400)  # দ্বিতীয়বার না
        self.assertTrue(AuditLog.objects.filter(action="shipment.cancel_requested", actor_role="customer").exists())

    def test_another_customer_gets_404(self):
        from rest_framework.test import APIClient
        from rest_framework_simplejwt.tokens import RefreshToken
        from .test_vendor_orders import mk
        other = APIClient()
        other.credentials(HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(mk('o@x.com')).access_token}")
        sid = self.part(self.order, "a").id
        self.assertEqual(other.get(f"/my/shipments/{sid}/").status_code, 404)
        self.assertEqual(other.post(f"/my/shipments/{sid}/cancel-request/", {"reason": "x"}, format="json").status_code, 404)

    def test_vendor_can_request_until_processing_but_never_cancel(self):
        url = f"/vendor/shipments/{self.part(self.order, 'a').id}/cancel-request/"
        self.advance("a", "processing")
        res = self.clients["a"].post(url, {"reason": "defect"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(self.status_of("a"), "processing")
        self.advance("b", "shipped")
        res = self.clients["b"].post(f"/vendor/shipments/{self.part(self.order, 'b').id}/cancel-request/", {"reason": "x"}, format="json")
        self.assertEqual(res.status_code, 400)  # shipped হয়ে গেছে
        self.assertEqual(self.clients["b"].post(url, {"reason": "x"}, format="json").status_code, 404)


class AdminOrderManagementTests(ShipmentBase):
    url = property(lambda self: f"/admin-api/orders/{self.order.id}/")

    def test_cancel_whole_order_with_reason_skips_delivered_shipments(self):
        self.advance("a", "delivered")
        self.assertEqual(self.adm.post(self.url + "cancel/", {}, format="json").status_code, 400)  # কারণ নেই
        res = self.adm.post(self.url + "cancel/", {"reason": "fraud"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual((self.status_of("a"), self.status_of("b")), ("delivered", "cancelled"))
        self.assertEqual(self.order_status(), "completed_with_cancellation")
        self.assertEqual(self.adm.post(self.url + "cancel/", {"reason": "again"}, format="json").status_code, 400)  # আর কিছু বাকি নেই
        self.assertTrue(AuditLog.objects.filter(action="order.cancelled", reason="fraud").exists())

    def test_only_admin_may_cancel_or_archive(self):
        for client in (self.cust, self.clients["a"]):
            self.assertEqual(client.post(self.url + "cancel/", {"reason": "x"}, format="json").status_code, 403)
            self.assertEqual(client.post(self.url + "archive/").status_code, 403)

    def test_archive_only_finished_orders_and_hides_from_default_list(self):
        self.assertEqual(self.adm.post(self.url + "archive/").status_code, 400)  # এখনো চলছে
        self.advance("a", "delivered")
        self.advance("b", "delivered")
        res = self.adm.post(self.url + "archive/")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertTrue(res.data["is_archived"])
        ids = lambda q: [o["id"] for o in (lambda d: d["results"] if isinstance(d, dict) else d)(self.adm.get("/admin-api/orders/" + q).data)]
        self.assertNotIn(self.order.id, ids(""))
        self.assertIn(self.order.id, ids("?archived=true"))
        self.assertIn(self.order.id, ids("?archived=all"))
        self.assertTrue(Order.objects.filter(pk=self.order.pk).exists())  # ডেটা মোছে না
        self.assertEqual(self.adm.post(self.url + "unarchive/").status_code, 200)
        self.assertIn(self.order.id, ids(""))
        self.assertTrue(AuditLog.objects.filter(action="order.archived").exists())

    def test_cancelled_order_can_be_archived(self):
        self.adm.post(self.url + "cancel/", {"reason": "x"}, format="json")
        self.assertEqual(self.adm.post(self.url + "archive/").status_code, 200)

    def test_edit_contact_info_only_and_audited(self):
        res = self.adm.patch(self.url, {"full_name": "New Name", "address": "New road", "phone": "01811111111",
                                        "district": "Sylhet", "total_amount": "1", "delivery_fee": "0", "status": "delivered"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.order.refresh_from_db()
        self.assertEqual((self.order.full_name, self.order.address), ("New Name", "New road"))
        self.assertEqual((self.order.district, self.order.total_amount, self.order.delivery_fee, self.order.status),
                         ("Dhaka", D("460.00"), D("160.00"), "pending"))
        row = AuditLog.objects.get(action="order.edited")
        self.assertEqual((row.before["full_name"], row.after["full_name"]), ("n", "New Name"))
        self.assertEqual(row.actor_email, "adm@x.com")

    def test_edit_is_admin_only_and_blocked_on_cancelled(self):
        self.assertEqual(self.cust.patch(self.url, {"full_name": "x"}, format="json").status_code, 403)
        self.assertEqual(self.clients["a"].patch(self.url, {"full_name": "x"}, format="json").status_code, 403)
        self.adm.post(self.url + "cancel/", {"reason": "x"}, format="json")
        self.assertEqual(self.adm.patch(self.url, {"full_name": "x"}, format="json").status_code, 400)

    def test_orders_and_shipments_can_never_be_hard_deleted(self):
        self.assertEqual(self.adm.delete(self.url).status_code, 405)
        sid = self.part(self.order, "a").id
        self.assertEqual(self.adm.delete(f"/admin-api/shipments/{sid}/").status_code, 405)
        for model in (Order, VendorOrder, OrderItem):
            self.assertFalse(django_admin.site._registry[model].has_delete_permission(None), model)
        self.assertEqual(self.cust.delete(f"/orders/{self.order.id}/").status_code, 405)
        self.assertEqual(self.clients["a"].delete(f"/vendor/shipments/{sid}/").status_code, 405)

    def test_shipment_list_filters(self):
        self.admin_do("a", "confirmed")
        listing = lambda q: (lambda d: d["results"] if isinstance(d, dict) else d)(self.adm.get("/admin-api/shipments/" + q).data)
        self.assertEqual(len(listing("")), 2)
        self.assertEqual([r["store_name"] for r in listing("?status=confirmed")], ["a"])
        self.assertEqual([r["store_name"] for r in listing(f"?store={self.stores['b'].id}")], ["b"])
        self.assertEqual(self.cust.get("/admin-api/shipments/").status_code, 403)

    def test_dashboard_counts_cancel_requests(self):
        self.cust.post(f"/my/shipments/{self.part(self.order, 'a').id}/cancel-request/", {"reason": "x"}, format="json")
        data = self.adm.get("/admin-api/dashboard/").data
        self.assertEqual(data["needs_attention"]["cancel_requests"], 1)
        self.assertEqual(data["shipments"]["by_status"]["pending"], 2)
