"""পুরনো (Phase 1-এর আগের) order-এর ডেটা নতুন কাঠামোয় ঠিকভাবে যায় কিনা"""
from decimal import Decimal as D

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class BackfillMigrationTests(TransactionTestCase):
    after = [("orders", "0008_backfill_shipments")]

    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def setUp(self):
        from django.db.migrations.loader import MigrationLoader
        names = [n for (a, n) in MigrationLoader(connection).disk_migrations if a == "orders"]
        six = sorted(n for n in names if n.startswith("0006"))
        self.before = [("orders", six[0])]

    def test_legacy_orders_are_converted(self):
        old = self.migrate(self.before)
        User, Store = old.get_model("users", "User"), old.get_model("vendors", "Store")
        Order, Part = old.get_model("orders", "Order"), old.get_model("orders", "VendorOrder")
        customer = User.objects.create(email="c@x.com", name="c", user_name="c", password="x")
        stores = [Store.objects.create(user=User.objects.create(email=f"v{i}@x.com", name="v", user_name=f"v{i}", password="x"),
                                       business_name=f"S{i}", address="a", status="approved") for i in range(3)]
        order = Order.objects.create(
            customer=customer, full_name="n", phone="01711111111", address="a",
            subtotal=D("1000"), discount_amount=D("100"), delivery_fee=D("60"),
            total_amount=D("960"), status="confirmed")
        a = Part.objects.create(order=order, store=stores[0], subtotal=D("600"), status="accepted")
        b = Part.objects.create(order=order, store=stores[1], subtotal=D("400"), status="shipped")
        gone = Part.objects.create(order=order, store=stores[2], subtotal=D("50"), status="cancelled")

        new = self.migrate(self.after)
        Order, Part = new.get_model("orders", "Order"), new.get_model("orders", "VendorOrder")
        a, b, gone = Part.objects.get(pk=a.pk), Part.objects.get(pk=b.pk), Part.objects.get(pk=gone.pk)
        self.assertEqual((a.status, b.status, gone.status), ("confirmed", "shipped", "cancelled"))  # accepted -> confirmed
        # ছাড় ১০০ ও ফি ৬০ চালু Shipment-দের subtotal-এর অনুপাতে (৬০০ : ৪০০), বাতিলটা বাদ
        self.assertEqual((a.discount_amount, b.discount_amount), (D("60.00"), D("40.00")))
        self.assertEqual((a.delivery_charge, b.delivery_charge), (D("36.00"), D("24.00")))
        self.assertEqual((gone.discount_amount, gone.delivery_charge), (D("0"), D("0")))
        self.assertEqual(a.discount_amount + b.discount_amount, D("100"))
        self.assertEqual(a.delivery_charge + b.delivery_charge, D("60"))
        self.assertEqual(Order.objects.get().placed_total_amount, D("960"))

        # শেষে বর্তমান স্কিমায় ফিরে যাই যাতে পরের টেস্ট ঠিক থাকে
        self.migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())
