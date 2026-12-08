"""Offline, deterministic stand-in for an LLM API and an embedding API.
No key, no account, no network. Standard library only."""
import json, re, zlib

CATEGORY_KEYWORDS = [               # checked in this order; first match wins
    ("hygiene", ["hair", "insect", "flies", "dirty", "unclean", "cockroach"]),
    ("billing", ["charged", "bill", "billed", "refund", "overcharged"]),
    ("delay", ["waited", "waiting", "late", "slot", "long time", "hour"]),
    ("staff", ["rude", "rudely", "staff", "dismissive", "ignored"]),
    ("quality", ["sour", "stale", "smell", "watery", "soft", "flat", "fresh"]),
]
P1_WORDS = ["hair", "insect", "flies", "health", "sick", "expired"]
P2_WORDS = ["charged", "bill", "billed", "refund", "sour", "stale", "smell", "replacement"]
NEGATIVE = ["sour", "stale", "rude", "rudely", "dirty", "unclean", "ignored", "dismissive", "waited", "waiting",
            "charged", "higher", "poor", "never", "odd", "watery", "flat", "soft", "greasy", "insect", "hair", "flies"]
STOPWORDS = {"the", "a", "an", "and", "of", "to", "in", "my", "i", "was", "is", "it", "for", "at", "on", "me",
             "this", "that", "with", "not", "so", "be", "had", "have", "were", "than", "when", "but", "or"}
EMBED_DIM = 256

def _words(text):
    return re.findall(r"[a-z]+", text.lower())

def mock_chat(messages):
    """messages: list of {"role": "system"|"user"|"assistant", "content": str}.
    The complaint text is the FIRST user message. Returns a JSON string, like a real chat API."""
    text = next(m["content"] for m in messages if m["role"] == "user")
    words = _words(text)
    category = "other"
    for cat, kws in CATEGORY_KEYWORDS:
        if any(k in text.lower() for k in kws):
            category = cat
            break
    if any(w in words for w in P1_WORDS):
        priority = "P1"
    elif any(w in words for w in P2_WORDS):
        priority = "P2"
    else:
        priority = "P3"
    neg = sum(1 for w in words if w in NEGATIVE)
    sentiment = "negative" if neg >= 1 else "neutral"
    summary = " ".join(text.split()[:12])
    if "#glitch" in text and len(messages) <= 2:        # first attempt only: out-of-schema priority
        priority = "P9"
    return json.dumps({"category": category, "priority": priority,
                       "sentiment": sentiment, "summary": summary})

def mock_embed(text):
    """Hashing bag-of-words embedding: EMBED_DIM floats, deterministic across runs and machines."""
    vec = [0.0] * EMBED_DIM
    for w in _words(text):
        if w not in STOPWORDS:
            vec[zlib.crc32(w.encode("utf-8")) % EMBED_DIM] += 1.0
    return vec
