"""Part D — Evaluate offline complaint triage accuracy against seed_data/complaints.csv.

Usage:
    python eval_triage.py
    python eval_triage.py --with-rule
"""
import argparse
import csv
import os

from app.triage import triage_complaint


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate complaint triage on seed_data/complaints.csv")
    parser.add_argument(
        "--with-rule",
        action="store_true",
        help="Enable TRIAGE_EXTRA_RULE=1 for this evaluation run",
    )
    args = parser.parse_args()

    if args.with_rule:
        os.environ["TRIAGE_EXTRA_RULE"] = "1"
    else:
        os.environ.pop("TRIAGE_EXTRA_RULE", None)

    with open("seed_data/complaints.csv", "r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))

    total = len(rows)
    cat_correct = 0
    prio_correct = 0
    both_correct = 0
    wrong_category_ids: list[int] = []
    wrong_priority: list[tuple[int, str, str, str]] = []

    for r in rows:
        cid = int(r["id"])
        true_cat = r["true_category"]
        true_prio = r["true_priority"]
        res, _ = triage_complaint(r["text"])
        pred_cat = res.category.value
        pred_prio = res.priority.value

        cat_ok = pred_cat == true_cat
        prio_ok = pred_prio == true_prio
        if cat_ok:
            cat_correct += 1
        else:
            wrong_category_ids.append(cid)
        if prio_ok:
            prio_correct += 1
        else:
            wrong_priority.append((cid, true_prio, pred_prio, r["text"]))
        if cat_ok and prio_ok:
            both_correct += 1

    rule_label = "ON (TRIAGE_EXTRA_RULE=1)" if args.with_rule else "OFF (baseline)"
    print(f"Triage evaluation [{rule_label}]")
    print(f"Category accuracy: {cat_correct} of {total} ({cat_correct / total:.4g})")
    print(f"Priority accuracy: {prio_correct} of {total} ({prio_correct / total:.4g})")
    print(f"Both right: {both_correct} of {total}")
    print(f"Wrong category ids: {wrong_category_ids}")
    print("Wrong priorities (id: true -> predicted):")
    for cid, tp, pp, text in wrong_priority:
        print(f"  {cid}: {tp} -> {pp} | {text}")


if __name__ == "__main__":
    main()
