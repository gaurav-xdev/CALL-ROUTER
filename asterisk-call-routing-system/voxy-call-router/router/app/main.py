from __future__ import annotations

import datetime as dt
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .config import settings
from .database import get_db, init_db, session_scope
from .logging_config import configure_logging, get_logger
from .models import RoutingRule
from .routing import decide_route, record_call_result
from .schemas import (
    CallResultIn,
    RouteRequest,
    RouteResponse,
    RuleCreate,
    RuleOut,
    RuleUpdate,
)

configure_logging()
logger = get_logger("voxy.api")

ROUTE_REQUESTS = Counter("voxy_route_requests_total", "Total routing decisions served")
ROUTE_LATENCY = Histogram("voxy_route_latency_seconds", "Routing decision latency")
ROUTE_ERRORS = Counter("voxy_route_errors_total", "Routing decisions that hit an internal error")
RULE_MATCH_COUNTER = Counter(
    "voxy_route_matched_rule_total", "Routing decisions per matched rule", ["matched_rule"]
)

# Simple in-memory fixed-window rate limiter. This is a defense-in-depth
# measure; the primary rate limiting should happen at the Caddy/Nginx layer.
_request_log: dict[str, deque] = defaultdict(deque)


def _rate_limit(client_key: str) -> None:
    window_seconds = 60
    now = time.monotonic()
    dq = _request_log[client_key]
    while dq and now - dq[0] > window_seconds:
        dq.popleft()
    if len(dq) >= settings.rate_limit_per_minute:
        raise HTTPException(status_code=429, detail="rate limit exceeded")
    dq.append(now)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    with session_scope() as db:
        _seed_default_rule_if_empty(db)
    logger.info("startup_complete")
    yield
    logger.info("shutdown_complete")


def _seed_default_rule_if_empty(db: Session) -> None:
    count = db.execute(select(RoutingRule)).first()
    if count is None:
        db.add(
            RoutingRule(
                name="example-vip-caller",
                rule_type="caller_number",
                match_value="+91XXXXXXXXXX",
                destination="PJSIP/1000",
                fallback_destination=settings.default_fallback_destination,
                priority=100,
                enabled=False,
                extra={},
            )
        )
        db.commit()
        logger.info("seeded_example_rule")


app = FastAPI(
    title="Voxy Call Router",
    version="1.0.0",
    description="Deterministic inbound call-routing decision service for Asterisk.",
    lifespan=lifespan,
)


def require_admin_key(x_api_key: str | None = Header(default=None)) -> None:
    if not settings.require_auth:
        return
    if not settings.admin_api_key or x_api_key != settings.admin_api_key:
        raise HTTPException(status_code=401, detail="invalid or missing X-API-Key")


def require_router_key(x_api_key: str | None = Header(default=None)) -> None:
    if not settings.require_auth:
        return
    valid_keys = {settings.router_api_key, settings.admin_api_key}
    valid_keys.discard("")
    if not valid_keys or x_api_key not in valid_keys:
        raise HTTPException(status_code=401, detail="invalid or missing X-API-Key")


@app.get("/health")
def health() -> dict:
    """Liveness probe - process is up. Never touches the database so it
    cannot report unhealthy just because Postgres is briefly unavailable."""
    return {"status": "ok", "service": "voxy-router"}


@app.get("/ready")
def ready(db: Session = Depends(get_db)) -> dict:
    """Readiness probe - confirms the database connection actually works."""
    try:
        db.execute(text("SELECT 1"))
        return {"status": "ready"}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"database not ready: {exc}") from exc


@app.get("/metrics")
def metrics() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/api/v1/route", response_model=RouteResponse)
def route_call(
    payload: RouteRequest,
    request: Request,
    db: Session = Depends(get_db),
    _auth: None = Depends(require_router_key),
) -> RouteResponse:
    _rate_limit(request.client.host if request.client else "unknown")
    ROUTE_REQUESTS.inc()
    with ROUTE_LATENCY.time():
        result = decide_route(db, payload)
    if result.reason:
        ROUTE_ERRORS.inc()
    RULE_MATCH_COUNTER.labels(matched_rule=result.matched_rule).inc()
    return result


@app.post("/api/v1/call-result")
def call_result(
    payload: CallResultIn,
    db: Session = Depends(get_db),
    _auth: None = Depends(require_router_key),
) -> dict:
    success = payload.status == "ANSWERED"
    record_call_result(db, payload.destination, success)
    return {"status": "recorded"}


@app.get("/api/v1/rules", response_model=list[RuleOut])
def list_rules(db: Session = Depends(get_db), _auth: None = Depends(require_admin_key)):
    stmt = select(RoutingRule).order_by(RoutingRule.priority.desc(), RoutingRule.id.asc())
    return db.execute(stmt).scalars().all()


@app.post("/api/v1/rules", response_model=RuleOut, status_code=201)
def create_rule(
    payload: RuleCreate, db: Session = Depends(get_db), _auth: None = Depends(require_admin_key)
):
    rule = RoutingRule(
        name=payload.name,
        rule_type=payload.rule_type,
        match_value=payload.match_value,
        destination=payload.destination,
        fallback_destination=payload.fallback_destination,
        priority=payload.priority,
        enabled=payload.enabled,
        extra={
            "days": payload.days,
            "time_start": payload.time_start,
            "time_end": payload.time_end,
            "header_name": payload.header_name,
        },
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    logger.info("rule_created", extra={"rule_id": rule.id, "rule_name": rule.name})
    return rule


@app.put("/api/v1/rules/{rule_id}", response_model=RuleOut)
def update_rule(
    rule_id: int,
    payload: RuleUpdate,
    db: Session = Depends(get_db),
    _auth: None = Depends(require_admin_key),
):
    rule = db.get(RoutingRule, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="rule not found")

    data = payload.model_dump(exclude_unset=True)
    extra = dict(rule.extra or {})
    for key in ("days", "time_start", "time_end", "header_name"):
        if key in data:
            extra[key] = data.pop(key)
    rule.extra = extra

    for key, value in data.items():
        setattr(rule, key, value)

    db.commit()
    db.refresh(rule)
    logger.info("rule_updated", extra={"rule_id": rule.id})
    return rule


@app.delete("/api/v1/rules/{rule_id}", status_code=204)
def delete_rule(
    rule_id: int, db: Session = Depends(get_db), _auth: None = Depends(require_admin_key)
):
    rule = db.get(RoutingRule, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="rule not found")
    db.delete(rule)
    db.commit()
    logger.info("rule_deleted", extra={"rule_id": rule_id})
    return Response(status_code=204)
