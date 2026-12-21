"""অননুমোদিত প্রবেশের একটাই নীতি, কঠোরভাবে যাচাই (403 বা 404 — "যেটা খুশি" না):

  * 404 = লক্ষ্যটা আপনার না (প্রকাশিত হোক বা না) বা নেই — দুই ক্ষেত্রে হুবহু একই উত্তর।
  * 403 = এই কাজের যোগ্যতা/role নেই, লক্ষ্য যা-ই হোক।
"""
from .test_authorization import BaseCase, make_user, client_for
from orders.models import Order, OrderItem, VendorOrder
from payments.models import Payment
from products.models import Product, ProductAttribute, ProductImage, ProductSize, ProductVariant
from reviews.models import Review
from vendors.models import Store


class NotYoursIs404Tests(BaseCase):
    def setUp(self):
        super().setUp()
        self.attr_b = ProductAttribute.objects.create(product=self.product_b, name="Color", value="Red")
        self.variant_b = ProductVariant.objects.create(
            product=self.product_b, options={"Color": "Red"}, stock=3)
        self.review_b = Review.objects.create(
            user=self.customer, product=self.product_b, rating=4, comment="ok", status="approved")

    def assertNotFound(self, response):
        self.assertEqual(response.status_code, 404, getattr(response, "data", None))

    def test_every_write_on_someone_elses_product_tree_is_404(self):
        for product in (self.product_b, self.product_b_pending):  # প্রকাশিত ও অপ্রকাশিত, একই উত্তর
            slug = product.slug
            self.assertNotFound(self.a.patch(f"/products/{slug}/", {"name": "x"}, format="json"))
            self.assertNotFound(self.a.put(f"/products/{slug}/", {"name": "x"}, format="json"))
            self.assertNotFound(self.a.delete(f"/products/{slug}/"))
            self.assertNotFound(self.a.post(f"/products/{slug}/bulk-sizes/", {"sizes": [{"value": "1"}]}, format="json"))
            self.assertNotFound(self.a.post(f"/products/{slug}/bulk-images/", {}, format="multipart"))
        for url in (
            f"/product-images/{self.image_b.pk}/", f"/product-sizes/{self.size_b.pk}/",
            f"/product-attributes/{self.attr_b.pk}/", f"/product-variants/{self.variant_b.pk}/",
        ):
            self.assertNotFound(self.a.patch(url, {"is_primary": True}, format="json"))
            self.assertNotFound(self.a.delete(url))
        self.assertTrue(ProductImage.objects.filter(pk=self.image_b.pk).exists())
        self.assertTrue(ProductSize.objects.filter(pk=self.size_b.pk).exists())
        self.assertTrue(ProductAttribute.objects.filter(pk=self.attr_b.pk).exists())
        self.assertTrue(ProductVariant.objects.filter(pk=self.variant_b.pk).exists())

    def test_child_create_or_move_with_someone_elses_product_is_404(self):
        mine = ProductSize.objects.create(product=self.product_a, size="S", value="1")
        for url, body in (
            ("/product-sizes/", {"size": "L", "value": "42"}),
            ("/product-images/", {"image": "products/images/z.jpg"}),
            ("/product-attributes/", {"name": "N", "value": "V"}),
            ("/product-variants/", {"options": {"Color": "Blue"}, "stock": 1}),
        ):
            for product in (self.product_b, self.product_b_pending):
                self.assertNotFound(self.a.post(url, {**body, "product": product.pk}, format="json"))
        self.assertNotFound(self.a.patch(f"/product-sizes/{mine.pk}/", {"product": self.product_b.pk}, format="json"))
        self.assertEqual(self.product_b.sizes.count(), 1)
        mine.refresh_from_db()
        self.assertEqual(mine.product_id, self.product_a.pk)

    def test_nonexistent_product_gives_the_same_404_as_someone_elses(self):
        self.assertNotFound(self.a.post(
            "/product-sizes/", {"product": 999999, "size": "L", "value": "1"}, format="json"))
        self.assertNotFound(self.a.patch("/products/no-such-slug/", {"name": "x"}, format="json"))
        hidden = self.a.patch(f"/products/{self.product_b_pending.slug}/", {"name": "x"}, format="json")
        missing = self.a.patch("/products/no-such-slug/", {"name": "x"}, format="json")
        self.assertEqual(hidden.data, missing.data)

    def test_store_write_by_non_owner_is_404_even_for_a_public_store(self):
        for method in ("patch", "put", "delete"):
            res = getattr(self.b, method)(f"/stores/{self.store_a.pk}/", {"business_name": "x"}, format="json")
            self.assertNotFound(res)
        self.assertEqual(self.b.get(f"/stores/{self.store_a.pk}/").status_code, 200)  # পড়া খোলা
        self.store_a.refresh_from_db()
        self.assertEqual(self.store_a.business_name, "A")

    def test_vendor_order_access_by_other_vendor_is_404(self):
        order = Order.objects.create(customer=self.customer, full_name="n", phone="01712345678", address="a")
        part = VendorOrder.objects.create(order=order, store=self.store_a, subtotal=100)
        self.assertNotFound(self.b.get(f"/vendor-orders/{part.pk}/"))
        self.assertNotFound(self.b.post(f"/vendor-orders/{part.pk}/set_status/", {"status": "cancelled"}, format="json"))
        self.assertNotFound(self.cust.get(f"/vendor-orders/{part.pk}/"))

    def test_review_write_by_non_owner_is_404(self):
        url = f"/reviews/{self.review_b.pk}/"
        self.assertEqual(self.cust2.get(url).status_code, 200)  # approved, সবাই দেখে
        self.assertNotFound(self.cust2.patch(url, {"comment": "x"}, format="json"))
        self.assertNotFound(self.cust2.delete(url))
        self.assertNotFound(self.adm.patch(url, {"comment": "x"}, format="json"))  # admin-এর পথ admin-api
        self.review_b.refresh_from_db()
        self.assertEqual(self.review_b.comment, "ok")

    def test_owner_still_can_do_everything(self):
        self.assertEqual(self.b.patch(f"/products/{self.product_b.slug}/", {"stock": 4}, format="json").status_code, 200)
        self.assertEqual(self.b.patch(f"/product-sizes/{self.size_b.pk}/", {"value": "41"}, format="json").status_code, 200)
        self.assertEqual(self.cust.patch(f"/reviews/{self.review_b.pk}/", {"comment": "better"}, format="json").status_code, 200)


class MissingCapabilityIs403Tests(BaseCase):
    def test_no_active_store_gets_403_on_product_writes_whatever_the_target(self):
        pending = make_user("p@x.com", "vendor")
        Store.objects.create(user=pending, business_name="P", address="p")  # pending
        suspended = make_user("s@x.com", "vendor")
        Store.objects.create(user=suspended, business_name="S", address="s", status="suspended")
        payload = {"name": "X", "category_id": self.category.pk, "description": "d", "price": "10", "stock": 1}
        for user in (self.customer, pending, suspended):
            client = client_for(user)
            self.assertEqual(client.post("/products/", payload, format="json").status_code, 403)
            for slug in (self.product_b.slug, self.product_b_pending.slug, "no-such-slug"):
                self.assertEqual(client.patch(f"/products/{slug}/", {"name": "x"}, format="json").status_code, 403)
            self.assertEqual(client.post(
                "/product-sizes/", {"product": self.product_b.pk, "size": "L", "value": "1"}, format="json").status_code, 403)

    def test_admin_endpoints_are_403_for_non_staff_and_401_for_anonymous(self):
        for client in (self.a, self.cust):
            self.assertEqual(client.get("/admin-api/stores/").status_code, 403)
            self.assertEqual(client.post(f"/admin-api/products/{self.product_b.pk}/approve/").status_code, 403)
        self.assertEqual(self.anon.get("/admin-api/stores/").status_code, 401)

    def test_customer_cannot_open_a_store_403(self):
        res = self.cust.post("/stores/", {"business_name": "Mine", "address": "x"}, format="json")
        self.assertEqual(res.status_code, 403)
