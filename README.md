# RetailFlow — AI-Powered Multi-Retailer Management Platform

A production-oriented multi-retailer backend and mobile-first management dashboard built with **Flask**, **Firebase (Realtime Database, Authentication, Storage)**, centralized **Google Gemini AI** with server-validated function calling, and official **Meta APIs** (WhatsApp Business Cloud API, Instagram Messaging API, Facebook Messenger Platform).

Designed for **Android app integration** (REST API with Firebase Auth Bearer tokens + CORS) and **standalone container / VPS deployment** (Gunicorn API server + dedicated persistent `worker.py` queue processor — no Vercel serverless dependency).

---

## Architecture Overview

- **Backend API (`app/`)**: Flask REST API enforcing authentication, workspace-scoped RBAC, rate limiting, security headers, and strict cross-retailer data isolation.
- **Persistent Queue Worker (`worker.py`)**: Continuously drains `retail_platform/webhook_jobs/` with exponential backoff and retry limits so Meta webhooks return `200 OK` immediately and process reliably outside request lifecycles.
- **Centralized Gemini AI (`app/services/gemini_service.py`)**: Single platform-owner `GEMINI_API_KEY` stored only on the backend. Supports English, Nepali (नेपाली), and mixed Nepali-English. Executes strictly validated backend tools:
  - `search_products`
  - `get_product_details`
  - `check_inventory`
  - `get_delivery_information`
  - `calculate_order_total` (server-side pricing + confirmation draft)
  - `create_order` (requires `confirmed=true`, atomic inventory reservation, idempotency)
  - `find_customer_orders`
  - `get_order_status`
  - `request_human_support` (auto-pauses AI and flags conversation for human takeover)
- **Official Meta Integrations (`app/services/meta_service.py`)**: WhatsApp Cloud API, Instagram Messaging API, Facebook Messenger Platform, HMAC-SHA256 webhook signature verification, optional official Meta OAuth, and Fernet encryption for per-retailer access tokens at rest.
- **Mobile-First Web Dashboard / PWA (`static/`)**: Clean Vanilla HTML/CSS/JS SPA covering all 8 modules (Home, Messages, Products, Orders, AI Assistant, Customers, Analytics, Settings) with optional Firebase RTDB real-time listeners and offline/reconnection detection.

---

## Project Structure

```
Businessmanager/
├── app/
│   ├── __init__.py               # Flask app factory, CORS, security headers, blueprints
│   ├── config.py                 # Env config parser with PEM private-key newline handling
│   ├── extensions.py             # Firebase Admin adapter + MemoryRTDBAdapter for tests/dev
│   ├── security.py               # Fernet encryption, HMAC check, Firebase Auth, RBAC, rate limit
│   ├── repositories/             # Retailer-isolated Firebase RTDB repositories
│   │   ├── base.py
│   │   ├── retailers.py
│   │   ├── products.py
│   │   ├── orders.py
│   │   ├── conversations.py
│   │   └── webhooks.py
│   ├── services/                 # Business logic & external API orchestration
│   │   ├── gemini_service.py
│   │   ├── meta_service.py
│   │   ├── message_pipeline.py
│   │   ├── order_service.py
│   │   ├── notification_service.py
│   │   ├── analytics_service.py
│   │   └── storage_service.py
│   └── routes/                   # REST API blueprints (Android & Web ready)
├── static/                       # Mobile-first web dashboard / PWA
├── tests/                        # 19 automated pytest tests (mocked Gemini/Meta + MemoryRTDB)
├── database.rules.json           # Strict Firebase RTDB security rules + .indexOn indexes
├── storage.rules                 # Per-retailer Firebase Storage image rules
├── firebase.json                 # Firebase rules deployment config
├── Dockerfile                    # Standalone container image
├── Procfile                      # Gunicorn web + persistent worker processes
├── worker.py                     # Background webhook job processor
├── run.py                        # Local dev / WSGI entry point
├── requirements.txt
└── .env.example
```

---

## Firebase Realtime Database Structure

```text
retail_platform/
  user_retailers/{uid}                        # Maps Firebase Auth UID -> retailerId & role
  retailers/{retailerId}/
    profile/                                  # Store name, phone, currency, timezone
    settings/                                 # Order prefix/counter, AI toggles, channel toggles
    ai_instructions/                          # Custom store AI prompt (live reload)
    business_knowledge/                       # Hours, delivery areas/charges, policies, FAQs
    products/{productId}/                     # Pricing, discounts, SKU, variants, images, availability
    categories/{categoryId}/
    inventory/{productId}/                    # Synced stock & low-stock index record
  social_accounts/{retailerId}/{platform}/    # Backend-only encrypted Meta credentials
  social_account_status/{retailerId}/{plat}/  # Safe masked status readable by retailer client
  social_lookup/{platform}/{accountId}/       # Backend-only webhook account -> retailerId map
  customers/{retailerId}/{customerId}/        # Platform-scoped customer profiles & totals
  conversations/{retailerId}/{convId}/        # Thread state, unread count, AI/human takeover
  messages/{retailerId}/{convId}/{msgId}/     # Full inbound/outbound message history
  orders/{retailerId}/{orderId}/              # Server-priced orders & status machine state
  order_status_history/{retailerId}/{oid}/    # Immutable transition timeline
  order_idempotency/{retailerId}/{key}/       # Duplicate order prevention keys
  order_drafts/{retailerId}/{draftToken}/     # Short-lived confirmed quote drafts (30 min TTL)
  webhook_events/{eventHash}/                 # Global Meta event idempotency ledger
  webhook_jobs/{jobId}/                       # Persistent retry queue drained by worker.py
  notification_logs/{retailerId}/{notifId}/   # Outbound customer notification outcomes
  audit_logs/{retailerId}/{auditId}/          # Security & business audit trail
```

Deploy rules using Firebase CLI:

```bash
firebase deploy --only database,storage
```

---

## Android App Integration

Every protected REST endpoint accepts a standard Firebase Auth ID token:

```http
Authorization: Bearer <firebase_id_token>
```

Key Android workflows:
1. Sign in / sign up on Android using **Firebase Authentication SDK**.
2. Call `POST /api/auth/session` with `{ "idToken": "...", "businessName": "..." }` to onboard a new retailer workspace or retrieve the linked `retailerId` and `profile`.
3. Never send or trust another retailer's `retailerId` — the backend strictly derives workspace access from the verified UID mapping (`user_retailers/{uid}`).
4. Listen to Firebase RTDB paths directly with the Android Firebase SDK for real-time updates on `orders/{retailerId}`, `conversations/{retailerId}`, `messages/{retailerId}/{convId}`, `retailers/{retailerId}/products`, `customers/{retailerId}`, and `social_account_status/{retailerId}`.
5. Perform mutations (products, order accept/reject/status updates, manual replies, social connect, AI settings) through `/api/*` so server-side validation, stock transactions, token encryption, and notifications always execute cleanly.

---

## Environment Configuration

Copy `.env.example` to `.env` and fill in your credentials (never commit `.env` or service account JSON files):

```bash
cp .env.example .env
```

Generate keys securely:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"                       # SECRET_KEY / CRON_SECRET / META_VERIFY_TOKEN
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"  # TOKEN_ENCRYPTION_KEY
```

---

## Google Gemini API Setup

1. Create an API key in Google AI Studio for the **platform owner** account only.
2. Set `GEMINI_API_KEY` and `GEMINI_MODEL` (default `gemini-2.5-flash`) on the backend server.
3. Retailers never need their own API keys — each retailer customizes only their store instructions and business knowledge inside the app.

---

## Meta Developer & Webhook Setup

1. Create a Meta App at [developers.facebook.com](https://developers.facebook.com/) and enable:
   - **WhatsApp** (Business Cloud API)
   - **Messenger**
   - **Instagram** (Instagram Messaging API)
2. Copy your `META_APP_ID` and `META_APP_SECRET` into backend env vars.
3. Choose a random `META_VERIFY_TOKEN` and configure these webhook callbacks (HTTPS required):
   - WhatsApp: `https://your-api-domain.com/api/webhooks/whatsapp` (subscribe to `messages`)
   - Instagram: `https://your-api-domain.com/api/webhooks/instagram` (subscribe to `messages`, `messaging_postbacks`)
   - Facebook: `https://your-api-domain.com/api/webhooks/facebook` (subscribe to `messages`, `messaging_deliveries`, `messaging_reads`)
4. Optional OAuth: set `META_OAUTH_REDIRECT_URI=https://your-api-domain.com/api/social/oauth/callback` in both your Meta App settings and `.env`.
5. Each retailer connects their own Phone Number ID / IG Account ID / Page ID + long-lived access token via Settings (encrypted at rest using Fernet).

---

## Local Development & Running

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Quick local run (isolated in-memory backend, no Firebase creds required)
DATA_BACKEND=memory ALLOW_DEV_AUTH=true PROCESS_WEBHOOKS_INLINE=true python run.py

# Production-like dual process run (API + persistent webhook worker)
gunicorn --bind 0.0.0.0:8000 --workers 2 --threads 4 --timeout 60 run:app
python worker.py
```

---

## Docker / Cloud Deployment (Render, Railway, Cloud Run, VPS)

Build and run the API container and worker container from the same image:

```bash
docker build -t retailflow-api .
docker run --env-file .env -p 8000:8000 retailflow-api
docker run --env-file .env retailflow-api python worker.py
```

On PaaS providers that read `Procfile`, `web` runs Gunicorn and `worker` runs `python worker.py` automatically.

---

## Automated Tests

All backend workflows are tested against an isolated in-memory RTDB adapter with mocked Gemini AI (real tool-calling loop) and mocked Meta Graph API clients:

```bash
.venv/bin/python -m pytest -v
```

Latest verified result: **19 passed** covering auth & cross-retailer isolation, Firebase security rules structure, secret hygiene, product CRUD/variants/live price sync, business knowledge & AI instructions, Gemini tool calls & Nepali responses, prompt-injection filtering, unconfirmed order blocking, human handoff, Meta webhook verification/HMAC/deduplication/queueing, encrypted social tokens, quote→confirm→create order flow, atomic concurrent oversell protection, duplicate order prevention, invalid status transition rejection, stock restoration on reject, customer order tracking, status notification delivery & failure logging, human takeover pausing AI, and real-data analytics.

---

## Remaining Manual Setup

Before going live in production, complete:
1. Create a Firebase project (enable **Realtime Database**, **Email/Password Auth**, and **Storage**), deploy `database.rules.json` and `storage.rules`, and populate the `FIREBASE_*` variables.
2. Add your platform `GEMINI_API_KEY`.
3. Configure your Meta App, webhook HTTPS URLs, `META_APP_SECRET`, and `META_VERIFY_TOKEN` (and complete Meta App Review for live multi-business messaging).
4. Set `TOKEN_ENCRYPTION_KEY`, `SECRET_KEY`, `CRON_SECRET`, `FLASK_ENV=production`, `DATA_BACKEND=firebase`, and `ALLOW_DEV_AUTH=false`.
5. Deploy both the `web` API process and the `worker.py` background processor over HTTPS, then point your Android app to the deployed API base URL.
