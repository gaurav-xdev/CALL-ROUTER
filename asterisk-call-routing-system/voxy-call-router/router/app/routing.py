from __future__ import annotations

import datetime as dt
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .logging_config import get_logger
from .models import CallLog, DestinationHealth, RoutingRule
from .rules import rule_matches
from .schemas import RouteRequest, RouteResponse

logger = get_logger("voxy.routing")


def is_circuit_open(db: Session, destination: str, now: dt.datetime) -> bool:
    health = db.get(DestinationHealth, destination)
    if not health or not health.open_until:
        return False
    open_until = health.open_until
    if open_until.tzinfo is None:
        open_until = open_until.replace(tzinfo=dt.timezone.utc)
    return now < open_until


def record_call_result(db: Session, destination: str, success: bool) -> None:
    now = dt.datetime.now(dt.timezone.utc)
    health = db.get(DestinationHealth, destination)
    if not health:
        health = DestinationHealth(destination=destination, consecutive_failures=0)
        db.add(health)

    if success:
        health.consecutive_failures = 0
        health.open_until = None
    else:
        health.consecutive_failures += 1
        if health.consecutive_failures >= settings.circuit_failure_threshold:
            health.open_until = now + dt.timedelta(seconds=settings.circuit_open_seconds)
            logger.warning(
                "circuit_breaker_open",
                extra={"destination": destination, "failures": health.consecutive_failures},
            )
    db.commit()


def decide_route(db: Session, request: RouteRequest) -> RouteResponse:
    started = time.perf_counter()
    now = request.timestamp or dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)

    response: RouteResponse
    error: str | None = None

    try:
        stmt = (
            select(RoutingRule)
            .where(RoutingRule.enabled.is_(True))
            .order_by(RoutingRule.priority.desc(), RoutingRule.id.asc())
        )
        rules = db.execute(stmt).scalars().all()

        matched: RoutingRule | None = None
        for rule in rules:
            if rule_matches(rule, request, now):
                matched = rule
                break

        if matched:
            destination = matched.destination
            fallback = matched.fallback_destination or settings.default_fallback_destination
            matched_rule_name = matched.name
        else:
            destination = settings.default_destination
            fallback = settings.default_fallback_destination
            matched_rule_name = "default-route"

        # Circuit breaker: if the primary destination is currently "open",
        # jump straight to the fallback so we don't send another call into a
        # known-bad destination.
        if is_circuit_open(db, destination, now):
            logger.info(
                "circuit_open_redirect", extra={"destination": destination, "fallback": fallback}
            )
            destination = fallback

        response = RouteResponse(
            action="dial",
            destination=destination,
            matched_rule=matched_rule_name,
            fallback=fallback,
        )
    except Exception as exc:  # noqa: BLE001 - must never raise; Asterisk needs a decision
        error = str(exc)
        logger.error("routing_decision_failed", extra={"error": error}, exc_info=True)
        response = RouteResponse(
            action="dial",
            destination=settings.default_destination,
            matched_rule="error-default",
            fallback=settings.default_fallback_destination,
            reason="routing_engine_error",
        )

    latency_ms = (time.perf_counter() - started) * 1000

    try:
        db.add(
            CallLog(
                call_id=request.call_id,
                caller_number=request.caller_number,
                called_number=request.called_number,
                source_ip=request.source_ip,
                city=request.city,
                area=request.area,
                matched_rule=response.matched_rule,
                action=response.action,
                destination=response.destination,
                fallback_destination=response.fallback,
                latency_ms=latency_ms,
                error=error,
            )
        )
        db.commit()
    except Exception:  # noqa: BLE001 - logging must never break routing
        db.rollback()
        logger.error("call_log_write_failed", exc_info=True)

    logger.info(
        "routing_decision",
        extra={
            "call_id": request.call_id,
            "caller_number": request.caller_number,
            "matched_rule": response.matched_rule,
            "destination": response.destination,
            "fallback": response.fallback,
            "latency_ms": round(latency_ms, 2),
        },
    )

    return response
