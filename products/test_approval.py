"""পণ্য ও review approval flow (admin-only, ভেন্ডর/ক্রেতা নিজে approve করতে পারে না)।"""
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from reviews.models import Review
from users.models import User
from vendors.models import Store
from .models import Category, Product
from .test_bulk_and_size import MEMORY_STORAGE, png


def client_for(user=None):
    client = APIClient()
    if user:
        token = RefreshToken.for_user(user).access_token
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


def items(data):
    return data.get("results", data) if isinstance(data, dict) else data


@override_settings(PRODUCT_APPROVAL_REQUIRED=True)
class ApprovalBase(TestCase):
    def setUp(self):
        cache.clear()
        mk = lambda e, **k: User.objects.create_user(e, "pw12345678", name=e, user_name=e.split("@")[0], **k)
        self.vendor = mk("v@x.com", role="vendor")
        self.other_vendor = mk("o@x.com", role="vendor")
        self.customer = mk("c@x.com")
        self.admin = User.objects.create_superuser("a@x.com", "pw12345678", name="a", user_name="a")
        self.store = Store.objects.create(user=self.vendor, business_name="S", address="a", status="approved")
        Store.objects.create(user=self.other_vendor, business_name="O", address="o", status="approved")
        self.category = Category.objects.create(name="Cat")
        self.v, self.o = client_for(self.vendor), client_for(self.other_vendor)
        self.c, self.adm, self.anon = client_for(self.customer), client_for(self.admin), client_for()

    def create_via_api(self):
        res = self.v.post("/products/", {
            "name": "Fresh Tee", "category_id": self.category.id,
            "description": "d", "price": "50.00", "stock": 5}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        return Product.objects.get(pk=res.data["id"])

    def public_names(self):
        return [p["name"] for p in items(self.anon.get("/products/").data)]


class ProductApprovalTests(ApprovalBase):
    def test_new_vendor_product_starts_pending_and_is_hidden(self):
        product = self.create_via_api()
        self.assertEqual(product.status, "pending")
        self.assertNotIn("Fresh Tee", self.public_names())
        own = [p["name"] for p in items(self.v.get("/products/").data)]
        self.assertIn("Fresh Tee", own)  # ভেন্ডর নিজেরটা দেখে
        other = [p["name"] for p in items(self.o.get("/products/").data)]
        self.assertNotIn("Fresh Tee", other)

    def test_pending_product_cannot_be_added_to_cart(self):
        product = self.create_via_api()
        res = self.c.post("/cart/items/", {"product": product.id, "quantity": 1}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_vendor_cannot_set_status_when_creating_or_editing(self):
        res = self.v.post("/products/", {
            "name": "Sneaky", "category_id": self.category.id, "description": "d",
            "price": "1.00", "stock": 1, "status": "approved"}, format="json")
        self.assertEqual(Product.objects.get(pk=res.data["id"]).status, "pending")
        product = self.create_via_api()
        self.v.patch(f"/products/{product.slug}/", {"status": "approved"}, format="json")
        product.refresh_from_db()
        self.assertEqual(product.status, "pending")

    def test_admin_approve_then_reject(self):
        product = self.create_via_api()
        pending = items(self.adm.get("/admin-api/products/?status=pending").data)
        self.assertEqual([p["id"] for p in pending], [product.id])

        res = self.adm.post(f"/admin-api/products/{product.id}/approve/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["status"], "approved")
        self.assertIn("Fresh Tee", self.public_names())

        res = self.adm.post(
            f"/admin-api/products/{product.id}/reject/", {"reason": "ছবি অস্পষ্ট"}, format="json")
        self.assertEqual(res.data["status"], "rejected")
        self.assertNotIn("Fresh Tee", self.public_names())

    def test_only_admin_can_use_product_approval_endpoints(self):
        product = self.create_via_api()
        for name, client in (("owner", self.v), ("other vendor", self.o), ("customer", self.c)):
            for method, url in (
                ("get", "/admin-api/products/"),
                ("get", f"/admin-api/products/{product.id}/"),
                ("post", f"/admin-api/products/{product.id}/approve/"),
                ("post", f"/admin-api/products/{product.id}/reject/"),
            ):
                self.assertEqual(getattr(client, method)(url).status_code, 403, f"{name} {url}")
        self.assertEqual(self.anon.post(f"/admin-api/products/{product.id}/approve/").status_code, 401)
        product.refresh_from_db()
        self.assertEqual(product.status, "pending")

    def test_setting_off_keeps_old_behaviour(self):
        with override_settings(PRODUCT_APPROVAL_REQUIRED=False):
            product = self.create_via_api()
        self.assertEqual(product.status, "approved")


class ReviewApprovalTests(ApprovalBase):
    def setUp(self):
        super().setUp()
        self.product = Product.objects.create(
            store=self.store, name="Live", category=self.category,
            description="d", price=10, stock=5)
        self.review = Review.objects.create(
            user=self.customer, product=self.product, rating=4, comment="nice")

    def public_ids(self):
        return [r["id"] for r in items(self.anon.get("/reviews/").data)]

    def test_new_review_is_pending_and_hidden(self):
        other = User.objects.create_user("n@x.com", "pw12345678", name="n", user_name="n")
        res = client_for(other).post(
            "/reviews/", {"product": self.product.id, "rating": 5, "comment": "x"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["status"], "pending")
        self.assertNotIn(res.data["id"], self.public_ids())

    def test_admin_approve_and_reject(self):
        self.assertNotIn(self.review.id, self.public_ids())
        res = self.adm.post(f"/admin-api/reviews/{self.review.id}/approve/")
        self.assertEqual(res.data["status"], "approved")
        self.assertIn(self.review.id, self.public_ids())
        res = self.adm.post(f"/admin-api/reviews/{self.review.id}/reject/")
        self.assertEqual(res.data["status"], "rejected")
        self.assertNotIn(self.review.id, self.public_ids())

    def test_admin_can_filter_pending(self):
        ids = [r["id"] for r in items(self.adm.get("/admin-api/reviews/?status=pending").data)]
        self.assertEqual(ids, [self.review.id])

    def test_author_vendor_customer_cannot_moderate(self):
        for client in (self.c, self.v, self.o):
            self.assertEqual(client.get("/admin-api/reviews/").status_code, 403)
            self.assertEqual(client.post(f"/admin-api/reviews/{self.review.id}/approve/").status_code, 403)
        self.c.patch(f"/reviews/{self.review.id}/", {"status": "approved"}, format="json")
        self.review.refresh_from_db()
        self.assertEqual(self.review.status, "pending")

    def test_editing_approved_review_returns_it_to_pending(self):
        self.adm.post(f"/admin-api/reviews/{self.review.id}/approve/")
        res = self.c.patch(f"/reviews/{self.review.id}/", {"comment": "changed"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.review.refresh_from_db()
        self.assertEqual(self.review.status, "pending")


class RejectionReasonTests(ApprovalBase):
    def reject(self, product, body=None):
        return self.adm.post(f"/admin-api/products/{product.id}/reject/", body or {}, format="json")

    def test_reject_requires_a_reason_and_changes_nothing_without_it(self):
        product = self.create_via_api()
        for body in ({}, {"reason": ""}, {"reason": "   "}, {"reason": "x" * 1001}):
            res = self.reject(product, body)
            self.assertEqual(res.status_code, 400, body)
            self.assertIn("reason", res.data)
        product.refresh_from_db()
        self.assertEqual((product.status, product.rejection_reason), ("pending", ""))

    def test_reason_is_saved_and_owner_sees_it_but_not_other_people(self):
        product = self.create_via_api()
        res = self.reject(product, {"reason": "  ছবি অস্পষ্ট  "})
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["rejection_reason"], "ছবি অস্পষ্ট")  # ছাঁটা
        product.refresh_from_db()
        self.assertEqual(product.rejection_reason, "ছবি অস্পষ্ট")
        mine = self.v.get(f"/products/{product.slug}/")
        self.assertEqual(mine.data["status"], "rejected")
        self.assertEqual(mine.data["rejection_reason"], "ছবি অস্পষ্ট")
        # rejected পণ্য অন্য কেউ দেখেই না, তাই কারণও না
        for client in (self.o, self.c, self.anon):
            self.assertEqual(client.get(f"/products/{product.slug}/").status_code, 404)

    def test_vendor_cannot_write_the_reason(self):
        product = self.create_via_api()
        self.v.patch(f"/products/{product.slug}/", {"rejection_reason": "forged"}, format="json")
        product.refresh_from_db()
        self.assertEqual(product.rejection_reason, "")

    def test_approve_clears_the_old_reason(self):
        product = self.create_via_api()
        self.reject(product, {"reason": "ভুল"})
        res = self.adm.post(f"/admin-api/products/{product.id}/approve/")
        self.assertEqual(res.data["status"], "approved")
        self.assertEqual(res.data["rejection_reason"], "")

    def test_reject_is_admin_only(self):
        product = self.create_via_api()
        for client in (self.v, self.o, self.c):
            res = client.post(f"/admin-api/products/{product.id}/reject/", {"reason": "x"}, format="json")
            self.assertEqual(res.status_code, 403)
        self.assertEqual(self.anon.post(
            f"/admin-api/products/{product.id}/reject/", {"reason": "x"}, format="json").status_code, 401)
        product.refresh_from_db()
        self.assertEqual((product.status, product.rejection_reason), ("pending", ""))


@override_settings(STORAGES=MEMORY_STORAGE)
class ReReviewOnEditTests(ApprovalBase):
    """requirements §5: approved পণ্যে Title, Category, Description বা Image বদলালে আবার pending;
    Stock ও সাধারণ দাম বদলে না; দাম ৫০%-এর বেশি লাফালে Admin Alert"""

    def setUp(self):
        super().setUp()
        self.product = self.create_via_api()
        self.adm.post(f"/admin-api/products/{self.product.id}/approve/")
        self.url = f"/products/{self.product.slug}/"
        self.assertIn("Fresh Tee", self.public_names())

    def status(self):
        self.product.refresh_from_db()
        return self.product.status

    def reset(self):
        Product.objects.filter(pk=self.product.pk).update(status="approved")

    def edit(self, **body):
        res = self.v.patch(self.url, body, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        return res

    def test_title_category_description_changes_send_it_back_to_pending(self):
        other_category = Category.objects.create(name="Other")
        for change in ({"name": "Renamed Tee"}, {"description": "new text"}, {"category_id": other_category.id}):
            self.reset()
            res = self.edit(**change)
            self.assertEqual(res.data["status"], "pending", change)  # response-ও নতুন status দেখায়
            self.assertEqual(self.status(), "pending", change)

    def test_pending_product_disappears_from_public_and_cannot_be_bought(self):
        self.edit(name="Renamed Tee")
        self.assertNotIn("Renamed Tee", self.public_names())
        res = self.c.post("/cart/items/", {"product": self.product.id, "quantity": 1}, format="json")
        self.assertEqual(res.status_code, 400)
        own = [p["name"] for p in items(self.v.get("/products/").data)]
        self.assertIn("Renamed Tee", own)  # ভেন্ডর নিজেরটা দেখে

    def test_stock_and_ordinary_price_changes_keep_it_approved(self):
        for change in ({"stock": 99}, {"price": "55.00"}, {"price": "40.00"},  # ±২০%
                       {"weight": "1.50"}, {"sku": "MY-SKU-1"}, {"brand": "Acme"},
                       {"has_discount": True, "discount_percentage": "10.00"},
                       {"mix_design_available": True}, {"is_active": True}):
            self.edit(**change)
            self.assertEqual(self.status(), "approved", change)
        self.assertIn("Fresh Tee", self.public_names())

    def test_saving_identical_values_does_not_requeue(self):
        self.edit(name="Fresh Tee", description="d", price="50.00")
        self.assertEqual(self.status(), "approved")

    def test_put_requeues_only_when_a_moderated_field_really_changes(self):
        body = {"name": "Fresh Tee", "category_id": self.category.id,
                "description": "d", "price": "51.00", "stock": 7}
        self.assertEqual(self.v.put(self.url, body, format="json").status_code, 200)
        self.assertEqual(self.status(), "approved")
        self.assertEqual(self.v.put(self.url, {**body, "name": "New Name"}, format="json").status_code, 200)
        self.assertEqual(self.status(), "pending")

    def test_price_jump_over_half_raises_an_admin_alert_but_stays_approved(self):
        from auditlog.models import AuditLog
        self.edit(price="74.00")   # +৪৮%
        self.assertFalse(AuditLog.objects.filter(action="product.price_alert").exists())
        self.edit(price="30.00")   # −৫৯.৫%
        row = AuditLog.objects.get(action="product.price_alert")
        self.assertEqual((row.before["price"], row.after["price"]), ("74.00", "30.00"))
        self.assertEqual((row.target_type, row.target_id, row.actor_role), ("product", str(self.product.id), "vendor"))
        self.assertEqual(self.status(), "approved")  # alert মানে আটকানো না

    def test_attribute_changes_do_not_requeue_an_approved_product(self):
        self.edit(attributes_input=[{"name": "Material", "value": "Cotton"}])
        self.assertEqual(self.status(), "approved")

    def test_editing_a_rejected_product_resubmits_it_and_clears_the_reason(self):
        self.adm.post(f"/admin-api/products/{self.product.id}/reject/", {"reason": "ভুল তথ্য"}, format="json")
        self.assertEqual(self.status(), "rejected")
        res = self.edit(description="fixed")
        self.assertEqual((res.data["status"], res.data["rejection_reason"]), ("pending", ""))

    def test_rejected_product_resubmits_when_the_fix_is_price_brand_or_attributes(self):
        for change in ({"price": "60.00"}, {"brand": "Acme"},
                       {"attributes_input": [{"name": "Material", "value": "Wool"}]}):
            Product.objects.filter(pk=self.product.pk).update(status="rejected", rejection_reason="ভুল")
            self.edit(**change)
            self.assertEqual(self.status(), "pending", change)

    def test_rejected_product_stays_rejected_if_only_stock_changes(self):
        self.adm.post(f"/admin-api/products/{self.product.id}/reject/", {"reason": "ভুল"}, format="json")
        self.edit(stock=3)
        self.assertEqual(self.status(), "rejected")

    def test_image_changes_requeue(self):
        from .models import ProductImage
        image = ProductImage.objects.create(product=self.product, image="products/images/a.jpg")

        res = self.v.post("/product-images/", {"product": self.product.id, "image": png()}, format="multipart")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(self.status(), "pending")

        self.reset()  # শুধু primary বদল: ছবি একই, review লাগে না
        res = self.v.patch(f"/product-images/{image.pk}/", {"is_primary": True}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(self.status(), "approved")

        res = self.v.patch(f"/product-images/{image.pk}/", {"image": png("new.png")}, format="multipart")
        self.assertEqual(res.status_code, 200, res.data)  # ছবি বদল
        self.assertEqual(self.status(), "pending")

        self.reset()
        self.assertEqual(self.v.delete(f"/product-images/{image.pk}/").status_code, 204)
        self.assertEqual(self.status(), "pending")

        self.reset()
        res = self.v.post(f"{self.url}bulk-images/", {"images": [png("b.png")]}, format="multipart")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(self.status(), "pending")

    def test_attribute_rows_requeue_only_rejected_products(self):
        from .models import ProductAttribute
        res = self.v.post("/product-attributes/", {"product": self.product.id, "name": "Color", "value": "Red"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(self.status(), "approved")
        attribute = ProductAttribute.objects.get(pk=res.data["id"])
        Product.objects.filter(pk=self.product.pk).update(status="rejected", rejection_reason="ভুল")
        self.v.patch(f"/product-attributes/{attribute.pk}/", {"value": "Blue"}, format="json")
        self.assertEqual(self.status(), "pending")

    def test_moving_an_image_between_own_products_requeues_both(self):
        from .models import ProductImage
        second = Product.objects.create(
            store=self.store, name="Second", category=self.category,
            description="d", price=10, stock=1, status="approved")
        image = ProductImage.objects.create(product=self.product, image="products/images/a.jpg")
        res = self.v.patch(f"/product-images/{image.pk}/", {"product": second.id}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        second.refresh_from_db()
        self.assertEqual((self.status(), second.status), ("pending", "pending"))

    def test_size_and_variant_changes_do_not_requeue(self):
        res = self.v.post("/product-sizes/", {"product": self.product.id, "size": "M", "value": "40"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        res = self.v.post("/product-variants/", {
            "product": self.product.id, "options": {"Color": "Red"}, "stock": 3}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(self.status(), "approved")

    def test_setting_off_never_requeues(self):
        with override_settings(PRODUCT_APPROVAL_REQUIRED=False):
            self.edit(name="Renamed Tee")
        self.assertEqual(self.status(), "approved")

    def test_other_vendor_cannot_trigger_or_see_a_requeue(self):
        res = self.o.patch(self.url, {"name": "Hacked"}, format="json")
        self.assertEqual(res.status_code, 404)
        self.assertEqual(self.status(), "approved")
