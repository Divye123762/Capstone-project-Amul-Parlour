# Amul Parlour Pre-Order Desk

A role-based order reservation, stock management, analytics, document storage, and offline complaint-triage backend built with FastAPI, SQLAlchemy, and SQLite, paired with a vanilla HTML/CSS/JavaScript web console.

---

## Project Structure (Parts A–E)

```text
.
├── app/                         # Backend package
│   ├── __init__.py              # Part A: Package marker
│   ├── config.py                # Part A: Environment config & JWT_SECRET check
│   ├── database.py              # Part A: SQLAlchemy engine, SessionLocal, get_db
│   ├── models.py                # Part A: 6 ORM tables, FKs, CHECK constraints
│   ├── seed.py                  # Part A & D: CSV loader + complaint triage/embedding
│   ├── security.py              # Part B: bcrypt hashing & HS256 JWT helpers
│   ├── deps.py                  # Part B: get_current_user & require_roles
│   ├── schemas.py               # Part B, C & D: Pydantic request/response schemas
│   ├── triage.py                # Part D: Offline triage, retry, fallback, cosine sim
│   └── main.py                  # Part B, C, D & E: FastAPI routes, middleware, CORS, mount
├── seed_data/                   # Part A: Deterministic synthetic CSV seed files
│   ├── parlours.csv
│   ├── users.csv
│   ├── products.csv
│   ├── orders.csv
│   ├── order_items.csv
│   └── complaints.csv
├── sql/                         # Part A: Hand-written SQL analytics
│   └── analytics.sql
├── static/                      # Part E: Browser console UI
│   └── index.html
├── tests/                       # Automated pytest suite
│   ├── conftest.py              # Part B: Isolated temp DB fixture & auth helper
│   ├── test_auth.py             # Part B: Auth, roles & middleware tests
│   ├── test_orders.py           # Part C: Scenario S0-S11 tests
│   └── test_complaints.py       # Part D: Triage, fallback & similarity tests
├── make_seed.py                 # Part A: Synthetic seed generator
├── mock_desk_ai.py              # Part D: Deterministic offline mock chat & embed
├── eval_triage.py               # Part D: Triage accuracy evaluator (--with-rule)
├── requirements.txt             # Part A: Pinned Python dependencies
├── .env.example                 # Part A: Environment variable template
├── .gitignore                   # Part A: Excludes .env, venv/, *.db, logs, uploads
└── README.md                    # Part A, D & E: Design, SQL, triage & run guide
```

---

## High-Level Design (Part A)

### Components

```text
+---------------------------+        HTTP / JSON / CORS        +------------------------------+
|  Browser Console          | <------------------------------> |  FastAPI Application         |
|  static/index.html        |   (127.0.0.1:8000/console/ or    |  app/main.py                 |
|  (Vanilla HTML/CSS/JS)    |    localhost:5500 live-server)   |  - Timing & logging mw       |
+---------------------------+                                  |  - CORS mw                   |
                                                               |  - Auth / RBAC (deps, sec)   |
                                                               |  - Orders, Analytics, Docs   |
                                                               |  - Complaints & Triage       |
                                                               +------+---------------+-------+
                                                                      |               |
                                                      SQLAlchemy ORM  |               | Offline AI
                                                      app/models.py   |               | app/triage.py
                                                      app/database.py |               |
                                                                      v               v
                                                               +--------------+  +-----------------+
                                                               | SQLite File  |  | Mock AI Stand-in|
                                                               | desk.db      |  | mock_desk_ai.py |
                                                               +--------------+  +-----------------+
```

- **Browser Console (`static/index.html`)**: Single-page vanilla HTML/CSS/JS UI served at `/console/` (and compatible with a live server on port `5500` via CORS). Manages JWT storage in `localStorage`, order status transitions, and customer complaint filing with safe DOM text rendering (`textContent`).
- **FastAPI Application (`app/main.py`, `app/deps.py`, `app/security.py`, `app/schemas.py`, `app/config.py`)**: Exposes REST endpoints for authentication, orders, admin analytics, parlour document uploads/downloads, and complaints. Enforces JWT HS256 authentication, role-based access control, request timing (`x-process-time`), and request logging.
- **SQLAlchemy Layer (`app/database.py`, `app/models.py`, `app/seed.py`)**: Maps the six relational tables, enforces `FOREIGN KEY` and `CHECK` constraints, and provides deterministic database seeding from `seed_data/*.csv`.
- **SQLite Database (`desk.db`)**: Local file-backed relational store with `PRAGMA foreign_keys=ON`.
- **Offline Triage & Mock AI (`app/triage.py`, `mock_desk_ai.py`)**: Performs deterministic complaint classification (category, priority, sentiment, summary) with Pydantic validation, single-retry error correction, safe fallback (`needs_review=true`), and 256-dimensional bag-of-words hashing embeddings for cosine-similarity search.

### Request Flow: Customer Places an Order (`POST /orders`)

1. The customer submits an order request (`parlour_id`, `pickup_slot`, `items`) with `Authorization: Bearer <token>` and `Content-Type: application/json`.
2. `CORSMiddleware` validates the origin if cross-origin (such as port `5500`).
3. `timing_and_logging_middleware` records `time.perf_counter()` before passing the request to the router.
4. `require_roles("customer")` calls `get_current_user`, which decodes the HS256 JWT, converts string `sub` to integer user id, loads the `User` from SQLite via `get_db`, and verifies `role == "customer"`.
5. Pydantic (`OrderCreateRequest`) validates `pickup_slot`, 1–6 item lines, quantities 1–5, and uniqueness of `product_id` values (returning `422` on schema violations).
6. The route handler checks that the target `Parlour` exists (`404` otherwise), then validates each item line in received order: product exists (`404`), belongs to the parlour (`400`), and has sufficient stock (`409`).
7. Inside a single SQLAlchemy transaction, the handler computes `total_inr` from database `price_inr` values, decrements `Product.stock`, creates the `Order` (`status="placed"`, `placed_on=today`) and `OrderItem` rows, and commits.
8. The serialized `OrderOut` (`201`) passes back through `timing_and_logging_middleware`, which attaches `x-process-time` (6 decimal places) and logs one line with method, path, status code, and latency in ms.

---

## Low-Level Design

### (a) Database Schema

#### `parlours`
| Column | SQLite Type | Nullable | Keys & Constraints |
|---|---|---|---|
| `id` | `INTEGER` | NOT NULL | `PRIMARY KEY` |
| `name` | `VARCHAR` | NOT NULL | |
| `city` | `VARCHAR` | NOT NULL | |

#### `users`
| Column | SQLite Type | Nullable | Keys & Constraints |
|---|---|---|---|
| `id` | `INTEGER` | NOT NULL | `PRIMARY KEY` |
| `full_name` | `VARCHAR` | NOT NULL | |
| `email` | `VARCHAR` | NOT NULL | `UNIQUE` (`ix_users_email`) |
| `hashed_password` | `VARCHAR` | NOT NULL | |
| `role` | `VARCHAR` | NOT NULL | `CHECK (role IN ('customer', 'parlour_manager', 'admin'))` (`ck_user_role`) |
| `parlour_id` | `INTEGER` | NULL | `FOREIGN KEY (parlour_id) REFERENCES parlours (id)` |

#### `products`
| Column | SQLite Type | Nullable | Keys & Constraints |
|---|---|---|---|
| `id` | `INTEGER` | NOT NULL | `PRIMARY KEY` |
| `parlour_id` | `INTEGER` | NOT NULL | `FOREIGN KEY (parlour_id) REFERENCES parlours (id)` |
| `name` | `VARCHAR` | NOT NULL | |
| `category` | `VARCHAR` | NOT NULL | |
| `price_inr` | `INTEGER` | NOT NULL | `CHECK (price_inr > 0)` (`ck_price_pos`) |
| `stock` | `INTEGER` | NOT NULL | `CHECK (stock >= 0)` (`ck_stock_nonneg`) |

#### `orders`
| Column | SQLite Type | Nullable | Keys & Constraints |
|---|---|---|---|
| `id` | `INTEGER` | NOT NULL | `PRIMARY KEY` |
| `customer_id` | `INTEGER` | NOT NULL | `FOREIGN KEY (customer_id) REFERENCES users (id)` |
| `parlour_id` | `INTEGER` | NOT NULL | `FOREIGN KEY (parlour_id) REFERENCES parlours (id)` |
| `pickup_slot` | `VARCHAR` | NOT NULL | |
| `status` | `VARCHAR` | NOT NULL | |
| `placed_on` | `VARCHAR` | NOT NULL | |
| `total_inr` | `INTEGER` | NOT NULL | |

#### `order_items`
| Column | SQLite Type | Nullable | Keys & Constraints |
|---|---|---|---|
| `order_id` | `INTEGER` | NOT NULL | `PRIMARY KEY` (composite), `FOREIGN KEY (order_id) REFERENCES orders (id)` |
| `product_id` | `INTEGER` | NOT NULL | `PRIMARY KEY` (composite), `FOREIGN KEY (product_id) REFERENCES products (id)` |
| `quantity` | `INTEGER` | NOT NULL | |
| `unit_price_inr` | `INTEGER` | NOT NULL | |

#### `complaints`
| Column | SQLite Type | Nullable | Keys & Constraints |
|---|---|---|---|
| `id` | `INTEGER` | NOT NULL | `PRIMARY KEY` |
| `customer_id` | `INTEGER` | NOT NULL | `FOREIGN KEY (customer_id) REFERENCES users (id)` |
| `parlour_id` | `INTEGER` | NOT NULL | `FOREIGN KEY (parlour_id) REFERENCES parlours (id)` |
| `text` | `TEXT` | NOT NULL | |
| `true_category` | `VARCHAR` | NULL | Ground truth from seed CSV (`NULL` for API-created complaints) |
| `true_priority` | `VARCHAR` | NULL | Ground truth from seed CSV (`NULL` for API-created complaints) |
| `created_on` | `VARCHAR` | NOT NULL | |
| `category` | `VARCHAR` | NOT NULL | |
| `priority` | `VARCHAR` | NOT NULL | |
| `sentiment` | `VARCHAR` | NOT NULL | |
| `summary` | `VARCHAR` | NOT NULL | |
| `needs_review` | `BOOLEAN` | NOT NULL | |
| `embedding` | `TEXT` | NOT NULL | JSON-encoded list of 256 floats |

### (b) Order Status State Machine

| From | Allowed To | Notes |
|---|---|---|
| `placed` | `accepted`, `cancelled` | Customers may only transition `placed -> cancelled` on their own orders; cancelling restores stock. |
| `accepted` | `preparing`, `cancelled` | Managers (own parlour) and admins only; cancelling restores stock. |
| `preparing` | `ready` | Managers (own parlour) and admins only. |
| `ready` | `collected` | Managers (own parlour) and admins only. Transitioning to `ready` queues notification log write. |
| `collected` | *(none)* | Final state. |
| `cancelled` | *(none)* | Final state. |

### (c) API Endpoints

| Method | Path | Allowed Roles | Success Status |
|---|---|---|---|
| `POST` | `/auth/register` | Public | `201` |
| `POST` | `/auth/login` | Public | `200` |
| `GET` | `/users/me` | `customer`, `parlour_manager`, `admin` | `200` |
| `POST` | `/orders` | `customer` | `201` |
| `GET` | `/orders` | `customer` (own), `parlour_manager` (own parlour), `admin` (all) | `200` |
| `GET` | `/orders/{order_id}` | `customer` (own), `parlour_manager` (own parlour), `admin` (all) | `200` |
| `PATCH` | `/orders/{order_id}/status` | `customer` (own, `placed -> cancelled` only), `parlour_manager` (own parlour), `admin` (all) | `200` |
| `GET` | `/admin/analytics/parlours` | `admin` | `200` |
| `POST` | `/parlours/{parlour_id}/documents` | `parlour_manager` (own parlour), `admin` | `201` |
| `GET` | `/parlours/{parlour_id}/documents/{name}` | `parlour_manager` (own parlour), `admin` | `200` |
| `POST` | `/complaints` | `customer` | `201` |
| `GET` | `/complaints` | `parlour_manager` (own parlour), `admin` (all) | `200` |
| `GET` | `/complaints/similar` | `parlour_manager` (own parlour), `admin` (all) | `200` |
| `GET` | `/console/` | Public (static web console) | `200` |

---

## SQL Analytics Results (`sql/analytics.sql`)

Measured against `desk.db` immediately after `python -m app.seed seed_data`:

- Total orders: `300` (`collected`: `207`, `cancelled`: `42`, `placed`: `37`, `ready`: `14`)
- `SUM(total_inr)` all orders: `179017` | collected orders: `117673`

### Q1 — Collected Orders and Revenue by Parlour

| id | name | collected_orders | collected_revenue_inr |
|---|---|---|---|
| 3 | Kothrud Parlour | 52 | 31405 |
| 2 | Vidyanagar Parlour | 44 | 30370 |
| 1 | Navrangpura Parlour | 54 | 27349 |
| 5 | Karol Bagh Parlour | 26 | 19095 |
| 4 | Indiranagar Parlour | 31 | 9454 |

### Q2 — Parlours with Collected Revenue > INR 20000

| id | name | collected_revenue_inr |
|---|---|---|
| 3 | Kothrud Parlour | 31405 |
| 2 | Vidyanagar Parlour | 30370 |
| 1 | Navrangpura Parlour | 27349 |

### Q3a — Parlours with No Orders (`COUNT(o.id)` vs `COUNT(*)`)

| id | name | count_order_id | count_star |
|---|---|---|---|
| 6 | Salt Lake Parlour | 0 | 1 |

### Q3b — Products with No `order_items` Rows

| id | parlour_id | name |
|---|---|---|
| 25 | 5 | Butter 100 g |
| 26 | 6 | Chaas 200 ml |
| 27 | 6 | Fresh Paneer 200 g |
| 28 | 6 | Shrikhand 250 g |
| 29 | 6 | Kool Cafe 200 ml |
| 30 | 6 | Ghee 500 ml |

### Q4 — Top 5 Customers by Collected Spend

| id | full_name | orders | total_spent | avg_order_value |
|---|---|---|---|---|
| 44 | Dev Das | 13 | 9101 | 700.1 |
| 34 | Arjun Kulkarni | 10 | 6798 | 679.8 |
| 36 | Yash Singh | 9 | 6535 | 726.1 |
| 25 | Manav Reddy | 9 | 6310 | 701.1 |
| 19 | Rohan Singh | 7 | 6230 | 890.0 |

### Q5 — Top 3 Products by Collected Units Sold

| id | name | units_sold |
|---|---|---|
| 2 | Kool Cafe 200 ml | 74 |
| 5 | Butter 100 g | 63 |
| 4 | Ghee 500 ml | 59 |

---

## Triage Evaluation (`eval_triage.py`)

### Baseline Output (`TRIAGE_EXTRA_RULE` unset)

```text
Triage evaluation [OFF (baseline)]
Category accuracy: 57 of 60 (0.95)
Priority accuracy: 52 of 60 (0.8667)
Both right: 49 of 60
Wrong category ids: [14, 29, 44]
Wrong priorities (id: true -> predicted):
  1: P3 -> P2 | The dahi was watery and not fresh at all. I expect a replacement.
  6: P2 -> P3 | My butter pack was soft and greasy when I opened it. This is not what I normally get.
  11: P3 -> P2 | The dahi was watery and not fresh at all. I expect a replacement.
  12: P2 -> P3 | The order status stayed on preparing for a very long time. Please fix the slot timing.
  15: P1 -> P3 | The fridge shelf looked unclean and the container was sticky. I did not eat it.
  17: P2 -> P3 | The order status stayed on preparing for a very long time. Please fix the slot timing.
  47: P2 -> P3 | The order status stayed on preparing for a very long time. This has happened before.
  57: P2 -> P3 | The order status stayed on preparing for a very long time. This has happened before.
```

### Failure Analysis

**Wrong categories (`14`, `29`, `44` — all `staff -> other`)**:
- ID `14`: `"Nobody at the counter helped me find my order. It was a poor experience."`
- ID `29`: `"Nobody at the counter helped me find my order. Please speak to the team."`
- ID `44`: `"Nobody at the counter helped me find my order. It was a poor experience."`
- In `mock_desk_ai.py`, `CATEGORY_KEYWORDS` for `"staff"` only checks `["rude", "rudely", "staff", "dismissive", "ignored"]`. None of those five tokens appear in `"Nobody at the counter helped me find my order..."`, so the loop falls through to `"other"`.

**Wrong priorities (8 rows)**:
- **ID `1` (`P3 -> P2`)**: `"The dahi was watery and not fresh at all. I expect a replacement."` — **Over-triggering keyword**: `"replacement"` is in `P2_WORDS`, pushing priority up to `P2` even though `true_priority` is `P3`.
- **ID `11` (`P3 -> P2`)**: `"The dahi was watery and not fresh at all. I expect a replacement."` — **Over-triggering keyword**: `"replacement"` in `P2_WORDS` pushes priority to `P2`.
- **ID `6` (`P2 -> P3`)**: `"My butter pack was soft and greasy when I opened it. This is not what I normally get."` — **Missing keyword**: `"soft"` and `"greasy"` trigger `quality` category, but neither word is in `P2_WORDS`, leaving priority at `P3`.
- **ID `12` (`P2 -> P3`)**: `"The order status stayed on preparing for a very long time. Please fix the slot timing."` — **P2/P3 boundary**: synthetic `delay` complaints with `k=2` are assigned `true_priority="P2"` in `make_seed.py` without any distinct severity keyword in `P2_WORDS` that separates them from `P3` delay complaints.
- **ID `17` (`P2 -> P3`)**: `"The order status stayed on preparing for a very long time. Please fix the slot timing."` — **P2/P3 boundary**: same template as ID 12.
- **ID `47` (`P2 -> P3`)**: `"The order status stayed on preparing for a very long time. This has happened before."` — **P2/P3 boundary**: same `delay` `k=2` template without a `P2_WORDS` keyword.
- **ID `57` (`P2 -> P3`)**: `"The order status stayed on preparing for a very long time. This has happened before."` — **P2/P3 boundary**: same `delay` `k=2` template without a `P2_WORDS` keyword.
- **ID `15` (`P1 -> P3`)**: `"The fridge shelf looked unclean and the container was sticky. I did not eat it."` — **Missing keyword**: `"unclean"` triggers `hygiene`, but `P1_WORDS` only lists `["hair", "insect", "flies", "health", "sick", "expired"]`, missing `"unclean"` and `"sticky"` (and the tail `"I did not eat it."` lacks `"health"`).

### Proposed Extra Rule (`TRIAGE_EXTRA_RULE=1`)

In `app/triage.py`, `_apply_extra_rule(text, result)` runs only when `os.environ.get("TRIAGE_EXTRA_RULE") == "1"` (checked per call): if the model predicted `category == "other"` and both `"counter"` and `"helped"` appear in the lowercased complaint text, it reclassifies `category` to `"staff"`.

```text
Triage evaluation [ON (TRIAGE_EXTRA_RULE=1)]
Category accuracy: 60 of 60 (1)
Priority accuracy: 52 of 60 (0.8667)
Both right: 52 of 60
Wrong category ids: []
Wrong priorities (id: true -> predicted):
  1: P3 -> P2 | The dahi was watery and not fresh at all. I expect a replacement.
  6: P2 -> P3 | My butter pack was soft and greasy when I opened it. This is not what I normally get.
  11: P3 -> P2 | The dahi was watery and not fresh at all. I expect a replacement.
  12: P2 -> P3 | The order status stayed on preparing for a very long time. Please fix the slot timing.
  15: P1 -> P3 | The fridge shelf looked unclean and the container was sticky. I did not eat it.
  17: P2 -> P3 | The order status stayed on preparing for a very long time. Please fix the slot timing.
  47: P2 -> P3 | The order status stayed on preparing for a very long time. This has happened before.
  57: P2 -> P3 | The order status stayed on preparing for a very long time. This has happened before.
```

- **Before -> After**: Category accuracy improved from `57/60 (0.95)` to `60/60 (1.0)`, and both-right improved from `49/60` to `52/60`.
- **Changed IDs**: `14`, `29`, `44` (all changed from `other` to `staff`).
- **Over-fitting risk**: This rule can over-fit to the `"counter" + "helped"` phrasing of the synthetic seed template and misclassify an uncategorized billing or product-pickup complaint (for example, `"Nobody at the counter helped me apply my promo code"` or `"The person at the counter helped me pack a leaking tub"`) as `staff` instead of `other` or `billing`.

---

## Run Guide

### 1. Create Virtual Environment & Install Dependencies

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

*(On macOS/Linux: `python3 -m venv venv && source venv/bin/activate && pip install -r requirements.txt`.)*

### 2. Configure Environment Variables

Copy `.env.example` to `.env` and set `JWT_SECRET` to a secret of at least 32 characters:

```powershell
Copy-Item .env.example .env
```

Edit `.env` and replace `JWT_SECRET` with a 32+ character string. Never commit `.env`.

### 3. Generate & Load Seed Data

```powershell
python make_seed.py seed_data
python -m app.seed seed_data
```

### 4. Start the API & Open the Console

```powershell
uvicorn app.main:app --reload
```

- Open `http://127.0.0.1:8000/console/` in your browser (or open `/docs` for Swagger UI).
- Live-server option: serve `static/` on `http://localhost:5500` or `http://127.0.0.1:5500` (CORS is pre-configured for both origins).

### 5. Run Tests & Triage Evaluation

```powershell
pytest
python eval_triage.py
python eval_triage.py --with-rule
```

### Demo Accounts

All seeded accounts share the demo password `Amul@2606`:

- **Admin**: `admin@desk.test` (id `1`)
- **Parlour Managers**: `manager1@desk.test` through `manager6@desk.test` (ids `2`–`7`, managing parlours `1`–`6`)
- **Customers**: `customer1@mail.test` through `customer40@mail.test` (ids `8`–`47`)

---

## Verification Log

- **Python version**: `Python 3.12.1`
- **Pytest summary**:

```text
======================= 29 passed, 7 warnings in 11.80s =======================
```

- **Console verification checklist** (run against `http://127.0.0.1:8000/console/` on a freshly seeded database):
  - **Wrong password login (`customer1@mail.test` / `wrongpass`)**: `#login-card` remained visible and `#message` displayed `Invalid email or password` in red (`.error`).
  - **Customer login (`customer1@mail.test` / `Amul@2606`)**: `#who` displayed `customer1@mail.test (customer)`, `#orders-body` rendered 9 order rows with 0 action buttons, and `#complaint-card` became visible.
  - **XSS complaint test (`parlour_id=1`, `<img src=x onerror=alert(1)> The paneer was sour and smelled odd`)**: Returned `201`, `#complaint-result` displayed `Filed as quality / P2 - <img src=x onerror=alert(1)> The paneer was sour and smelled odd` as plain text, `#complaint-text` cleared, and `document.querySelectorAll("img").length` remained `0`.
  - **Logout (`#logout`)**: Cleared `localStorage` token/role, emptied `#orders-body`, and restored `#login-card`.
  - **Manager login & status transition (`manager4@desk.test` / `Amul@2606`)**: `#complaint-card` stayed hidden, `#orders-body` rendered 20 rows with 5 `Mark accepted` buttons; clicking `Mark accepted` on order `278` reloaded the table with order `278` updated to `accepted` and button `Mark preparing`.
  - **Empty parlour manager (`manager6@desk.test` / `Amul@2606`)**: `#orders-status` displayed `No orders yet.` and `#orders-body` rendered 0 rows.
