from datetime import timedelta

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from orders.models import Order
from products.models import Category, Product, ProductSize, ProductVariant
from reviews.models import Review
from users.models import User
from vendors.models import Store


def client_for(user=None):
    client = APIClient()
    if user:
        token = RefreshToken.for_user(user).access_token
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


@override_settings(PRODUCT_APPROVAL_REQUIRED=False)
class Base(TestCase):
    def setUp(self):
        cache.clear()
        mk = lambda e, n: User.objects.create_user(e, "pw12345678", name=n, user_name=n)
        self.vendor, self.other, self.buyer = mk("v@x.com", "v"), mk("o@x.com", "o"), mk("b@x.com", "b")
        self.store = Store.objects.create(user=self.vendor, business_name="TechNest", address="a", status="approved")
        Store.objects.create(user=self.other, business_name="Other", address="a", status="approved")
        self.electronics = Category.objects.create(name="Electronics")
        self.phones = Category.objects.create(name="Smartphones", parent=self.electronics)
        self.v, self.o, self.b, self.anon = (
            client_for(self.vendor), client_for(self.other), client_for(self.buyer), client_for(),
        )

    def phone_payload(self, **extra):
        data = {
            "name": "Nova X12", "category_id": self.phones.id, "brand": "TechNest",
            "description": "d", "price": "40000", "stock": 0,
            "variants_input": [
                {"options": {"Color": "Black", "Storage": "128GB"}, "stock": 5},
                {"options": {"Color": "Black", "Storage": "256GB"}, "stock": 3, "price": "45000"},
                {"options": {"Color": "Blue", "Storage": "128GB"}, "stock": 0},
            ],
        }
        data.update(extra)
        return data

    def make_phone(self, **extra):
        res = self.v.post("/products/", self.phone_payload(**extra), format="json")
        self.assertEqual(res.status_code, 201, res.data)
        return Product.objects.get(pk=res.data["id"])

    def variant(self, product, color, storage):
        return ProductVariant.objects.get(product=product, options_key=f"|color={color.lower()}|storage={storage.lower()}|")


class VariantCreateTests(Base):
    def test_create_with_variants(self):
        res = self.v.post("/products/", self.phone_payload(), format="json")
        self.assertEqual(res.status_code, 201, res.data)
        d = res.data
        self.assertTrue(d["has_variants"])
        self.assertEqual(len(d["variants"]), 3)
        self.assertEqual(d["available_stock"], 8)
        self.assertTrue(d["in_stock"])
        self.assertEqual(d["min_final_price"], "40000.00")
        self.assertEqual(d["max_final_price"], "45000.00")
        self.assertEqual(d["option_groups"], [
            {"name": "Color", "values": ["Black", "Blue"]},
            {"name": "Storage", "values": ["128GB", "256GB"]},
        ])
        skus = [v["sku"] for v in d["variants"]]
        self.assertEqual(len(set(skus)), 3)
        self.assertTrue(all(s.startswith(d["sku"]) for s in skus))
        self.assertTrue(d["sku"].startswith("SK-"))

    def test_discount_applies_to_variant_price(self):
        res = self.v.post("/products/", self.phone_payload(has_discount=True, discount_percentage="10"), format="json")
        prices = {v["options"]["Storage"]: v["final_price"] for v in res.data["variants"] if v["options"]["Color"] == "Black"}
        self.assertEqual(prices, {"128GB": "36000.00", "256GB": "40500.00"})

    def test_duplicate_combination_rejected_case_insensitive(self):
        p = self.phone_payload()
        p["variants_input"].append({"options": {"storage": "128gb", "COLOR": " black "}, "stock": 1})
        self.assertEqual(self.v.post("/products/", p, format="json").status_code, 400)

    def test_inconsistent_option_names_rejected(self):
        p = self.phone_payload()
        p["variants_input"].append({"options": {"Color": "Red"}, "stock": 1})
        self.assertEqual(self.v.post("/products/", p, format="json").status_code, 400)

    def test_bad_options_rejected(self):
        for bad in [{}, {"Color": ""}, {"": "x"}, {"Color": ["a"]}, {"A|B": "x"}, "text"]:
            p = self.phone_payload(variants_input=[{"options": bad, "stock": 1}])
            self.assertEqual(self.v.post("/products/", p, format="json").status_code, 400, bad)

    def test_duplicate_sku_rejected(self):
        self.make_phone()
        p = self.phone_payload(name="Other phone")
        p["variants_input"] = [{"sku": ProductVariant.objects.first().sku, "options": {"Color": "Red"}, "stock": 1}]
        self.assertEqual(self.v.post("/products/", p, format="json").status_code, 400)

    def test_failed_variant_rolls_back_product(self):
        p = self.phone_payload()
        p["variants_input"].append({"options": {"Color": "Red"}, "stock": 1})
        self.v.post("/products/", p, format="json")
        self.assertEqual(Product.objects.count(), 0)

    def test_product_without_variants_unchanged(self):
        res = self.v.post("/products/", {"name": "Mug", "category_id": self.electronics.id,
                                         "description": "d", "price": "100", "stock": 7}, format="json")
        self.assertEqual(res.status_code, 201)
        self.assertFalse(res.data["has_variants"])
        self.assertEqual(res.data["available_stock"], 7)
        self.assertEqual(res.data["variants"], [])


class VariantSyncTests(Base):
    def test_update_syncs_by_options(self):
        product = self.make_phone()
        keep = self.variant(product, "Black", "128GB")
        res = self.v.patch(f"/products/{product.slug}/", {"variants_input": [
            {"options": {"Color": "Black", "Storage": "128GB"}, "stock": 99},
            {"options": {"Color": "Red", "Storage": "128GB"}, "stock": 4},
        ]}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        keep.refresh_from_db()
        self.assertEqual(keep.stock, 99)  # একই variant আপডেট হয়েছে, নতুন তৈরি হয়নি
        self.assertEqual(product.variants.count(), 2)
        self.assertEqual(res.data["available_stock"], 103)

    def test_omitting_variants_keeps_them(self):
        product = self.make_phone()
        self.v.patch(f"/products/{product.slug}/", {"brand": "X"}, format="json")
        self.assertEqual(product.variants.count(), 3)

    def test_removed_variant_with_orders_is_deactivated(self):
        product = self.make_phone()
        sold = self.variant(product, "Black", "128GB")
        self.b.post("/cart/items/", {"product": product.id, "variant": sold.id, "quantity": 1}, format="json")
        self.b.post("/orders/", {"full_name": "a", "phone": "01712345678", "address": "d", "district": "Dhaka"}, format="json")
        self.v.patch(f"/products/{product.slug}/", {"variants_input": [
            {"options": {"Color": "Blue", "Storage": "128GB"}, "stock": 2}]}, format="json")
        sold.refresh_from_db()
        self.assertFalse(sold.is_active)
        self.assertEqual(product.variants.filter(is_active=True).count(), 1)
        self.assertFalse(ProductVariant.objects.filter(product=product, options_key__contains="256gb").exists())

    def test_inactive_variants_hidden_from_public_not_from_owner(self):
        product = self.make_phone()
        self.variant(product, "Blue", "128GB")
        ProductVariant.objects.filter(product=product, options_key__contains="blue").update(is_active=False)
        public = self.anon.get(f"/products/{product.slug}/").data
        owner = self.v.get(f"/products/{product.slug}/").data
        self.assertEqual(len(public["variants"]), 2)
        self.assertEqual(len(owner["variants"]), 3)
        self.assertNotIn("Blue", public["option_groups"][0]["values"])


class VariantCrudTests(Base):
    def setUp(self):
        super().setUp()
        self.product = self.make_phone()

    def test_add_and_update_single_variant(self):
        res = self.v.post("/product-variants/", {"product": self.product.id,
            "options": {"Color": "Red", "Storage": "128GB"}, "stock": 6, "price": "41000"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["label"], "Color: Red / Storage: 128GB")
        res = self.v.patch(f"/product-variants/{res.data['id']}/", {"stock": 1}, format="json")
        self.assertEqual(res.data["stock"], 1)

    def test_duplicate_and_mismatched_names_rejected(self):
        base = {"product": self.product.id, "stock": 1}
        dup = self.v.post("/product-variants/", {**base, "options": {"storage": "128gb", "color": "black"}}, format="json")
        bad = self.v.post("/product-variants/", {**base, "options": {"Size": "M"}}, format="json")
        self.assertEqual((dup.status_code, bad.status_code), (400, 400))

    def test_other_vendor_forbidden(self):
        res = self.o.post("/product-variants/", {"product": self.product.id,
            "options": {"Color": "Red", "Storage": "128GB"}, "stock": 1}, format="json")
        self.assertEqual(res.status_code, 404)  # অন্যের পণ্য: নীতি অনুযায়ী 404
        variant_id = self.variant(self.product, "Black", "128GB").id
        self.assertEqual(self.o.patch(f"/product-variants/{variant_id}/", {"stock": 0}, format="json").status_code, 404)

    def test_cannot_move_variant_to_another_product(self):
        mine = Product.objects.create(store=self.store, name="Z", category=self.phones, description="d", price=1)
        vid = self.variant(self.product, "Black", "128GB").id
        res = self.v.patch(f"/product-variants/{vid}/", {"product": mine.id}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_delete_unsold_removes_sold_deactivates(self):
        sold = self.variant(self.product, "Black", "128GB")
        self.b.post("/cart/items/", {"product": self.product.id, "variant": sold.id}, format="json")
        self.b.post("/orders/", {"full_name": "a", "phone": "01712345678", "address": "d", "district": "Dhaka"}, format="json")
        unsold = self.variant(self.product, "Blue", "128GB")
        self.assertEqual(self.v.delete(f"/product-variants/{unsold.id}/").status_code, 204)
        self.assertEqual(self.v.delete(f"/product-variants/{sold.id}/").status_code, 204)
        self.assertFalse(ProductVariant.objects.filter(pk=unsold.pk).exists())
        sold.refresh_from_db()
        self.assertFalse(sold.is_active)

    def test_attribute_suggestions_include_option_names(self):
        self.assertIn("Storage", self.anon.get("/attribute-suggestions/").data)


class CartAndOrderTests(Base):
    def setUp(self):
        super().setUp()
        self.product = self.make_phone()
        self.black128 = self.variant(self.product, "Black", "128GB")
        self.black256 = self.variant(self.product, "Black", "256GB")

    def add(self, **body):
        return self.b.post("/cart/items/", {"product": self.product.id, **body}, format="json")

    def order(self):
        return self.b.post("/orders/", {"full_name": "a", "phone": "01712345678", "address": "d", "district": "Dhaka"}, format="json")

    def test_variant_required(self):
        res = self.add(quantity=1)
        self.assertEqual(res.status_code, 400)
        self.assertIn("variant", res.data)

    def test_variant_of_other_product_rejected(self):
        other = Product.objects.create(store=self.store, name="Z", category=self.phones, description="d", price=1, stock=5)
        foreign = ProductVariant.objects.create(product=other, options={"Color": "Red", "Storage": "1"}, stock=5)
        self.assertEqual(self.add(variant=foreign.id).status_code, 400)

    def test_inactive_variant_rejected(self):
        ProductVariant.objects.filter(pk=self.black128.pk).update(is_active=False)
        self.assertEqual(self.add(variant=self.black128.id).status_code, 400)

    def test_stock_limit_per_variant_and_merging(self):
        self.assertEqual(self.add(variant=self.black256.id, quantity=3).status_code, 201)
        self.assertEqual(self.add(variant=self.black256.id, quantity=1).status_code, 400)  # মোট ৪ > ৩
        self.assertEqual(self.add(variant=self.black128.id, quantity=5).status_code, 201)
        res = self.b.get("/cart/")
        self.assertEqual(len(res.data["items"]), 2)

    def test_cart_uses_variant_price(self):
        self.add(variant=self.black256.id, quantity=2)
        item = self.b.get("/cart/").data["items"][0]
        self.assertEqual(item["unit_price"], "45000.00")
        self.assertEqual(item["subtotal"], "90000.00")
        self.assertEqual(item["variant_label"], "Color: Black / Storage: 256GB")
        self.assertEqual(len(item["available_variants"]), 3)

    def test_cannot_change_variant_on_update(self):
        item = self.add(variant=self.black128.id).data
        res = self.b.patch(f"/cart/items/{item['id']}/", {"variant": self.black256.id}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_order_deducts_variant_stock_and_snapshots(self):
        self.add(variant=self.black256.id, quantity=2)
        res = self.order()
        self.assertEqual(res.status_code, 201, res.data)
        item = res.data["vendor_orders"][0]["items"][0]
        self.assertEqual(item["sku"], self.black256.sku)
        self.assertEqual(item["variant_label"], "Color: Black / Storage: 256GB")
        self.assertEqual(item["options"], {"Color": "Black", "Storage": "256GB"})
        self.assertEqual(item["price"], "45000.00")
        self.black256.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(self.black256.stock, 1)
        self.assertEqual(self.product.stock, 0)  # প্রোডাক্টের নিজের stock ছোঁয়া হয়নি
        self.assertEqual(res.data["total_amount"], "90080.00")  # ৯০০০০ + ৳80 ডেলিভারি

    def test_order_fails_when_stock_gone_and_rolls_back(self):
        self.add(variant=self.black256.id, quantity=3)
        ProductVariant.objects.filter(pk=self.black256.pk).update(stock=1)
        res = self.order()
        self.assertEqual(res.status_code, 400)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(self.b.get("/cart/").data["items"][0]["quantity"], 3)

    def test_cancel_restores_variant_stock(self):
        self.add(variant=self.black256.id, quantity=2)
        order_id = self.order().data["id"]
        self.assertEqual(self.b.post(f"/orders/{order_id}/cancel/").status_code, 200)
        self.black256.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(self.black256.stock, 3)
        self.assertEqual(self.product.stock, 0)

    def test_legacy_size_and_plain_products_still_work(self):
        plain = Product.objects.create(store=self.store, name="Mug", category=self.electronics, description="d", price=100, stock=4)
        shirt = Product.objects.create(store=self.store, name="Tee", category=self.electronics, description="d", price=200, stock=4)
        size = ProductSize.objects.create(product=shirt, size="M", value="40")
        self.assertEqual(self.b.post("/cart/items/", {"product": plain.id, "quantity": 2}, format="json").status_code, 201)
        self.assertEqual(self.b.post("/cart/items/", {"product": shirt.id}, format="json").status_code, 400)
        self.assertEqual(self.b.post("/cart/items/", {"product": shirt.id, "size": size.id}, format="json").status_code, 201)
        self.assertEqual(self.order().status_code, 201)
        plain.refresh_from_db(); shirt.refresh_from_db()
        self.assertEqual((plain.stock, shirt.stock), (2, 3))

    def test_wishlist_in_stock_uses_variant_stock(self):
        res = self.b.post("/wishlist/", {"product": self.product.id}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertTrue(res.data["in_stock"])
        ProductVariant.objects.filter(product=self.product).update(stock=0)
        self.assertFalse(self.b.get("/wishlist/").data["results"][0]["in_stock"])


class CatalogTests(Base):
    def setUp(self):
        super().setUp()
        self.phone = self.make_phone()
        self.mug = Product.objects.create(
            store=self.store, name="Steel Mug", brand="HomeCraft", category=self.electronics,
            description="keeps coffee hot", price=500, stock=0)
        self.tee = Product.objects.create(
            store=self.store, name="Cotton Tee", brand="Taant", category=self.electronics,
            description="d", price=700, stock=9, has_discount=True, discount_percentage=20,
            discount_expired_at=timezone.now() + timedelta(hours=5))

    def names(self, url):
        data = self.anon.get(url).data
        data = data["results"] if isinstance(data, dict) else data
        return [p["name"] for p in data]

    def test_search_category_brand(self):
        self.assertEqual(self.names("/products/?search=coffee"), ["Steel Mug"])
        self.assertEqual(self.names("/products/?search=" + self.phone.sku), ["Nova X12"])
        self.assertEqual(self.names(f"/products/?search={ProductVariant.objects.first().sku}"), ["Nova X12"])
        self.assertEqual(self.names("/products/?category=smartphones"), ["Nova X12"])
        self.assertEqual(len(self.names("/products/?category=electronics")), 3)  # সন্তান category সহ
        self.assertEqual(self.names("/products/?brand=taant,homecraft").__len__(), 2)

    def test_price_stock_discount_filters(self):
        self.assertEqual(self.names("/products/?min_price=600&max_price=800"), ["Cotton Tee"])
        self.assertCountEqual(self.names("/products/?in_stock=true"), ["Nova X12", "Cotton Tee"])
        self.assertEqual(self.names("/products/?discount=true"), ["Cotton Tee"])

    def test_option_filter_matches_same_variant(self):
        self.assertEqual(self.names("/products/?option=Color:Black&option=Storage:256GB"), ["Nova X12"])
        self.assertEqual(self.names("/products/?option=Color:Blue&option=Storage:256GB"), [])
        self.assertEqual(self.names("/products/?option=color:black"), ["Nova X12"])

    def test_sorting(self):
        self.assertEqual(self.names("/products/?sort=price-asc"), ["Steel Mug", "Cotton Tee", "Nova X12"])
        self.assertEqual(self.names("/products/?sort=price-desc")[0], "Nova X12")
        self.assertEqual(self.names("/products/")[0], "Cotton Tee")  # নতুনটা আগে

    def test_pagination_is_opt_in(self):
        self.assertIsInstance(self.anon.get("/products/").data, list)
        paged = self.anon.get("/products/?page=1&page_size=2").data
        self.assertEqual((paged["count"], len(paged["results"])), (3, 2))

    def test_flash_sale_new_arrivals(self):
        self.assertEqual(self.names("/products/flash-sale/"), ["Cotton Tee"])
        Product.objects.filter(pk=self.tee.pk).update(discount_expired_at=timezone.now() - timedelta(minutes=1))
        self.assertEqual(self.names("/products/flash-sale/"), [])
        Product.objects.filter(pk=self.mug.pk).update(created_at=timezone.now() - timedelta(days=90))
        self.assertNotIn("Steel Mug", self.names("/products/new-arrivals/"))
        self.assertIn("Cotton Tee", self.names("/products/new-arrivals/"))

    def test_sold_count_best_sellers_exclude_cancelled(self):
        self.assertEqual(self.b.post("/cart/items/", {"product": self.mug.id}, format="json").status_code, 400)  # stock ০
        self.b.post("/cart/items/", {"product": self.tee.id, "quantity": 4}, format="json")
        res = self.b.post("/orders/", {"full_name": "a", "phone": "01712345678", "address": "d", "district": "Dhaka"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(self.names("/products/best-sellers/"), ["Cotton Tee"])
        self.assertEqual(self.anon.get(f"/products/{self.tee.slug}/").data["sold_count"], 4)
        self.b.post(f"/orders/{Order.objects.get().id}/cancel/")
        self.assertEqual(self.anon.get(f"/products/{self.tee.slug}/").data["sold_count"], 0)
        self.assertEqual(self.names("/products/best-sellers/"), [])

    def test_rating_summary_and_annotations(self):
        for i, (email, stars, status) in enumerate([("a@x.com", 5, "approved"), ("c@x.com", 4, "approved"), ("d@x.com", 1, "pending")]):
            user = User.objects.create_user(email, "pw12345678", name=f"u{i}", user_name=f"u{i}")
            Review.objects.create(user=user, product=self.tee, rating=stars, status=status)
        summary = self.anon.get(f"/products/{self.tee.slug}/rating-summary/").data
        self.assertEqual(summary, {"average": 4.5, "count": 2, "breakdown": {"5": 1, "4": 1, "3": 0, "2": 0, "1": 0}})
        detail = self.anon.get(f"/products/{self.tee.slug}/").data
        self.assertEqual((detail["rating_average"], detail["rating_count"]), (4.5, 2))
        self.assertEqual(self.names("/products/?sort=rating")[0], "Cotton Tee")
        self.assertIsNone(self.anon.get(f"/products/{self.mug.slug}/").data["rating_average"])

    def test_facets(self):
        data = self.anon.get("/products/facets/").data
        self.assertEqual(data["brands"], ["HomeCraft", "Taant", "TechNest"])
        self.assertEqual(data["options"][0]["name"], "Color")
        self.assertEqual(data["price"], {"min": "500.00", "max": "40000.00"})

    def test_category_product_count(self):
        cats = {c["slug"]: c["product_count"] for c in self.anon.get("/categories/").data}
        self.assertEqual(cats["electronics"], 3)  # নিজের ২ + সন্তানের ১
        self.assertEqual(cats["smartphones"], 1)

    def test_unapproved_hidden_from_collections(self):
        Product.objects.filter(pk=self.tee.pk).update(status="draft")
        self.assertNotIn("Cotton Tee", self.names("/products/flash-sale/"))
        self.assertNotIn("Cotton Tee", self.names("/products/"))
