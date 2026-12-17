from django.test import TestCase
from rest_framework.test import APIClient

from users.models import User
from vendors.models import Store
from .models import Category, Product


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
