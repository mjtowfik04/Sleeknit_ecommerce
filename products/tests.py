from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from users.models import User
from vendors.models import Store
from .models import Category, Product


@override_settings(PRODUCT_APPROVAL_REQUIRED=False)
class SlugUrlTests(TestCase):
    def setUp(self):
        user = User.objects.create_user("v@x.com", "pw12345678", name="v", user_name="v")
        self.store = Store.objects.create(user=user, business_name="S", address="a", status="approved")
        self.category = Category.objects.create(name="Men Shirt")

    def make(self, name):
        return Product.objects.create(
            store=self.store, category=self.category,
            name=name, description="d", price=100,
        )

    def test_slug_from_name_and_category(self):
        self.assertEqual(self.make("Blue Polo").slug, "blue-polo-men-shirt")
        self.assertEqual(self.make("Blue Polo").slug, "blue-polo-men-shirt-2")

    def test_urls_use_slug_not_id(self):
        product = self.make("Blue Polo")
        client = APIClient()
        self.assertEqual(client.get(f"/products/{product.slug}/").status_code, 200)
        self.assertEqual(client.get(f"/products/{product.pk}/").status_code, 404)
        self.assertEqual(client.get("/categories/men-shirt/").status_code, 200)


from rest_framework_simplejwt.tokens import RefreshToken

from .models import ProductAttribute


@override_settings(PRODUCT_APPROVAL_REQUIRED=False)
class ProductAttributeTests(TestCase):
    def setUp(self):
        self.vendor = User.objects.create_user("v2@x.com", "pw12345678", name="v2", user_name="v2")
        self.other = User.objects.create_user("o@x.com", "pw12345678", name="o", user_name="o")
        self.store = Store.objects.create(user=self.vendor, business_name="S", address="a", status="approved")
        Store.objects.create(user=self.other, business_name="O", address="a", status="approved")
        self.category = Category.objects.create(name="Shirt")
        self.product = Product.objects.create(
            store=self.store, category=self.category,
            name="Tee", description="d", price=100,
        )
        self.v = self.client_for(self.vendor)
        self.o = self.client_for(self.other)

    def client_for(self, user):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(user).access_token}")
        return client

    def test_create_product_with_custom_attributes(self):
        res = self.v.post("/products/", {
            "name": "Phone", "category_id": self.category.id,
            "description": "d", "price": "500", "stock": 3,
            "attributes_input": [
                {"name": "Storage", "value": "128GB"},
                {"name": "Color", "value": "Black"},
                {"name": "Color", "value": "Blue"},
                {"name": "Warranty", "value": "1 year"},
            ],
        }, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        names = [(a["name"], a["value"]) for a in res.data["attributes"]]
        self.assertIn(("Warranty", "1 year"), names)
        self.assertEqual(len(names), 4)

    def test_update_replaces_only_when_sent(self):
        ProductAttribute.objects.create(product=self.product, name="Color", value="Red")
        self.v.patch(f"/products/{self.product.slug}/", {"stock": 5}, format="json")
        self.assertEqual(self.product.attributes.count(), 1)
        self.v.patch(f"/products/{self.product.slug}/",
                     {"attributes_input": [{"name": "Material", "value": "Cotton"}]}, format="json")
        self.assertEqual(
            list(self.product.attributes.values_list("name", "value")), [("Material", "Cotton")]
        )

    def test_duplicate_case_insensitive_rejected(self):
        body = {"product": self.product.id, "name": "Color", "value": "Red"}
        self.assertEqual(self.v.post("/product-attributes/", body, format="json").status_code, 201)
        body["name"], body["value"] = " color ", "RED"
        self.assertEqual(self.v.post("/product-attributes/", body, format="json").status_code, 400)

    def test_duplicate_in_nested_input_rejected(self):
        res = self.v.post("/products/", {
            "name": "X", "category_id": self.category.id, "description": "d", "price": "1",
            "attributes_input": [{"name": "Size", "value": "M"}, {"name": "size", "value": "m"}],
        }, format="json")
        self.assertEqual(res.status_code, 400)

    def test_other_vendor_cannot_add(self):
        res = self.o.post("/product-attributes/",
                          {"product": self.product.id, "name": "Color", "value": "Red"}, format="json")
        self.assertEqual(res.status_code, 404)  # অন্যের পণ্য: নীতি অনুযায়ী 404

    def test_blank_rejected(self):
        res = self.v.post("/product-attributes/",
                          {"product": self.product.id, "name": "  ", "value": "x"}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_suggestions_include_defaults_and_custom(self):
        ProductAttribute.objects.create(product=self.product, name="Warranty", value="1y")
        res = APIClient().get("/attribute-suggestions/")
        self.assertEqual(res.status_code, 200)
        for n in ["Size", "Color", "Material", "Storage", "Weight", "Warranty"]:
            self.assertIn(n, res.data)
