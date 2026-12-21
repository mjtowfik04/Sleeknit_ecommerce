"""Bulk image/size upload এবং ProductSize এর "NULL" literal ঠিক করা।"""
import io

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from orders.models import OrderItem
from users.models import User
from vendors.models import Store
from .models import Category, Product, ProductImage, ProductSize

MEMORY_STORAGE = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


def client_for(user=None):
    client = APIClient()
    if user:
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(user).access_token}")
    return client


def png(name="a.png", content_type="image/png", size=(8, 8)):
    buffer = io.BytesIO()
    Image.new("RGB", size, "red").save(buffer, "PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type=content_type)


@override_settings(STORAGES=MEMORY_STORAGE)
class BulkBase(TestCase):
    def setUp(self):
        cache.clear()
        mk = lambda e: User.objects.create_user(e, "pw12345678", name=e, user_name=e.split("@")[0], role="vendor")
        self.a, self.b = mk("a@x.com"), mk("b@x.com")
        self.store_a = Store.objects.create(user=self.a, business_name="A", address="a", status="approved")
        Store.objects.create(user=self.b, business_name="B", address="b", status="approved")
        self.product = Product.objects.create(store=self.store_a, name="Tee", category=Category.objects.create(name="c"), description="d", price=100, stock=10)
        self.ca, self.cb, self.anon = client_for(self.a), client_for(self.b), client_for()
        self.images_url = f"/products/{self.product.slug}/bulk-images/"
        self.sizes_url = f"/products/{self.product.slug}/bulk-sizes/"

    def upload(self, client, files, **extra):
        return client.post(self.images_url, {"images": files, **extra}, format="multipart")


class BulkImageTests(BulkBase):
    def test_upload_many_first_becomes_primary(self):
        res = self.upload(self.ca, [png("1.png"), png("2.png"), png("3.png")])
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(len(res.data), 3)
        self.assertEqual(self.product.images.count(), 3)
        self.assertEqual(list(self.product.images.filter(is_primary=True).values_list("id", flat=True)), [res.data[0]["id"]])

    def test_primary_index_and_single_primary(self):
        res = self.upload(self.ca, [png(), png(), png()], primary_index="2")
        self.assertEqual(res.status_code, 201, res.data)
        primaries = list(self.product.images.filter(is_primary=True))
        self.assertEqual([p.id for p in primaries], [res.data[2]["id"]])
        self.assertEqual(self.upload(self.ca, [png()], primary_index="5").status_code, 400)

    def test_all_or_nothing_on_bad_file(self):
        bad = SimpleUploadedFile("x.png", b"not an image", content_type="image/png")
        res = self.upload(self.ca, [png(), bad])
        self.assertEqual(res.status_code, 400)
        self.assertIn("1", {str(k) for k in res.data["errors"]})
        self.assertEqual(self.product.images.count(), 0)

    def test_type_size_and_count_limits(self):
        self.assertEqual(self.upload(self.ca, [png("a.gif", "image/gif")]).status_code, 400)
        huge = SimpleUploadedFile("h.png", b"0" * (5 * 1024 * 1024 + 1), content_type="image/png")
        self.assertEqual(self.upload(self.ca, [huge]).status_code, 400)
        self.assertEqual(self.upload(self.ca, [png() for _ in range(11)]).status_code, 400)
        self.assertEqual(self.ca.post(self.images_url, {}, format="multipart").status_code, 400)
        self.assertEqual(self.product.images.count(), 0)
        for i in range(20):
            ProductImage.objects.create(product=self.product, image=f"products/images/{i}.jpg")
        self.assertEqual(self.upload(self.ca, [png()]).status_code, 400)  # প্রতি পণ্যে সর্বোচ্চ ২০

    def test_only_owner_can_upload(self):
        self.assertIn(self.upload(self.cb, [png()]).status_code, (403, 404))
        self.assertEqual(self.upload(self.anon, [png()]).status_code, 401)
        self.assertEqual(self.product.images.count(), 0)


class BulkSizeTests(BulkBase):
    def post(self, client, rows):
        return client.post(self.sizes_url, {"sizes": rows}, format="json")

    def test_bulk_create(self):
        res = self.post(self.ca, [{"size": "S", "value": "38"}, {"size": "M", "value": "40"}, {"size": "L", "value": "42"}])
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(self.product.sizes.count(), 3)

    def test_all_or_nothing(self):
        ProductSize.objects.create(product=self.product, size="M", value="40")
        for rows in (
            [{"size": "S", "value": "1"}, {"size": "S", "value": "1"}],          # তালিকায় ডুপ্লিকেট
            [{"size": "L", "value": "2"}, {"size": "M", "value": "40"}],          # আগে থেকেই আছে
            [{"size": "L", "value": "2"}, {"size": "XXXL", "value": "3"}],        # ভুল সাইজ
            [{"size": "L", "value": "2"}, "oops"],
        ):
            res = self.post(self.ca, rows)
            self.assertEqual(res.status_code, 400, rows)
            self.assertIn("errors", res.data)
        self.assertEqual(self.product.sizes.count(), 1)
        self.assertEqual(self.post(self.ca, []).status_code, 400)
        self.assertEqual(self.post(self.ca, [{"size": "S", "value": str(i)} for i in range(31)]).status_code, 400)

    def test_only_owner(self):
        self.assertIn(self.post(self.cb, [{"size": "S", "value": "1"}]).status_code, (403, 404))
        self.assertEqual(self.post(self.anon, [{"size": "S", "value": "1"}]).status_code, 401)
        self.assertEqual(self.product.sizes.count(), 0)


class NullLiteralTests(BulkBase):
    def test_no_size_is_null_not_the_word_null(self):
        res = self.post_size({"value": "40"})
        self.assertEqual(res.status_code, 201, res.data)
        self.assertIsNone(res.data["size"])
        self.assertIsNone(res.data["size_display"])
        self.assertEqual(ProductSize.objects.get().size, "")
        listing = self.ca.get("/product-sizes/")
        self.assertNotIn("NULL", str(listing.data))

    def test_legacy_clients_sending_NULL_or_null(self):
        for payload in ({"size": "NULL", "value": "1"}, {"size": None, "value": "2"}):
            res = self.post_size(payload)
            self.assertEqual(res.status_code, 201, res.data)
            self.assertIsNone(res.data["size"])
        self.assertFalse(ProductSize.objects.filter(size="NULL").exists())

    def test_real_sizes_unchanged(self):
        res = self.post_size({"size": "XL", "value": "44"})
        self.assertEqual((res.data["size"], res.data["size_display"]), ("XL", "Extra Large"))

    def test_product_detail_has_no_NULL_text(self):
        ProductSize.objects.create(product=self.product, value="40")
        self.assertNotIn("NULL", str(self.ca.get(f"/products/{self.product.slug}/").data))

    def post_size(self, payload):
        return self.ca.post("/product-sizes/", {"product": self.product.id, **payload}, format="json")

    def test_order_snapshot_has_no_NULL(self):
        size = ProductSize.objects.create(product=self.product, value="40")
        customer = User.objects.create_user("c@x.com", "pw12345678", name="c", user_name="c")
        cust = client_for(customer)
        cust.post("/cart/items/", {"product": self.product.id, "size": size.id, "quantity": 1}, format="json")
        res = cust.post("/orders/", {"full_name": "c", "phone": "01712345678", "address": "d", "district": "Dhaka"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(OrderItem.objects.get().size, "40")
