"""Part A & Part D — Database seed loader for Amul Parlour Pre-Order Desk.

Usage: python -m app.seed [seed_dir]
"""
import csv
import json
import os
import sys

import mock_desk_ai
from app.database import Base, SessionLocal, engine
from app.models import Complaint, Order, OrderItem, Parlour, Product, User
from app.security import hash_password
from app.triage import triage_complaint


def _read_csv(path: str) -> list[dict[str, str]]:
    with open(path, "r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def load(seed_dir: str = "seed_data") -> None:
    """Drop and recreate all tables, then load the six seed CSV files."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    demo_hash = hash_password("Amul@2606")

    db = SessionLocal()
    try:
        parlours = [
            Parlour(id=int(r["id"]), name=r["name"], city=r["city"])
            for r in _read_csv(os.path.join(seed_dir, "parlours.csv"))
        ]
        db.add_all(parlours)
        db.flush()

        users = [
            User(
                id=int(r["id"]),
                full_name=r["full_name"],
                email=r["email"].lower(),
                hashed_password=demo_hash,
                role=r["role"],
                parlour_id=int(r["parlour_id"]) if r["parlour_id"].strip() else None,
            )
            for r in _read_csv(os.path.join(seed_dir, "users.csv"))
        ]
        db.add_all(users)
        db.flush()

        products = [
            Product(
                id=int(r["id"]),
                parlour_id=int(r["parlour_id"]),
                name=r["name"],
                category=r["category"],
                price_inr=int(r["price_inr"]),
                stock=int(r["stock"]),
            )
            for r in _read_csv(os.path.join(seed_dir, "products.csv"))
        ]
        db.add_all(products)
        db.flush()

        orders = [
            Order(
                id=int(r["id"]),
                customer_id=int(r["customer_id"]),
                parlour_id=int(r["parlour_id"]),
                pickup_slot=r["pickup_slot"],
                status=r["status"],
                placed_on=r["placed_on"],
                total_inr=int(r["total_inr"]),
            )
            for r in _read_csv(os.path.join(seed_dir, "orders.csv"))
        ]
        db.add_all(orders)
        db.flush()

        order_items = [
            OrderItem(
                order_id=int(r["order_id"]),
                product_id=int(r["product_id"]),
                quantity=int(r["quantity"]),
                unit_price_inr=int(r["unit_price_inr"]),
            )
            for r in _read_csv(os.path.join(seed_dir, "order_items.csv"))
        ]
        db.add_all(order_items)
        db.flush()

        complaints = []
        for r in _read_csv(os.path.join(seed_dir, "complaints.csv")):
            triage_res, needs_review = triage_complaint(r["text"])
            emb = mock_desk_ai.mock_embed(r["text"])
            complaints.append(
                Complaint(
                    id=int(r["id"]),
                    customer_id=int(r["customer_id"]),
                    parlour_id=int(r["parlour_id"]),
                    text=r["text"],
                    true_category=r["true_category"] or None,
                    true_priority=r["true_priority"] or None,
                    created_on=r["created_on"],
                    category=triage_res.category.value,
                    priority=triage_res.priority.value,
                    sentiment=triage_res.sentiment.value,
                    summary=triage_res.summary,
                    needs_review=needs_review,
                    embedding=json.dumps(emb),
                )
            )
        db.add_all(complaints)
        db.commit()

        print(f"parlours: {len(parlours)}")
        print(f"users: {len(users)}")
        print(f"products: {len(products)}")
        print(f"orders: {len(orders)}")
        print(f"order_items: {len(order_items)}")
        print(f"complaints: {len(complaints)}")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    seed_path = sys.argv[1] if len(sys.argv) > 1 else "seed_data"
    load(seed_path)
