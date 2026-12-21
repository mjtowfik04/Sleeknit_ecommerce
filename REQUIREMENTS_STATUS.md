# Picobazer Requirements v2 — বাস্তবায়নের অবস্থা

✅ হয়েছে · 🟡 আংশিক · ⬜ বাকি। শেষ হালনাগাদ: Phase 1।

## Phase 1 (এই ডেলিভারি): Order / Shipment কাঠামো

| স্পেক | অবস্থা | কোথায়/কীভাবে |
|---|---|---|
| §6.1–6.2 এক Order, প্রতি Vendor-এ আলাদা Shipment | ✅ | `VendorOrder` = Shipment (নাম বদলাইনি, URL ভাঙত); চার্জ/ছাড়/tracking/courier Shipment-এ |
| §6.4 Status ও Transition নিয়ম | ✅ | `orders/services.py` — একটাই জায়গা; ভুল ধাপ 400, ধাপ ঠিক কিন্তু role ভুল 403 |
| §6.4 Status History + Audit | ✅ | `ShipmentStatusHistory` (Customer timeline), `AuditLog` (কে/কখন/আগে-পরে/IP) |
| §6.5 Order Status (derived) | ✅ | `derive_order_status`, প্রতিটি Shipment বদলের পর স্বয়ংক্রিয় |
| §6.6 Cancel / Archive, Hard Delete নেই | ✅ | `POST /admin-api/orders/{id}/cancel/`, `archive/`, `unarchive/`; DELETE route ও Django-admin delete বন্ধ |
| §2.1/§15 Admin: Order edit | ✅ | `PATCH /admin-api/orders/{id}/` শুধু নাম/ফোন/ঠিকানা (দাম, ছাড়, চার্জ, জেলা না), Audit সহ |
| §2.2 Vendor: Cancel/Edit নেই, Cancel Request | ✅ | `POST /vendor/shipments/{id}/cancel-request/` |
| §2.3 Customer: Shipment-ওয়ারি Status, Cancel Request | ✅ | `GET /my/shipments/`, `/my/shipments/{id}/`, `POST …/cancel-request/` (PROCESSING-এর আগে) |
| §7 প্রতি Shipment-এ ডেলিভারি চার্জ (৳80/৳120) | ✅ | `delivery` অ্যাপ; জেলা structured (৬৪ জেলা); চার্জ snapshot; রেট Admin-এ বদলানো যায় |
| §7 Checkout-এ প্রতি Shipment-এর চার্জ আলাদা | ✅ | `POST /checkout/quote/` (Order Place-এর হিসাবের সাথে হুবহু মেলে) |
| §7 Shipment বাতিলে শুধু তার পণ্য + চার্জ refund | ✅ | কুপনের ছাড়ের ভাগসহ (Shipment-এ snapshot) |
| §16 Audit Log append-only | ✅ | মডেল/QuerySet/Django-admin সব পথে বদল-মোছা বন্ধ; `GET /admin-api/audit-logs/` |
| §5 Re-approval নিয়ম (Title/Category/Description/Image) | ✅ | আগের দফার নিয়ম স্পেক অনুযায়ী ঠিক করা হয়েছে (দাম/brand আর ধরা হয় না) |
| §5 দাম ৫০%-এর বেশি লাফালে Admin Alert | 🟡 | Audit Log-এ `product.price_alert` লাইন; Notification Phase 7-এ |
| §5 Reject-এ কারণ বাধ্যতামূলক | ✅ | আগের দফায় |
| §8 Online Payment PAID না হলে CONFIRMED নয় | ✅ | Admin confirm-এর সময় যাচাই; Payment সফল হলে Order নিজে confirm হয় না |

### স্পেকের API ↔ এখনকার URL

| স্পেক (§15) | বাস্তবে |
|---|---|
| `GET /api/vendor/shipments/` | `GET /vendor/shipments/` (পুরনো `/vendor-orders/` একই view) |
| `PATCH /api/vendor/shipments/{id}/status/` | `PATCH /vendor/shipments/{id}/status/` (`set_status` পুরনো পথও চলে) |
| `PATCH /api/admin/shipments/{id}/status/` | `PATCH /admin-api/shipments/{id}/status/` |
| `GET/PATCH /api/admin/orders/`, `…/cancel/`, `…/archive/` | `/admin-api/orders/…` |
| `GET /api/my/orders/`, `/my/shipments/{id}/` | `GET /orders/`, `/my/shipments/{id}/` |
| `POST /api/my/shipments/{id}/return/` | ⬜ Phase 6 |

## বাকি ধাপ (প্রস্তাবিত ক্রম)

| Phase | বিষয় | স্পেক |
|---|---|---|
| 2 | Product: DRAFT/UNPUBLISHED/OUT_OF_STOCK, Admin Unpublish, Soft Delete (Order থাকলে), Stock Reservation (১৫ মিনিট) | §2.2, §5 |
| 3 | Vendor: KYC + Bank/Wallet, Reject/Activate/Soft Delete, Admin vendor API (`/admin-api/vendors/…`), সব কাজ Audit-এ | §4, §2.1 |
| 4 | Payment: Status সেট (UNPAID…REFUNDED), Idempotency Key, Refund মডেল (REQUESTED→PROCESSED), Webhook | §8, §10 |
| 5 | Finance: Commission (Category-ভিত্তিক, OrderItem-এ snapshot), Vendor Ledger, Pending/Available Balance, Payout | §9 |
| 6 | Return: ৭ দিনের Request, Admin Approve, RETURNED, Refund, Ledger Debit | §10 |
| 7 | Notification + Celery, Template (বাংলা/ইংরেজি) | §11 |
| 8 | Admin/Vendor Dashboard পূর্ণ, Rate Limiting, Statement Download | §12–13, §15 |

## ব্যবসায়িক সিদ্ধান্ত যা কোডে ধরে নেওয়া হয়েছে (§18 অনুযায়ী বদলানো সহজ)

1. **"ঢাকার ভিতরে" = জেলা Dhaka।** Gazipur/Narayanganj/Savar-এর মতো এলাকা এখন "বাইরে"। Area-ভিত্তিক করতে চাইলে Address-এ area ফিল্ড লাগবে।
2. **DELIVERED মার্ক করে Admin** (§18-৫)। Courier Webhook এলে স্বয়ংক্রিয় হবে।
3. **Customer নিজে cancel করতে পারে শুধু** অর্থ-না-দেওয়া এবং কিছু-শুরু-না-হওয়া order (আগের মতো, কেউ অনুমোদন করার নেই); বাকি সবক্ষেত্রে Cancel Request।
4. **ভিন্ন ধাপে মিশ্র Shipment হলে Order Status** = সবচেয়ে পেছনের ধাপ (pending < confirmed < processing); স্পেকের টেবিলে এই কেস নেই।
5. **`return_requested`/`returned`** Order Status হিসাবে `delivered` ধরা হয় (Phase 6-এ চূড়ান্ত)।
6. **Delivery Charge শুধু Shipment-ভিত্তিক**; আগের `DeliveryMethod`/"Free over ৳X" আর কাজ করে না (মডেল ও admin পড়ে আছে, checkout ব্যবহার করে না)।
7. **কুপন** স্পেকে পরবর্তী Phase-এর, কিন্তু আগে থেকে ছিল বলে রাখা হয়েছে; ছাড় Shipment-এর অনুপাতে ভাগ হয়।
