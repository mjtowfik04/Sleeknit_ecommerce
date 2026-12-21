# Sleeknit Backend — Audit ও কাজের অগ্রগতি

> ⚠️ এই sandbox-এ Django ইনস্টল নেই এবং নেটওয়ার্ক বন্ধ, তাই কোড **static review** করা হয়েছে এবং
> নতুন টেস্টগুলো **এখনও চালানো হয়নি**। নিচের "যাচাই করা বাকি" অংশ দেখুন।

## ১. Priority 1 — পাওয়া তথ্য (কোড থেকে যাচাই করা)

### Payment (SSLCommerz)
| অবস্থা | বিষয় |
|---|---|
| ✅ আগে থেকেই ঠিক | মোট দাম backend-এ DB-এর দাম থেকে হিসাব (`orders/serializers.py`), ক্লায়েন্টের amount কোথাও নেওয়া হয় না |
| ✅ | `val_id` দিয়ে Validation API কল; status, tran_id, currency, amount মেলানো |
| ✅ | `select_for_update` + status পুনরায় চেক: duplicate callback-এ দ্বিতীয়বার payment হয় না (দ্বিতীয় টাকা `refund_due`) |
| 🔧 **ঠিক করা হয়েছে** | callback-এর `verify_sign` (MD5 + store password) যাচাই হতো না → এখন `gateway.verify_signature`, না মিললে Validation API-ই কল হয় না |
| ⚠️ বাকি | delivery fee / coupon মোটে নেই (Priority 3), তাই "validate discounts and delivery fees" আংশিক |
| ⚠️ বাকি | `bank_tran_id`/`val_id` সংরক্ষণ নেই (audit trail-এর জন্য migration লাগবে) |

### Vendor isolation
- Product/Image/Size/Attribute/Variant: `IsStoreOwnerOrReadOnly` + `owns()`; create/update-এ অন্যের product দিলে 403 — ✅।
- VendorOrder: queryset `store__user=request.user` দিয়ে ফিল্টার → অন্যেরটা 404 — ✅।
- Store: `IsOwnerOrReadOnly` — অন্যেরটা বদলাতে 403 — ✅।
- ⚠️ **অসঙ্গতি**: প্রকাশিত (approved) পণ্যে অন্যের write → 403, কিন্তু অপ্রকাশিত পণ্যে → 404। স্পেক বলছে "consistently 403 or 404" — একটা নীতি ঠিক করতে হবে।
- ⚠️ `Product.status` default = `APPROVED` → ভেন্ডর পণ্য দিলেই সরাসরি লাইভ; admin approval flow নেই।
- ⚠️ `StoreSerializer` পাবলিক response-এ `user` (id) দেখায়।
- ⚠️ role চেক নেই: যেকোনো ইউজার (customer-ও) দোকান খুলতে পারে।
- ⚠️ suspended দোকান `VendorOrder` সামলাতে পারে (queryset-এ `is_active` চেক নেই)।

### Admin
- `IsAdminUser` (is_staff) ব্যবহার: users, categories (write), admin stores — ✅। অনুমতি DB-র `is_staff` থেকে, JWT claim থেকে না → claim বদলে escalation সম্ভব না ✅।
- ⚠️ **Review approve/reject করার কোনো পথ নেই**: staff queryset সব দেখে, কিন্তু `IsReviewOwnerOrReadOnly` staff-কে লিখতে দেয় না।
- ⚠️ admin product approve/reject, dashboard, admin order list — নেই।

### Session
- ❌ `/login/` JSON body-তে `access` ও `refresh` ফেরত দেয়; logout-ও body-র refresh চায়। কুকি-ভিত্তিক সেশন নেই, `CORS_ALLOW_CREDENTIALS` নেই। (Blacklist ও rotation চালু আছে ✅।)

## ২. এই দফায় যা বদলানো হয়েছে
1. `payments/gateway.py` — `compute_signature`, `verify_signature`; `payments/views.py` — callback signature বাধ্যতামূলক।
2. `payments/tests.py` — ৮টি টেস্ট (tampered amount, invalid/missing signature, wrong tran_id/currency/status, repeated callback, redirect-only, client amount উপেক্ষা)। `orders/tests.py`-এর `pay()` helper এখন signature সহ।
3. `Sleeknit/throttling.py` — `X-SSR-Key` (env `SSR_API_KEY`) মিললে Next.js server throttle থেকে ছাড় পায়; products/categories-এ আলাদা `catalog_anon` (ডিফল্ট 120/min)।
4. `Sleeknit/middleware.py` + settings/urls — Django admin পথ `DJANGO_ADMIN_PATH` দিয়ে বদলানো যায়, প্রোডাকশনে `ADMIN_ALLOWED_IPS` ছাড়া 403।
5. `/schema/ /swagger/ /redoc/` — প্রোডাকশনে ডিফল্ট বন্ধ; `API_DOCS_ENABLED=True` দিলে শুধু লগইন করা staff (session) দেখতে পারবে।

## ৩. নতুন env ভ্যারিয়েবল
`SSR_API_KEY`, `THROTTLE_ANON`, `THROTTLE_USER`, `THROTTLE_CATALOG_ANON`, `API_DOCS_ENABLED`, `DJANGO_ADMIN_PATH`, `ADMIN_ALLOWED_IPS`, (বিদ্যমান) `NUM_PROXIES`।

## ৪. যাচাই করা বাকি
- `pip install -r requirements.txt` করে `python manage.py test` চালাতে হবে (টেস্টের জন্য `DATABASE_URL=sqlite:///test.db` এবং `SECRET_KEY`, `EMAIL_*`, `CLOUDINARY_*` দিলেই হয়)।
- SSLCommerz sandbox-এ আসল IPN এসে `verify_key` ফরম্যাট মেলে কিনা দেখা (আমার implementation অফিসিয়াল ডকুমেন্টেশনের নিয়ম অনুযায়ী, কিন্তু live callback-এ নিশ্চিত হওয়া দরকার)।

## ৫. পরের ধাপ (প্রস্তাবিত ক্রম)
1. কুকি সেশন (HttpOnly + CSRF + rotation) — Next.js BFF-এর সাথে চুক্তি লাগবে।
2. Vendor A/B আইসোলেশন ও admin 403 টেস্ট স্যুট।
3. Review/Product approval endpoint ও product default status `pending`।
4. Priority 3 API-গুলো।

---

## ৬. দ্বিতীয় দফা: কুকি-ভিত্তিক সেশন (Priority 1 · আইটেম ৪)

**কোড:** `users/authentication.py` (নতুন), `users/views.py`, `users/urls.py`, `Sleeknit/settings.py`, `users/tests.py`

| বিষয় | এখন |
|---|---|
| টোকেন সংরক্ষণ | `sk_access`, `sk_refresh` — `HttpOnly`, `Secure` (DEBUG বাদে), `SameSite=Lax` |
| Login response | body-তে টোকেন নেই (`AUTH_RETURN_TOKENS_IN_BODY=False` ডিফল্ট) |
| CSRF | কুকি দিয়ে authenticate হলে POST/PUT/PATCH/DELETE-এ `X-CSRFToken` = `csrftoken` কুকি বাধ্যতামূলক; `GET /csrf/` দিয়ে কুকি পাওয়া যায় |
| Refresh | কুকি থেকে পড়ে, rotation + blacklist, নতুন কুকি বসায়; CSRF লাগে |
| Logout | refresh blacklist + দুই কুকি মুছে ফেলে |
| Server-side validation | প্রতি request-এ user DB থেকে লোড; নিষ্ক্রিয় করলে সাথে সাথে 401। Access মেয়াদ ৩০ → ১৫ মিনিট |
| Bearer header | এখনো চলে (CSRF ছাড়া), সার্ভার-টু-সার্ভার ও টেস্টের জন্য |

**Next.js BFF-এর জন্য করণীয় (ফ্রন্টএন্ড ডেভেলপারের সাথে):**
1. localStorage থেকে টোকেন সরানো; proxy `Set-Cookie` header ব্রাউজারে পাস করবে, আর ব্রাউজারের `Cookie` backend-এ ফরওয়ার্ড করবে।
2. proxy প্রতিটি unsafe request-এ `csrftoken` কুকির মান `X-CSRFToken` header-এ বসাবে।
3. backend-এ `CSRF_TRUSTED_ORIGINS`-এ ফ্রন্টএন্ডের origin দিতে হবে (Django `Origin` header যাচাই করে)।
4. 401 এলে একবার `/token/refresh/` চালিয়ে retry (বারবার না)।
5. মাইগ্রেশনের সময় `AUTH_RETURN_TOKENS_IN_BODY=True` রেখে পরে বন্ধ করা যাবে।

**টেস্ট (৭টি, এখনো চালানো হয়নি):** HttpOnly কুকি ও body-তে টোকেন নেই, কুকিতে GET, CSRF ছাড়া PATCH → 403, refresh rotation ও পুরনো token বাতিল, logout blacklist, নিষ্ক্রিয় user সাথে সাথে 401, Bearer এখনো কাজ করে।

**সীমাবদ্ধতা:** access token মেয়াদ শেষ না হওয়া পর্যন্ত (সর্বোচ্চ ১৫ মিনিট) logout-এর পরও কপি করা টোকেন চলতে পারে — stateless JWT-র স্বভাব। কঠোর করতে হলে প্রতি request-এ blacklist/session-version চেক লাগবে।

---

## ৭. তৃতীয় দফা: আইসোলেশন ও admin টেস্ট স্যুট

**ফাইল:** `Sleeknit/test_authorization.py` (২১টি টেস্ট, এখনো চালানো হয়নি)

**Vendor A vs Vendor B** — product edit/delete, private (pending) product পড়া, image ও size বদলানো/মোছা/অন্যের পণ্যে যোগ করা, নিজের size অন্যের পণ্যে সরানো, store বদলানো/মোছা, নিজের store নিজে approve করা, অন্যের vendor-order দেখা/status বদলানো; সাথে customer-A বনাম customer-B (order, cancel, payment)। প্রতিটায় DB অপরিবর্তিত কিনাও যাচাই।

**Admin** — ১২টি admin operation (users, admin-api/stores, categories write): customer ও vendor → ঠিক 403, anonymous → 401, admin → সফল। সাথে: suspend করলে পণ্য লুকায়, profile/register দিয়ে role বা `is_staff` escalation হয় না, জাল JWT claim কাজ করে না।

**টেস্ট যা আগেই ধরে নিচ্ছে (ভুল হলে ফেল করবে — সেটাই আসল তথ্য):**
- `assertDenied` = 403 বা 404। এটা স্পেকের "consistently 403 or 404" পুরো মানে না। আমি বর্তমান আচরণ ধরেছি; একক নীতি চাইলে আলাদা পরিবর্তন লাগবে।
- `test_registration_...`: `role=admin` পাঠালে 400 ধরেছি (choices কেবল customer/vendor)।

---

## ৮. চতুর্থ দফা: পণ্য ও review approval

**নতুন endpoint (শুধু admin / `is_staff`):**
| Method | Path | কাজ |
|---|---|---|
| GET | `/admin-api/products/?status=&store=&search=&page=` | পণ্যের তালিকা (সব status) |
| GET | `/admin-api/products/{id}/` | বিস্তারিত |
| POST | `/admin-api/products/{id}/approve/` · `/reject/` | status বদল |
| GET | `/admin-api/reviews/?status=&page=` | review তালিকা |
| GET | `/admin-api/reviews/{id}/` | বিস্তারিত |
| POST | `/admin-api/reviews/{id}/approve/` · `/reject/` | status বদল |

**আচরণ বদল:** `PRODUCT_APPROVAL_REQUIRED` (ডিফল্ট `True`) থাকলে API দিয়ে বানানো পণ্য `pending` — ভেন্ডর নিজে দেখে, ক্রেতা/cart দেখে না। ভেন্ডর `status` পাঠালেও উপেক্ষিত (read-only)। model default `approved` অপরিবর্তিত রাখা হয়েছে (মাইগ্রেশন লাগেনি, ORM/seed ডেটা ভাঙেনি)। পুরনো টেস্ট ক্লাসে `PRODUCT_APPROVAL_REQUIRED=False` বসানো হয়েছে।

**টেস্ট:** `products/test_approval.py` (১০টি, এখনো চালানো হয়নি)।

**এখনো বাকি / সিদ্ধান্ত দরকার:**
- approve হওয়া পণ্য ভেন্ডর পরে দাম/নাম বদলালে আবার pending হয় না (review-এর মতো করতে চাইলে বলুন)।
- reject-এর কারণ সংরক্ষণ নেই (field + migration লাগবে)।
- ডেপ্লয়ের আগে বিদ্যমান ভেন্ডর পণ্য যেমন আছে তেমনই `approved` থাকবে।

---

## ৯. পঞ্চম দফা: ঠিকানা ও পাসওয়ার্ড (Priority 3)

**Migration:** `users/migrations/0002_address.py` — **হাতে লেখা** (এখানে `makemigrations` চালানো যায়নি)। ডেপ্লয়ের আগে `python manage.py makemigrations --check` চালিয়ে দেখুন কোনো পার্থক্য আসে কিনা।

| Method | Path | Auth | বিবরণ |
|---|---|---|---|
| GET/POST | `/addresses/` | ইউজার | নিজের ঠিকানা; সর্বোচ্চ ১০টি; প্রথমটি আপনাআপনি default |
| GET/PUT/PATCH/DELETE | `/addresses/{id}/` | ইউজার | অন্যেরটা 404; default মুছলে আরেকটা default হয়; সবসময় একটাই default (DB constraint সহ) |
| POST | `/password/change/` | ইউজার | `old_password`, `new_password`; সব পুরনো refresh token বাতিল, এই ডিভাইসে নতুন কুকি |
| POST | `/password/forgot/` | খোলা | `email`; **সবসময় একই 200 উত্তর** (account আছে কিনা বোঝা যায় না); শুধু active ইউজারকে মেইল |
| POST | `/password/reset/` | খোলা | `uid`, `token`, `new_password`; লিংক ১ ঘণ্টা বৈধ ও একবারই চলে; সব session বাতিল |

- তিনটি password endpoint-এ `password` scope throttle (৫/মিনিট)।
- রিসেট লিংক: `FRONTEND_URL/reset-password?uid=…&token=…` (`FRONTEND_URL` খালি থাকলে মেইলে শুধু uid/token)। ফ্রন্টএন্ডে এই পেজ বানাতে হবে।
- **টেস্ট:** `users/test_addresses_passwords.py` (১২টি, এখনো চালানো হয়নি)।
- **বাকি:** অর্ডার তৈরিতে `address_id` ব্যবহার এখনো নেই (এখন আগের মতো `full_name/phone/address` পাঠাতে হয়)।

---

## ১০. ষষ্ঠ দফা: কুপন, ডেলিভারি ফি, অতিথি অর্ডার ট্র্যাকিং

**Migration:** `orders/migrations/0005_checkout_pricing.py` — **হাতে লেখা** (পুরনো অর্ডারের `subtotal` = `total_amount` ব্যাকফিলসহ)। চালানোর আগে `makemigrations --check` দেখুন।

**হিসাবের নিয়ম (সব server-এ):** `total = subtotal − discount + delivery_fee`। ক্লায়েন্ট শুধু `coupon_code` ও `delivery_method` (id) পাঠায়; `subtotal/discount_amount/delivery_fee/total_amount` read-only। পেমেন্টের amount আগের মতোই `order.total_amount` থেকে, তাই ফি ও ছাড় পেমেন্টেও ঠিক থাকে।

| Method | Path | Auth | বিবরণ |
|---|---|---|---|
| GET | `/delivery-methods/?subtotal=` | খোলা | active পদ্ধতি; `subtotal` দিলে `fee_for_subtotal` |
| POST | `/coupons/validate/` | ইউজার | `{code, delivery_method?}`; ছাড় হিসাব হয় ইউজারের **নিজের cart** থেকে; ২০/মিনিট throttle |
| POST | `/orders/` | ইউজার | নতুন ঐচ্ছিক `coupon_code`, `delivery_method` (পদ্ধতি থাকলে বাধ্যতামূলক) |
| POST | `/orders/track/` | খোলা | `{order_number, phone}`; ১০/মিনিট throttle |

**কুপন নিয়ম:** শতাংশ বা নির্দিষ্ট টাকা; `min_order_amount`, `max_discount`, `starts_at/expires_at`, মোট `usage_limit`, `per_user_limit`; row lock দিয়ে একসাথে অনেক অর্ডারেও সীমা ভাঙে না; ছাড় কখনো subtotal ছাড়ায় না; অজানা ও নিষ্ক্রিয় কোডের একই বার্তা; অর্ডার cancel হলে (ক্রেতা, vendor-সব-cancel, বা `cancel_unpaid_orders`) ব্যবহার ফেরত।
**ডেলিভারি:** `fee`, `free_over` (ছাড়ের **পরের** অঙ্কে), অর্ডারে নাম ও ফি snapshot। **কুপন ও ডেলিভারি পদ্ধতি এখন শুধু Django admin থেকে** ম্যানেজ হয় (`/admin/` → Coupons, Delivery methods); আলাদা admin API বানানো হয়নি।
**ট্র্যাকিং:** নম্বর ও ফোন দুটোই মিলতে হবে (ফোনের যেকোনো BD ফরম্যাট চলে); ভুল নম্বর ও ভুল ফোনের উত্তর হুবহু এক (404); response-এ ঠিকানা/ফোন/ইমেইল/ID নেই। বর্তমানে অর্ডার করতে লগইন লাগে, তাই "অতিথি" মানে লগইন ছাড়া ট্র্যাক করা (অতিথি checkout নয়)।

**টেস্ট:** `orders/test_checkout.py` (২১টি, এখনো চালানো হয়নি)।

**জানা সীমাবদ্ধতা (সিদ্ধান্ত দরকার):**
1. **আংশিক cancel-এ ছাড় আনুপাতিক নয়:** দুই ভেন্ডরের অর্ডারে একজনের অংশ cancel হলে ফেরত/মোট `part.subtotal` ধরে কমে; ছাড় ভাগ হয় না, তাই সামান্য অসঙ্গতি হতে পারে। পুরো অর্ডার cancel-এ পূর্ণ ফেরত ঠিক আছে।
2. ডেলিভারি ফি আংশিক cancel-এ ফেরত হয় না (ধরে নেওয়া হয়েছে অ-ফেরতযোগ্য)।
3. ছাড় ভেন্ডরের `VendorOrder.subtotal`-এ ধরা হয় না (পূর্ণ দামই থাকে) — ভেন্ডর পেআউটে কে ছাড়ের খরচ বহন করবে সেটা ব্যবসায়িক সিদ্ধান্ত।

---

## ১১. সপ্তম দফা: admin dashboard/orders, search-filter, bulk upload, "NULL" সমাধান

**Migration (হাতে লেখা, `makemigrations --check` চালিয়ে মিলিয়ে নিন):**
`products/0005_size_remove_null_literal.py` (size choice থেকে `NULL` বাদ, `blank=True, default=""`, পুরনো `"NULL"` সারি `""`), `orders/0006_clean_null_size_snapshot.py` (পুরনো অর্ডার আইটেমের `"NULL - 40"` → `"40"`)।

| Method | Path | Auth | বিবরণ |
|---|---|---|---|
| GET | `/admin-api/dashboard/?days=30` | admin | অর্ডার/revenue/ব্যবহারকারী/দোকান/পণ্য সংখ্যা, দৈনিক সিরিজ, top ৫ পণ্য ও দোকান, "মনোযোগ দরকার" (pending store/product/review, refund due)। `days` ১–৩৬৫ |
| GET | `/admin-api/orders/` | admin | ফিল্টার: `status`, `payment_status`, `method`, `store`, `customer`, `date_from`, `date_to` (YYYY-MM-DD, ভুল হলে 400), `search` (নম্বর/নাম/ফোন/ইমেইল), `ordering` (whitelist) — read-only |
| GET | `/admin-api/orders/{id}/` | admin | ক্রেতা, ঠিকানা, ভেন্ডর-অংশ ও আইটেম, সব পেমেন্ট, কুপন/ডেলিভারি |
| GET | `/users/?search=&role=&is_active=&is_staff=&ordering=` | admin | সার্ভার-সাইড user search/filter (আগে শুধু পাতা ছিল) |
| POST | `/products/{slug}/bulk-images/` | পণ্যের মালিক | multipart `images` (সর্বোচ্চ ১০, প্রতিটি ≤৫MB, JPEG/PNG/WebP, পণ্যে মোট ≤২০), ঐচ্ছিক `primary_index`; **হয় সব, নয় কিছুই না** |
| POST | `/products/{slug}/bulk-sizes/` | পণ্যের মালিক | JSON `{"sizes":[{"size","value"},…]}` (≤৩০); তালিকার ভেতরে ও DB-র সাথে ডুপ্লিকেট ধরে; হয় সব, নয় কিছুই না |

- **"NULL" সমাধান:** "সাইজ নেই" এখন API-তে সত্যিকারের `null` (`size`, `size_display`), DB-তে `""`। পুরনো ক্লায়েন্ট `"NULL"` বা `null` পাঠালেও চলে। অর্ডারের size-লেখা (`"M - 40"`) এখন ফাঁকা অংশ বাদ দেয়।
- **Product server-side search/filter** আগে থেকেই ছিল (`?search=`, `?category=`, `sort` ইত্যাদি, `filter_products`) — নতুন কিছু লাগেনি।
- **টেস্ট:** `orders/test_admin_panel.py` (১৪টি), `products/test_bulk_and_size.py` (১৩টি) — এখনো চালানো হয়নি। আপলোড টেস্ট Cloudinary এর বদলে in-memory storage ব্যবহার করে (নেটওয়ার্ক লাগে না)।

**সীমাবদ্ধতা:**
1. bulk-images-এ সব ছবি যাচাই হয়ে তবেই সংরক্ষণ হয়; তবু সংরক্ষণের মাঝপথে Cloudinary ব্যর্থ হলে DB rollback হলেও আগে আপলোড হওয়া ফাইল Cloudinary-তে এতিম থাকতে পারে।
2. dashboard-এর `low_stock` কেবল পণ্যের নিজস্ব `stock` দেখে (variant-ভিত্তিক স্টকের পণ্য ধরে না); সীমা ৫ (`LOW_STOCK`)।
3. dashboard-এর "revenue" = সফল পেমেন্ট − ফেরত; delivered COD সফল ধরা হয়।

---

## ৯. পঞ্চম দফা: vendor/store আইসোলেশনের সাতটি খোলা বিষয়

| # | সমস্যা | এখন |
|---|---|---|
| 1 | অন্যের পণ্যে অননুমোদিত প্রবেশে কোথাও 403, কোথাও 404 | **একটাই নীতি:** `404` = লক্ষ্যটা আপনার না বা নেই (প্রকাশিত/অপ্রকাশিত একই উত্তর, existence বোঝা যায় না); `403` = কাজটার যোগ্যতা/role নেই, লক্ষ্য যা-ই হোক। লেখার request-এ queryset নিজের জিনিসে সীমিত (`owner_scope`)। প্রযোজ্য: product, image/size/attribute/variant (body-র `product` সহ), bulk action, store, vendor-order, review |
| 2 | approved পণ্য এডিটে pending হয় না | `products/moderation.py`: নাম, ব্র্যান্ড, বিবরণ, ক্যাটাগরি, দাম, discount, attribute, ছবি বদলালে approved/rejected → pending (একই মান সেভ করলে না)। stock, SKU, weight, সাইজ, variant বদলালে হয় না |
| 3 | reject-এর কারণ রাখার জায়গা নেই | `Product.rejection_reason` (migration `0006`); `POST /admin-api/products/{id}/reject/` এ `{"reason": "..."}` **বাধ্যতামূলক** (সর্বোচ্চ ১০০০ অক্ষর); ভেন্ডর নিজের পণ্যে দেখে; approve/পুনঃজমায় মুছে যায় |
| 4 | suspended দোকান vendor-order সামলায় | `set_status` এ active দোকান লাগে (না হলে 403); দেখা (list/retrieve) চালু থাকে |
| 5 | customer-ও দোকান খুলতে পারে | `POST /stores/` শুধু `role == vendor` (না হলে 403, anonymous 401) |
| 6 | store-এর পাবলিক response-এ `user` id | `StoreSerializer` থেকে সরানো (admin serializer-এ আছে) |
| 7 | আংশিক cancel-এ কুপনের ছাড় আনুপাতিক নয় | `pricing.discount_share`: বাতিল অংশের ভাগ ছাড় = বাকি ছাড় × অংশ ÷ বাকি subtotal (শেষ অংশে পুরো বাকিটা, তাই রাউন্ডিং জমে না)। এখন order-এর `discount_amount`, `total_amount`, payment `refund_amount` ও COD amount সবই (অংশ − ছাড়ের ভাগ) ধরে কমে |

**টেস্ট:** `Sleeknit/test_access_policy.py`, `vendors/tests.py`, `orders/test_vendor_orders.py` (নতুন), `products/test_approval.py` (বাড়ানো)। দুটো পুরনো টেস্টে (`test_other_vendor_forbidden`, `test_other_vendor_cannot_add`) 403 → 404 করা হয়েছে, কারণ নীতিই বদলেছে। `test_authorization.py`-র তিনটি টেস্ট-নিজের ত্রুটি (তালিকা paginated না হলে `.get`, DELETE-এর 204) ঠিক করা হয়েছে।

**ইচ্ছা করে যা বদলানো হয়নি / সিদ্ধান্ত:**
- সাইজ ও variant বদলালে পণ্য আবার pending হয় না (stock/দাম-ঘটিত বাণিজ্যিক বদল)। চাইলে `moderated_fields` এ যোগ হয়।
- delivery fee আংশিক cancel-এ অপরিবর্তিত; কুপনের `min_order_amount` cancel-এর পরে আবার যাচাই হয় না। শেষ অংশ cancel হলে delivery fee ফেরতও আগের মতোই হয় না।
- suspended দোকানের চলমান order আটকে থাকে (admin-এর vendor-order cancel করার API নেই); দোকান আবার approve করলে চলবে।
- `users.test_addresses_passwords...test_reset_rejects_garbage_and_other_users_tokens` (429 throttle) আগে থেকেই ফেল করছে, এই বদলের সাথে সম্পর্ক নেই।


---

## ১০. Phase 1 — Order/Shipment কাঠামো (Requirements v2 §6, §7, §16)

বিস্তারিত অবস্থা ও পরের ধাপ: `REQUIREMENTS_STATUS.md`।

### ⚠ ফ্রন্টএন্ড/ক্লায়েন্ট ভাঙার মতো বদল

| বদল | আগে | এখন |
|---|---|---|
| `POST /orders/` | `district` ছিল না | **`district` বাধ্যতামূলক** (৬৪ জেলার একটি; `GET /delivery/charges/` তালিকা দেয়) |
| ডেলিভারি ফি | `delivery_method` + `free_over` | প্রতি Shipment ঢাকার ভিতরে ৳80/বাইরে ৳120; `delivery_method` উপেক্ষিত; `GET /delivery-methods/` **বাদ** |
| Shipment Status | `accepted` | **`confirmed`** (Admin করে); নতুন `return_requested`, `returned` |
| Vendor-এর ক্ষমতা | accept/cancel | শুধু `confirmed→processing→shipped` (tracking সহ); **cancel করতে পারে না**, `cancel-request` পাঠায় |
| Order Status | pending/confirmed/…/cancelled | + `partially_shipped`, `partially_delivered`, `completed_with_cancellation`; **Shipment থেকে স্বয়ংক্রিয়** |
| Payment সফল হলে | Order নিজে `confirmed` | Order `pending` থাকে; Admin যাচাই করে confirm |
| Admin order list | সব | ডিফল্টে archived বাদ (`?archived=true|all`) |
| Admin `/admin-api/orders/{id}/` | শুধু পড়া | `PATCH` (নাম/ফোন/ঠিকানা), `cancel`, `archive`, `unarchive` |
| Order-এর অঙ্ক | বাতিলে কমত (Place-এর মোট থাকত না) | একই, তবে `placed_total_amount` Place-এর মোট ধরে রাখে |
| পণ্যে Re-approval | নাম, brand, বিবরণ, ক্যাটাগরি, দাম, discount, attribute, ছবি | **নাম, ক্যাটাগরি, বিবরণ, ছবি** (rejected পণ্যে সংশোধনের সব ফিল্ড) |

### নতুন
`auditlog` অ্যাপ (append-only), `delivery` অ্যাপ (রেট, জেলা, Courier), `ShipmentStatusHistory`, `POST /checkout/quote/`, `/my/shipments/`, `/admin-api/shipments/`, `/admin-api/audit-logs/`। migration `orders/0007–0008` পুরনো order-এর `accepted→confirmed` করে এবং ছাড়/ফি Shipment-এ ভাগ করে দেয় (টেস্ট করা)।
