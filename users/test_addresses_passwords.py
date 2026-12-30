import re

from django.conf import settings
from django.core import mail
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from .models import Address, User

PW = "pw12345678"
NEW_PW = "Brand-new-pass-77"


def make_user(email, **extra):
    return User.objects.create_user(email, PW, name=email, user_name=email.split("@")[0], **extra)


def client_for(user=None):
    client = APIClient()
    if user:
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(user).access_token}")
    return client


def login_status(email, password):
    return APIClient().post("/login/", {"email": email, "password": password}, format="json").status_code


def payload(**extra):
    data = {"label": "Home", "full_name": "A B", "phone": "01712345678",
            "address_line": "House 1, Road 2", "city": "Dhaka"}
    data.update(extra)
    return data


class AddressTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = make_user("u@x.com")
        self.other = make_user("o@x.com")
        self.c, self.o, self.anon = client_for(self.user), client_for(self.other), client_for()

    def defaults(self, user=None):
        return list(Address.objects.filter(user=user or self.user, is_default=True).values_list("id", flat=True))

    def test_first_address_becomes_default_and_only_one_default_exists(self):
        first = self.c.post("/addresses/", payload(), format="json")
        self.assertEqual(first.status_code, 201, first.data)
        self.assertTrue(first.data["is_default"])
        second = self.c.post("/addresses/", payload(label="Office"), format="json")
        self.assertFalse(second.data["is_default"])
        third = self.c.post("/addresses/", payload(label="Shop", is_default=True), format="json")
        self.assertTrue(third.data["is_default"])
        self.assertEqual(self.defaults(), [third.data["id"]])

    def test_patch_to_default_moves_the_flag(self):
        a = self.c.post("/addresses/", payload(), format="json").data["id"]
        b = self.c.post("/addresses/", payload(label="B"), format="json").data["id"]
        self.assertEqual(self.c.patch(f"/addresses/{b}/", {"is_default": True}, format="json").status_code, 200)
        self.assertEqual(self.defaults(), [b])
        # একমাত্র default কে false করলেও একটা default থাকে
        self.c.patch(f"/addresses/{b}/", {"is_default": False}, format="json")
        self.assertEqual(len(self.defaults()), 1)

    def test_delete_default_promotes_another(self):
        a = self.c.post("/addresses/", payload(), format="json").data["id"]
        b = self.c.post("/addresses/", payload(label="B"), format="json").data["id"]
        self.assertEqual(self.c.delete(f"/addresses/{a}/").status_code, 204)
        self.assertEqual(self.defaults(), [b])

    def test_users_cannot_touch_each_others_addresses(self):
        mine = self.c.post("/addresses/", payload(), format="json").data["id"]
        self.assertEqual(self.o.get(f"/addresses/{mine}/").status_code, 404)
        self.assertEqual(self.o.patch(f"/addresses/{mine}/", {"city": "X"}, format="json").status_code, 404)
        self.assertEqual(self.o.delete(f"/addresses/{mine}/").status_code, 404)
        self.assertEqual(self.o.get("/addresses/").data, [])
        self.assertEqual(Address.objects.get(pk=mine).city, "Dhaka")

    def test_client_cannot_assign_address_to_someone_else(self):
        res = self.c.post("/addresses/", payload(user=self.other.id), format="json")
        self.assertEqual(Address.objects.get(pk=res.data["id"]).user_id, self.user.id)

    def test_limit_validation_and_auth(self):
        for i in range(10):
            self.assertEqual(self.c.post("/addresses/", payload(label=str(i)), format="json").status_code, 201)
        self.assertEqual(self.c.post("/addresses/", payload(), format="json").status_code, 400)
        self.assertEqual(self.o.post("/addresses/", payload(phone="123"), format="json").status_code, 400)
        self.assertEqual(self.o.post("/addresses/", {"city": "Dhaka"}, format="json").status_code, 400)
        self.assertEqual(self.anon.get("/addresses/").status_code, 401)


class PasswordTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = make_user("u@x.com")
        self.c = client_for(self.user)

    def change(self, old=PW, new=NEW_PW):
        return self.c.post("/password/change/", {"old_password": old, "new_password": new}, format="json")

    def reset_link(self):
        body = mail.outbox[-1].body
        return re.search(r"uid=([^\s&]+)", body).group(1), re.search(r"token=([^\s&]+)", body).group(1)

    # ---- change ----
    def test_change_validates_old_new_and_strength(self):
        self.assertEqual(self.change(old="wrong").status_code, 400)
        self.assertEqual(self.change(new=PW).status_code, 400)
        self.assertEqual(self.change(new="password").status_code, 400)
        self.assertEqual(client_for().post("/password/change/", {}, format="json").status_code, 401)
        self.assertEqual(login_status("u@x.com", PW), 200)  # কিছুই বদলায়নি

    def test_change_success_revokes_old_sessions_but_keeps_current(self):
        old_refresh = str(RefreshToken.for_user(self.user))
        response = self.change()
        self.assertEqual(response.status_code, 200)
        self.assertIn(settings.AUTH_COOKIE_ACCESS, response.cookies)
        self.assertTrue(response.cookies[settings.AUTH_COOKIE_REFRESH]["httponly"])
        self.assertEqual(login_status("u@x.com", PW), 400)
        self.assertEqual(login_status("u@x.com", NEW_PW), 200)
        reuse = APIClient().post("/token/refresh/", {"refresh": old_refresh}, format="json")
        self.assertEqual(reuse.status_code, 401)

    # ---- forgot ----
    def test_forgot_gives_identical_answer_and_mails_only_active_accounts(self):
        inactive = make_user("i@x.com")
        User.objects.filter(pk=inactive.pk).update(is_active=False)
        answers = []
        for email in ("nobody@x.com", "i@x.com", "U@X.COM"):
            res = APIClient().post("/password/forgot/", {"email": email}, format="json")
            self.assertEqual(res.status_code, 200)
            answers.append(res.data)
        self.assertEqual(answers[0], answers[1])
        self.assertEqual(answers[1], answers[2])
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["u@x.com"])

    def test_forgot_is_rate_limited(self):
        codes = [APIClient().post("/password/forgot/", {"email": "u@x.com"}, format="json").status_code
                 for _ in range(6)]
        self.assertEqual(codes[:5], [200] * 5)
        self.assertEqual(codes[5], 429)

    # ---- reset ----
    def test_reset_flow_is_single_use_and_revokes_sessions(self):
        old_refresh = str(RefreshToken.for_user(self.user))
        APIClient().post("/password/forgot/", {"email": "u@x.com"}, format="json")
        uid, token = self.reset_link()

        weak = APIClient().post("/password/reset/", {"uid": uid, "token": token, "new_password": "password"}, format="json")
        self.assertEqual(weak.status_code, 400)

        ok = APIClient().post("/password/reset/", {"uid": uid, "token": token, "new_password": NEW_PW}, format="json")
        self.assertEqual(ok.status_code, 200, ok.data)
        self.assertEqual(login_status("u@x.com", NEW_PW), 200)
        self.assertEqual(login_status("u@x.com", PW), 400)

        again = APIClient().post("/password/reset/", {"uid": uid, "token": token, "new_password": "Another-pass-88"}, format="json")
        self.assertEqual(again.status_code, 400)  # একবারই চলে
        reuse = APIClient().post("/token/refresh/", {"refresh": old_refresh}, format="json")
        self.assertEqual(reuse.status_code, 401)

    def test_reset_rejects_garbage_and_other_users_tokens(self):
        other = make_user("o@x.com")
        APIClient().post("/password/forgot/", {"email": "o@x.com"}, format="json")
        uid_o, token_o = self.reset_link()
        for uid, token in (("zz", "bad"), (uid_o, "bad-token"), ("", ""), (uid_o, token_o[::-1])):
            res = APIClient().post("/password/reset/", {"uid": uid, "token": token, "new_password": NEW_PW}, format="json")
            self.assertEqual(res.status_code, 400, (uid, token))
        cache.clear()  # reset endpoint-এর rate limit
        # অন্য user এর uid + আমার token মিলবে না
        APIClient().post("/password/forgot/", {"email": "u@x.com"}, format="json")
        _, token_u = self.reset_link()
        res = APIClient().post("/password/reset/", {"uid": uid_o, "token": token_u, "new_password": NEW_PW}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(login_status("o@x.com", PW), 200)
