from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from users.models import User
from .models import Store


def client_for(user=None):
    client = APIClient()
    if user:
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(user).access_token}")
    return client


def mk(email, **extra):
    return User.objects.create_user(email, "pw12345678", name=email, user_name=email.split("@")[0], **extra)


BODY = {"business_name": "My Shop", "address": "Dhaka"}


class StoreCreationRoleTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_customer_cannot_open_a_store(self):
        customer = mk("c@x.com")
        res = client_for(customer).post("/stores/", BODY, format="json")
        self.assertEqual(res.status_code, 403, res.data)
        self.assertFalse(Store.objects.exists())

    def test_admin_account_without_vendor_role_cannot_open_a_store(self):
        admin = User.objects.create_superuser("a@x.com", "pw12345678", name="a", user_name="a")
        self.assertEqual(client_for(admin).post("/stores/", BODY, format="json").status_code, 403)

    def test_anonymous_gets_401(self):
        self.assertEqual(client_for().post("/stores/", BODY, format="json").status_code, 401)

    def test_vendor_can_open_one_store_which_starts_pending(self):
        vendor = mk("v@x.com", role="vendor")
        client = client_for(vendor)
        res = client.post("/stores/", BODY, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["status"], "pending")
        self.assertEqual(Store.objects.get().user, vendor)
        again = client.post("/stores/", BODY, format="json")  # একজনের একটাই
        self.assertEqual(again.status_code, 400)

    def test_customer_cannot_become_vendor_to_get_around_the_check(self):
        customer = mk("c@x.com")
        client_for(customer).patch("/profile/", {"role": "vendor"}, format="json")
        customer.refresh_from_db()
        self.assertEqual(customer.role, "customer")
        self.assertEqual(client_for(customer).post("/stores/", BODY, format="json").status_code, 403)


class StorePublicResponseTests(TestCase):
    def setUp(self):
        cache.clear()
        self.owner = mk("o@x.com", role="vendor")
        self.store = Store.objects.create(user=self.owner, business_name="S", address="a", status="approved")

    def test_owner_user_id_is_not_in_public_list_or_detail(self):
        for client in (client_for(), client_for(mk("c@x.com"))):
            listed = client.get("/stores/").data
            rows = listed["results"] if isinstance(listed, dict) else listed
            self.assertEqual(len(rows), 1)
            self.assertNotIn("user", rows[0])
            self.assertNotIn("user", client.get(f"/stores/{self.store.pk}/").data)

    def test_owner_own_responses_do_not_carry_it_either(self):
        client = client_for(self.owner)
        self.assertNotIn("user", client.get(f"/stores/{self.store.pk}/").data)
        res = client.patch(f"/stores/{self.store.pk}/", {"address": "b"}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertNotIn("user", res.data)

    def test_payload_cannot_inject_a_user(self):
        other = mk("x@x.com", role="vendor")
        res = client_for(other).post("/stores/", {**BODY, "user": self.owner.pk}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(Store.objects.get(pk=res.data["id"]).user, other)

    def test_admin_still_sees_the_owner(self):
        admin = User.objects.create_superuser("a@x.com", "pw12345678", name="a", user_name="a")
        data = client_for(admin).get(f"/admin-api/stores/{self.store.pk}/").data
        self.assertEqual(data["user"], self.owner.pk)
        self.assertEqual(data["email"], "o@x.com")
