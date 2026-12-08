"""Part B, Part C, Part D & Part E — FastAPI application for the Amul Parlour Pre-Order Desk."""
from datetime import date
import json
import logging
import os
from pathlib import Path
import time

from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    File,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status as http_status,
)
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

import mock_desk_ai
from app.config import NOTIFY_LOG, TOKEN_MINUTES, UPLOAD_DIR
from app.database import get_db
from app.deps import get_current_user, require_roles
from app.models import Complaint, Order, OrderItem, Parlour, Product, User
from app.schemas import (
    ComplaintCreateRequest,
    ComplaintOut,
    DocumentUploadOut,
    LoginRequest,
    OrderCreateRequest,
    OrderItemOut,
    OrderOut,
    OrderStatusUpdate,
    ParlourAnalyticsOut,
    RegisterRequest,
    SimilarComplaintOut,
    TokenResponse,
    TriagePriority,
    UserOut,
)
from app.security import create_access_token, hash_password, verify_password
from app.triage import cosine_similarity, triage_complaint

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("amul_desk")

ALLOWED_STATUS_MOVES: dict[str, set[str]] = {
    "placed": {"accepted", "cancelled"},
    "accepted": {"preparing", "cancelled"},
    "preparing": {"ready"},
    "ready": {"collected"},
    "collected": set(),
    "cancelled": set(),
}

app = FastAPI(title="Amul Parlour Pre-Order Desk")


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """Strip password values from 422 validation responses."""
    sanitized = []
    for err in exc.errors():
        err_copy = dict(err)
        loc = err_copy.get("loc", ())
        if any(str(part) == "password" for part in loc):
            err_copy.pop("input", None)
        sanitized.append(err_copy)
    return JSONResponse(
        status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"detail": jsonable_encoder(sanitized)},
    )


@app.middleware("http")
async def timing_and_logging_middleware(request: Request, call_next):
    """Measure request latency, attach x-process-time header, and log one line per request."""
    start = time.perf_counter()
    response = await call_next(request)
    elapsed = time.perf_counter() - start
    response.headers["x-process-time"] = f"{elapsed:.6f}"
    logger.info(
        "%s %s %d %.3fms",
        request.method,
        request.url.path,
        response.status_code,
        elapsed * 1000.0,
    )
    return response


# Registered after @app.middleware("http") so CORSMiddleware is outermost
# and CORS pre-flight responses bypass timing middleware.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5500", "http://127.0.0.1:5500"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)


def _serialize_order(order: Order) -> OrderOut:
    sorted_items = sorted(order.items, key=lambda item: item.product_id)
    return OrderOut(
        id=order.id,
        customer_id=order.customer_id,
        parlour_id=order.parlour_id,
        pickup_slot=order.pickup_slot,
        status=order.status,
        placed_on=order.placed_on,
        total_inr=order.total_inr,
        items=[
            OrderItemOut(
                product_id=item.product_id,
                name=item.product.name,
                quantity=item.quantity,
                unit_price_inr=item.unit_price_inr,
            )
            for item in sorted_items
        ],
    )


def _write_ready_notification(order_id: int, customer_email: str) -> None:
    log_path = Path(NOTIFY_LOG)
    if log_path.parent and str(log_path.parent) != ".":
        log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(f"ORDER {order_id} READY notify {customer_email}\n")


# --- Part B: Auth & Users ---


@app.post("/auth/register", response_model=UserOut, status_code=http_status.HTTP_201_CREATED)
def register(body: RegisterRequest, db: Session = Depends(get_db)):
    existing = db.query(User).filter(User.email == body.email).first()
    if existing is not None:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="Email already registered",
        )
    user = User(
        full_name=body.full_name,
        email=body.email,
        hashed_password=hash_password(body.password),
        role="customer",
        parlour_id=None,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return UserOut(
        id=user.id,
        full_name=user.full_name,
        email=user.email,
        role=user.role,
        parlour_id=user.parlour_id,
    )


@app.post("/auth/login", response_model=TokenResponse)
def login(body: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == body.email.lower()).first()
    if user is None or not verify_password(body.password, user.hashed_password):
        raise HTTPException(
            status_code=http_status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    token = create_access_token(user.id, user.role)
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        expires_in=TOKEN_MINUTES * 60,
    )


@app.get("/users/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    return UserOut(
        id=current_user.id,
        full_name=current_user.full_name,
        email=current_user.email,
        role=current_user.role,
        parlour_id=current_user.parlour_id,
    )


# --- Part C: Orders, Stock, Analytics, Documents ---


@app.post("/orders", response_model=OrderOut, status_code=http_status.HTTP_201_CREATED)
def create_order(
    body: OrderCreateRequest,
    current_user: User = Depends(require_roles("customer")),
    db: Session = Depends(get_db),
):
    parlour = db.get(Parlour, body.parlour_id)
    if parlour is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Parlour not found")

    resolved_lines: list[tuple[Product, int]] = []
    for line in body.items:
        product = db.get(Product, line.product_id)
        if product is None:
            raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Product not found")
        if product.parlour_id != body.parlour_id:
            raise HTTPException(
                status_code=http_status.HTTP_400_BAD_REQUEST,
                detail="Product does not belong to the requested parlour",
            )
        if line.quantity > product.stock:
            raise HTTPException(
                status_code=http_status.HTTP_409_CONFLICT,
                detail="Insufficient stock",
            )
        resolved_lines.append((product, line.quantity))

    total_inr = sum(product.price_inr * qty for product, qty in resolved_lines)
    order = Order(
        customer_id=current_user.id,
        parlour_id=body.parlour_id,
        pickup_slot=body.pickup_slot,
        status="placed",
        placed_on=date.today().isoformat(),
        total_inr=total_inr,
    )
    db.add(order)
    db.flush()

    for product, qty in resolved_lines:
        product.stock -= qty
        db.add(
            OrderItem(
                order_id=order.id,
                product_id=product.id,
                quantity=qty,
                unit_price_inr=product.price_inr,
            )
        )

    db.commit()
    db.refresh(order)
    loaded = (
        db.query(Order)
        .options(joinedload(Order.items).joinedload(OrderItem.product))
        .filter(Order.id == order.id)
        .one()
    )
    return _serialize_order(loaded)


@app.get("/orders", response_model=list[OrderOut])
def list_orders(
    status: str | None = None,
    limit: int = Query(20, ge=1, le=100),
    skip: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Order).options(joinedload(Order.items).joinedload(OrderItem.product))
    if current_user.role == "customer":
        query = query.filter(Order.customer_id == current_user.id)
    elif current_user.role == "parlour_manager":
        query = query.filter(Order.parlour_id == current_user.parlour_id)

    if status is not None:
        query = query.filter(Order.status == status)

    orders = query.order_by(Order.id.desc()).offset(skip).limit(limit).all()
    return [_serialize_order(o) for o in orders]


@app.get("/orders/{order_id}", response_model=OrderOut)
def get_order(
    order_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    order = (
        db.query(Order)
        .options(joinedload(Order.items).joinedload(OrderItem.product))
        .filter(Order.id == order_id)
        .first()
    )
    if order is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Order not found")
    if current_user.role == "customer" and order.customer_id != current_user.id:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Order not found")
    if current_user.role == "parlour_manager" and order.parlour_id != current_user.parlour_id:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Order not found")
    return _serialize_order(order)


@app.patch("/orders/{order_id}/status", response_model=OrderOut)
def update_order_status(
    order_id: int,
    body: OrderStatusUpdate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    order = (
        db.query(Order)
        .options(joinedload(Order.items).joinedload(OrderItem.product), joinedload(Order.customer))
        .filter(Order.id == order_id)
        .first()
    )
    if order is None or (current_user.role == "customer" and order.customer_id != current_user.id):
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Order not found")

    if current_user.role == "customer" and body.status != "cancelled":
        raise HTTPException(status_code=http_status.HTTP_403_FORBIDDEN, detail="Access Denied")

    if current_user.role == "parlour_manager" and order.parlour_id != current_user.parlour_id:
        raise HTTPException(status_code=http_status.HTTP_403_FORBIDDEN, detail="Access Denied")

    if current_user.role == "customer" and body.status == "cancelled" and order.status != "placed":
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="Only placed orders can be cancelled by customer",
        )

    if body.status not in ALLOWED_STATUS_MOVES.get(order.status, set()):
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=f"Cannot transition order from {order.status} to {body.status}",
        )

    if body.status == "cancelled":
        for item in order.items:
            item.product.stock += item.quantity

    order.status = body.status
    db.commit()
    db.refresh(order)

    if body.status == "ready":
        background_tasks.add_task(_write_ready_notification, order.id, order.customer.email)

    return _serialize_order(order)


@app.get("/admin/analytics/parlours", response_model=list[ParlourAnalyticsOut])
def admin_parlour_analytics(
    current_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(
            Parlour.id,
            Parlour.name,
            func.count(Order.id).label("completed_orders"),
            func.coalesce(func.sum(Order.total_inr), 0).label("completed_revenue_inr"),
            func.avg(Order.total_inr).label("avg_order_value_inr"),
        )
        .outerjoin(
            Order,
            (Order.parlour_id == Parlour.id) & (Order.status == "collected"),
        )
        .group_by(Parlour.id, Parlour.name)
        .order_by(func.coalesce(func.sum(Order.total_inr), 0).desc(), Parlour.id.asc())
        .all()
    )
    return [
        ParlourAnalyticsOut(
            parlour_id=row.id,
            name=row.name,
            completed_orders=int(row.completed_orders),
            completed_revenue_inr=int(row.completed_revenue_inr),
            avg_order_value_inr=(
                round(float(row.avg_order_value_inr), 1)
                if row.completed_orders > 0 and row.avg_order_value_inr is not None
                else None
            ),
        )
        for row in rows
    ]


def _check_parlour_document_access(parlour_id: int, current_user: User, db: Session) -> Parlour:
    parlour = db.get(Parlour, parlour_id)
    if parlour is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Parlour not found")
    if current_user.role == "parlour_manager" and current_user.parlour_id != parlour_id:
        raise HTTPException(status_code=http_status.HTTP_403_FORBIDDEN, detail="Access Denied")
    return parlour


def _safe_filename(raw_name: str) -> str:
    safe_name = os.path.basename((raw_name or "").replace("\\", "/"))
    if not safe_name or safe_name in {".", ".."}:
        raise HTTPException(status_code=http_status.HTTP_400_BAD_REQUEST, detail="Invalid filename")
    return safe_name


@app.post(
    "/parlours/{parlour_id}/documents",
    response_model=DocumentUploadOut,
    status_code=http_status.HTTP_201_CREATED,
)
async def upload_parlour_document(
    parlour_id: int,
    file: UploadFile = File(...),
    current_user: User = Depends(require_roles("parlour_manager", "admin")),
    db: Session = Depends(get_db),
):
    _check_parlour_document_access(parlour_id, current_user, db)
    safe_name = _safe_filename(file.filename or "")

    target_dir = Path(UPLOAD_DIR) / f"parlour_{parlour_id}"
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / safe_name

    content = await file.read()
    target_path.write_bytes(content)
    return DocumentUploadOut(filename=safe_name, size=len(content))


@app.get("/parlours/{parlour_id}/documents/{name}")
def download_parlour_document(
    parlour_id: int,
    name: str,
    current_user: User = Depends(require_roles("parlour_manager", "admin")),
    db: Session = Depends(get_db),
):
    _check_parlour_document_access(parlour_id, current_user, db)
    safe_name = _safe_filename(name)

    target_dir = (Path(UPLOAD_DIR) / f"parlour_{parlour_id}").resolve()
    target_path = (target_dir / safe_name).resolve()
    if target_path.parent != target_dir or not target_path.is_file():
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Document not found")
    return FileResponse(target_path)


# --- Part D: Complaints & Similarity Search ---


@app.post("/complaints", response_model=ComplaintOut, status_code=http_status.HTTP_201_CREATED)
def create_complaint(
    body: ComplaintCreateRequest,
    current_user: User = Depends(require_roles("customer")),
    db: Session = Depends(get_db),
):
    parlour = db.get(Parlour, body.parlour_id)
    if parlour is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Parlour not found")

    triage_res, needs_review = triage_complaint(body.text)
    embedding = mock_desk_ai.mock_embed(body.text)

    complaint = Complaint(
        customer_id=current_user.id,
        parlour_id=body.parlour_id,
        text=body.text,
        true_category=None,
        true_priority=None,
        created_on=date.today().isoformat(),
        category=triage_res.category.value,
        priority=triage_res.priority.value,
        sentiment=triage_res.sentiment.value,
        summary=triage_res.summary,
        needs_review=needs_review,
        embedding=json.dumps(embedding),
    )
    db.add(complaint)
    db.commit()
    db.refresh(complaint)
    return ComplaintOut(
        id=complaint.id,
        parlour_id=complaint.parlour_id,
        text=complaint.text,
        category=complaint.category,
        priority=complaint.priority,
        sentiment=complaint.sentiment,
        summary=complaint.summary,
        needs_review=complaint.needs_review,
    )


@app.get("/complaints", response_model=list[ComplaintOut])
def list_complaints(
    priority: TriagePriority | None = None,
    current_user: User = Depends(require_roles("parlour_manager", "admin")),
    db: Session = Depends(get_db),
):
    query = db.query(Complaint)
    if current_user.role == "parlour_manager":
        query = query.filter(Complaint.parlour_id == current_user.parlour_id)
    if priority is not None:
        query = query.filter(Complaint.priority == priority.value)
    rows = query.order_by(Complaint.id.asc()).all()
    return [
        ComplaintOut(
            id=c.id,
            parlour_id=c.parlour_id,
            text=c.text,
            category=c.category,
            priority=c.priority,
            sentiment=c.sentiment,
            summary=c.summary,
            needs_review=c.needs_review,
        )
        for c in rows
    ]


@app.get("/complaints/similar", response_model=list[SimilarComplaintOut])
def similar_complaints(
    q: str = Query(..., min_length=3),
    k: int = Query(3, ge=1, le=10),
    current_user: User = Depends(require_roles("parlour_manager", "admin")),
    db: Session = Depends(get_db),
):
    q_vec = mock_desk_ai.mock_embed(q)
    query = db.query(Complaint)
    if current_user.role == "parlour_manager":
        query = query.filter(Complaint.parlour_id == current_user.parlour_id)
    rows = query.all()

    scored: list[tuple[float, int, str]] = []
    for c in rows:
        emb = json.loads(c.embedding)
        score = round(cosine_similarity(q_vec, emb), 6)
        scored.append((score, c.id, c.text))

    scored.sort(key=lambda item: (-item[0], item[1]))
    return [
        SimilarComplaintOut(id=cid, score=score, text=text)
        for score, cid, text in scored[:k]
    ]


# --- Part E: Web Console ---
app.mount("/console", StaticFiles(directory="static", html=True), name="console")
