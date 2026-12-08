"""Deterministic synthetic seed generator for the Amul Parlour Pre-Order Desk.
Run:  python make_seed.py [out_dir] [seed]   (default out_dir=seed_data, seed=2606)
Writes six CSV files. Standard library only. All data is synthetic."""
import csv, os, sys, datetime

OUT = sys.argv[1] if len(sys.argv) > 1 else "seed_data"
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 2606

import random
rng = random.Random(SEED)

def rint(a, b):                       # inclusive integer in [a, b]
    return a + int(rng.random() * (b - a + 1))

def pick(seq):
    return seq[int(rng.random() * len(seq))]

def wpick(items, weights):
    r, acc = rng.random() * sum(weights), 0.0
    for it, w in zip(items, weights):
        acc += w
        if r < acc:
            return it
    return items[-1]

PARLOURS = [(1, "Navrangpura Parlour", "Ahmedabad"), (2, "Vidyanagar Parlour", "Anand"),
            (3, "Kothrud Parlour", "Pune"), (4, "Indiranagar Parlour", "Bengaluru"),
            (5, "Karol Bagh Parlour", "Delhi"), (6, "Salt Lake Parlour", "Kolkata")]
BASE = [("Fresh Paneer 200 g", "dairy", 95), ("Butter 100 g", "dairy", 58), ("Masti Dahi 400 g", "dairy", 40),
        ("Chaas 200 ml", "beverage", 15), ("Lassi 200 ml", "beverage", 25), ("Cheese Slices 200 g", "dairy", 140),
        ("Ghee 500 ml", "dairy", 320), ("Ice Cream Tub 500 ml", "frozen", 210), ("Kool Cafe 200 ml", "beverage", 35),
        ("Shrikhand 250 g", "dairy", 85)]
FIRST = ["Aarav", "Diya", "Kabir", "Meera", "Rohan", "Isha", "Vihaan", "Anaya", "Arjun", "Sana",
         "Nikhil", "Pooja", "Yash", "Tara", "Dev", "Riya", "Harsh", "Kavya", "Manav", "Nisha"]
LAST = ["Patel", "Shah", "Iyer", "Nair", "Singh", "Das", "Kulkarni", "Reddy", "Mehta", "Gupta"]
SLOTS = ["09:00", "11:00", "13:00", "16:00", "18:00"]
CITIES = [p[2] for p in PARLOURS]

os.makedirs(OUT, exist_ok=True)
def write(name, header, rows):
    with open(os.path.join(OUT, name), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(header); w.writerows(rows)

# parlours
write("parlours.csv", ["id", "name", "city"], PARLOURS)

# users: 1 admin, 2-7 managers (one per parlour), 8-47 customers
users = [(1, "Admin Desk", "admin@desk.test", "admin", "")]
for pid, pname, city in PARLOURS:
    users.append((1 + pid, f"Manager {city}", f"manager{pid}@desk.test", "parlour_manager", pid))
for i in range(40):
    name = f"{pick(FIRST)} {pick(LAST)}"
    users.append((8 + i, name, f"customer{i + 1}@mail.test", "customer", ""))
write("users.csv", ["id", "full_name", "email", "role", "parlour_id"], users)

# products: 5 per parlour, 30 rows; stock is opening stock
products, pid_ = [], 0
for parlour_id, _, _ in PARLOURS:
    chosen = []
    while len(chosen) < 5:
        b = pick(BASE)
        if b not in chosen:
            chosen.append(b)
    for name, cat, price in chosen:
        pid_ += 1
        products.append((pid_, parlour_id, name, cat, price, rint(25, 60)))
write("products.csv", ["id", "parlour_id", "name", "category", "price_inr", "stock"], products)
by_parlour = {}
for p in products:
    by_parlour.setdefault(p[1], []).append(p)
NEVER_ORDERED = products[24][0]       # last product of parlour 5 is never ordered

# orders: parlour 6 never receives an order
start = datetime.date(2026, 10, 1)
orders, items = [], []
ACTIVE_PARLOURS = [1, 2, 3, 4, 5]
for oid in range(1, 301):
    customer = 8 + rint(0, 39)
    parlour = wpick(ACTIVE_PARLOURS, [26, 22, 20, 18, 14])
    status = wpick(["collected", "cancelled", "ready", "placed"], [70, 12, 5, 13])
    pool = [p for p in by_parlour[parlour] if p[0] != NEVER_ORDERED]
    n = rint(1, 4)
    chosen = []
    while len(chosen) < min(n, len(pool)):
        p = pick(pool)
        if p not in chosen:
            chosen.append(p)
    total = 0
    for p in chosen:
        q = rint(1, 3)
        items.append((oid, p[0], q, p[4]))
        total += q * p[4]
    day = start + datetime.timedelta(days=rint(0, 29))
    orders.append((oid, customer, parlour, pick(SLOTS), status, day.isoformat(), total))
write("orders.csv", ["id", "customer_id", "parlour_id", "pickup_slot", "status", "placed_on", "total_inr"], orders)
write("order_items.csv", ["order_id", "product_id", "quantity", "unit_price_inr"], items)

# complaints: 60 rows with ground-truth labels
OPEN = {"quality": ["The paneer tasted sour and had an odd smell.", "My butter pack was soft and greasy when I opened it.",
                    "The dahi was watery and not fresh at all.", "The lassi was flat and tasted stale."],
        "delay": ["My pickup slot was 11:00 but the order was ready only after an hour.", "I waited forty minutes at the counter for my order.",
                  "The order status stayed on preparing for a very long time.", "The parlour kept me waiting well past my slot."],
        "billing": ["I was charged twice for the same order.", "The total on my bill was higher than the menu price.",
                    "A cancelled order was still billed to me.", "The bill showed an item I never ordered."],
        "staff": ["The counter staff spoke rudely when I asked about my order.", "Nobody at the counter helped me find my order.",
                  "The staff ignored my question and answered the next customer.", "The person at the counter was dismissive and impatient."],
        "hygiene": ["I found a hair strand in my ice cream tub.", "The parlour floor was dirty and there were flies near the fridge.",
                    "The fridge shelf looked unclean and the container was sticky.", "There was an insect near the counter display."]}
TAIL = {"quality": ["Please look into it.", "I expect a replacement.", "This is not what I normally get."],
        "delay": ["This has happened before.", "I had to leave for work.", "Please fix the slot timing."],
        "billing": ["Please check the charge.", "I need this corrected.", "Kindly review my account."],
        "staff": ["Please speak to the team.", "It was a poor experience.", "Training is needed."],
        "hygiene": ["This is a health concern.", "Please inspect the parlour.", "I did not eat it."]}
PRIO = {"quality": ["P2", "P2", "P3"], "delay": ["P3", "P3", "P2"], "billing": ["P2", "P2", "P2"],
        "staff": ["P3", "P3", "P3"], "hygiene": ["P1", "P1", "P1"]}
cats = list(OPEN)
complaints = []
for cid in range(1, 61):
    cat = cats[(cid - 1) % 5]
    k = rint(0, len(OPEN[cat]) - 1)
    text = OPEN[cat][k] + " " + pick(TAIL[cat])
    complaints.append((cid, 8 + rint(0, 39), rint(1, 5), text, cat, PRIO[cat][k % 3],
                       (start + datetime.timedelta(days=rint(0, 29))).isoformat()))
write("complaints.csv", ["id", "customer_id", "parlour_id", "text", "true_category", "true_priority", "created_on"], complaints)
print("seed", SEED, "->", OUT)
