"""Part B, Part C & Part D — Pydantic schemas for requests, responses, and triage validation."""
import re
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
VALID_SLOTS = {"09:00", "11:00", "13:00", "16:00", "18:00"}


class RegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=80)
    email: str
    password: str = Field(..., min_length=8, max_length=64)

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        if not EMAIL_REGEX.match(v):
            raise ValueError("Invalid email address")
        return v.lower()

    @field_validator("password")
    @classmethod
    def validate_password_bytes(cls, v: str) -> str:
        if len(v.encode("utf-8")) > 72:
            raise ValueError("Password must be at most 72 UTF-8 bytes")
        return v


class LoginRequest(BaseModel):
    email: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class UserOut(BaseModel):
    id: int
    full_name: str
    email: str
    role: str
    parlour_id: int | None


class OrderItemIn(BaseModel):
    product_id: int
    quantity: int = Field(..., ge=1, le=5)


class OrderCreateRequest(BaseModel):
    parlour_id: int
    pickup_slot: str
    items: list[OrderItemIn] = Field(..., min_length=1, max_length=6)

    @field_validator("pickup_slot")
    @classmethod
    def validate_slot(cls, v: str) -> str:
        if v not in VALID_SLOTS:
            raise ValueError(f"pickup_slot must be one of {sorted(VALID_SLOTS)}")
        return v

    @field_validator("items")
    @classmethod
    def validate_unique_products(cls, v: list[OrderItemIn]) -> list[OrderItemIn]:
        seen = set()
        for item in v:
            if item.product_id in seen:
                raise ValueError("Duplicate product_id in items")
            seen.add(item.product_id)
        return v


class OrderItemOut(BaseModel):
    product_id: int
    name: str
    quantity: int
    unit_price_inr: int


class OrderOut(BaseModel):
    id: int
    customer_id: int
    parlour_id: int
    pickup_slot: str
    status: str
    placed_on: str
    total_inr: int
    items: list[OrderItemOut]


class OrderStatusUpdate(BaseModel):
    status: Literal["accepted", "preparing", "ready", "collected", "cancelled"]


class ParlourAnalyticsOut(BaseModel):
    parlour_id: int
    name: str
    completed_orders: int
    completed_revenue_inr: int
    avg_order_value_inr: float | None


class DocumentUploadOut(BaseModel):
    filename: str
    size: int


class TriageCategory(str, Enum):
    quality = "quality"
    delay = "delay"
    billing = "billing"
    staff = "staff"
    hygiene = "hygiene"
    other = "other"


class TriagePriority(str, Enum):
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"


class TriageSentiment(str, Enum):
    negative = "negative"
    neutral = "neutral"
    positive = "positive"


class ComplaintTriage(BaseModel):
    category: TriageCategory
    priority: TriagePriority
    sentiment: TriageSentiment
    summary: str = Field(..., min_length=3, max_length=200)


class ComplaintCreateRequest(BaseModel):
    parlour_id: int
    text: str = Field(..., min_length=10, max_length=500)


class ComplaintOut(BaseModel):
    id: int
    parlour_id: int
    text: str
    category: str
    priority: str
    sentiment: str
    summary: str
    needs_review: bool


class SimilarComplaintOut(BaseModel):
    id: int
    score: float
    text: str
