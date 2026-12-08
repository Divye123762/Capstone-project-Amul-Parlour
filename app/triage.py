"""Part D — Offline complaint triage pipeline and cosine similarity helper."""
import math
import os
from pydantic import ValidationError

import mock_desk_ai
from app.config import LLM_MODE
from app.schemas import (
    ComplaintTriage,
    TriageCategory,
    TriagePriority,
    TriageSentiment,
)

SYSTEM_PROMPT = (
    "You are an Amul Parlour complaint triage assistant. "
    "Respond ONLY with a valid JSON object containing exact keys: "
    '"category" (one of: quality, delay, billing, staff, hygiene, other), '
    '"priority" (one of: P1, P2, P3), '
    '"sentiment" (one of: negative, neutral, positive), '
    '"summary" (concise summary, 3 to 200 characters).'
)

RETRY_PROMPT = (
    "Your previous reply was not valid JSON matching the required schema. "
    "Return ONLY valid JSON with keys: category (quality|delay|billing|staff|hygiene|other), "
    "priority (P1|P2|P3), sentiment (negative|neutral|positive), summary (3 to 200 characters)."
)


def chat(messages: list[dict[str, str]]) -> str:
    """Dispatch chat completion to the configured LLM backend."""
    mode = os.environ.get("LLM_MODE", LLM_MODE)
    if mode == "mock":
        return mock_desk_ai.mock_chat(messages)
    raise RuntimeError(f"Unsupported LLM_MODE: {mode}")


def _apply_extra_rule(text: str, result: ComplaintTriage) -> ComplaintTriage:
    """Post-reply heuristic rule enabled only when TRIAGE_EXTRA_RULE=1."""
    lower = text.lower()
    if result.category == TriageCategory.other and "counter" in lower and "helped" in lower:
        return result.model_copy(update={"category": TriageCategory.staff})
    return result


def triage_complaint(text: str) -> tuple[ComplaintTriage, bool]:
    """Run triage on complaint text with one retry and safe fallback.

    Returns (ComplaintTriage, needs_review).
    """
    messages: list[dict[str, str]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": text},
    ]

    needs_review = False
    triage_result: ComplaintTriage | None = None

    raw = chat(messages)
    try:
        triage_result = ComplaintTriage.model_validate_json(raw)
    except (ValidationError, ValueError, TypeError):
        messages.append({"role": "assistant", "content": str(raw)})
        messages.append({"role": "user", "content": RETRY_PROMPT})
        raw_retry = chat(messages)
        try:
            triage_result = ComplaintTriage.model_validate_json(raw_retry)
        except (ValidationError, ValueError, TypeError):
            fallback_summary = " ".join(text.split()[:12])
            triage_result = ComplaintTriage(
                category=TriageCategory.other,
                priority=TriagePriority.P3,
                sentiment=TriageSentiment.neutral,
                summary=fallback_summary if len(fallback_summary) >= 3 else "Complaint review needed",
            )
            needs_review = True

    if os.environ.get("TRIAGE_EXTRA_RULE") == "1":
        triage_result = _apply_extra_rule(text, triage_result)

    return triage_result, needs_review


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity A . B / (|A| * |B|); returns 0.0 if either norm is zero."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)
