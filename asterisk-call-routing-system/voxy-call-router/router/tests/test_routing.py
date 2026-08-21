"""Automated tests for the Voxy routing engine and API.

Run with:  cd router && pip install -r requirements.txt && pytest -v
Uses an isolated in-memory SQLite database per test - never touches the
production database.
"""
from __future__ import annotations

import datetime as dt
import os

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("ADMIN_API_KEY", "test-admin-key")
os.environ.setdefault("ROUTER_API_KEY", "test-router-key")
os.environ.setdefault("DEFAULT_DESTINATION", "PJSIP/default-endpoint")
os.environ.setdefault("DEFAULT_FALLBACK_DESTINATION", "PJSIP/voicemail-endpoint")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import database as database_module
from app import routing as routing_module
from app.database import Base
from app.main import app, require_router_key
from app.models import DestinationHealth, RoutingRule
from app.rules import match_caller_number, match_city_area, match_source_ip, rule_matches
from app.schemas import RouteRequest


# ---------------------------------------------------------------------------
# Fixtures: isolated in-memory DB shared across a single test via StaticPool
# ---------------------------------------------------------------------------
@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSessionLocal()
    yield session
    session.close()


@pytest.fixture()
def client(db_session):
    def _override_get_db():
        yield db_session

    app.dependency_overrides[database_module.get_db] = _override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


ROUTER_HEADERS = {"X-API-Key": "test-router-key"}
ADMIN_HEADERS = {"X-API-Key": "test-admin-key"}


def _make_rule(**overrides) -> RoutingRule:
    defaults = dict(
        name="test-rule",
        rule_type="caller_number",
        match_value="+15550001111",
        destination="PJSIP/dest-a",
        fallback_destination="PJSIP/fallback-a",
        priority=10,
        enabled=True,
        extra={},
    )
    defaults.update(overrides)
    return RoutingRule(**defaults)


# ---------------------------------------------------------------------------
# Unit tests: pure matching functions
# ---------------------------------------------------------------------------
def test_caller_number_exact_match():
    assert match_caller_number("+15550001111", "+15550001111") is True
    assert match_caller_number("+15550001111", "+15550009999") is False


def test_caller_number_glob_match():
    assert match_caller_number("+9199*", "+919912345678") is True
    assert match_caller_number("+9199*", "+911234567890") is False


def test_source_ip_exact_and_cidr():
    assert match_source_ip("203.0.113.10", "203.0.113.10") is True
    assert match_source_ip("203.0.113.0/24", "203.0.113.55") is True
    assert match_source_ip("203.0.113.0/24", "198.51.100.1") is False
    # Missing/untrustworthy source IP (typical of plain PSTN) never matches
    assert match_source_ip("203.0.113.10", None) is False


def test_city_metadata_match_is_exact_and_case_insensitive():
    assert match_city_area("Mumbai", "mumbai") is True
    assert match_city_area("Mumbai", "Delhi") is False
    # Never invent geolocation - absent metadata never matches
    assert match_city_area("Mumbai", None) is False


def test_disabled_rule_never_matches():
    rule = _make_rule(enabled=False)
    req = RouteRequest(call_id="c1", caller_number="+15550001111")
    assert rule_matches(rule, req, dt.datetime.now(dt.timezone.utc)) is False


def test_time_window_constraint():
    rule = _make_rule(extra={"days": ["mon", "tue", "wed", "thu", "fri"], "time_start": "09:00", "time_end": "17:00"})
    req = RouteRequest(call_id="c1", caller_number="+15550001111")
    monday_noon = dt.datetime(2024, 1, 1, 12, 0, tzinfo=dt.timezone.utc)  # Jan 1 2024 was a Monday
    saturday_noon = dt.datetime(2024, 1, 6, 12, 0, tzinfo=dt.timezone.utc)
    monday_late = dt.datetime(2024, 1, 1, 20, 0, tzinfo=dt.timezone.utc)
    assert rule_matches(rule, req, monday_noon) is True
    assert rule_matches(rule, req, saturday_noon) is False
    assert rule_matches(rule, req, monday_late) is False


# ---------------------------------------------------------------------------
# Integration tests: full decide_route() against a real (in-memory) DB
# ---------------------------------------------------------------------------
def test_priority_ordering_picks_highest_priority_first(db_session):
    db_session.add(_make_rule(name="low", priority=10, match_value="+15550001111", destination="PJSIP/low"))
    db_session.add(_make_rule(name="high", priority=100, match_value="+15550001111", destination="PJSIP/high"))
    db_session.commit()

    req = RouteRequest(call_id="c1", caller_number="+15550001111")
    result = routing_module.decide_route(db_session, req)
    assert result.matched_rule == "high"
    assert result.destination == "PJSIP/high"


def test_default_route_when_nothing_matches(db_session):
    db_session.add(_make_rule(match_value="+10000000000"))
    db_session.commit()

    req = RouteRequest(call_id="c2", caller_number="+19999999999")
    result = routing_module.decide_route(db_session, req)
    assert result.matched_rule == "default-route"
    assert result.destination == "PJSIP/default-endpoint"


def test_fallback_used_when_circuit_open(db_session):
    rule = _make_rule(destination="PJSIP/flaky", fallback_destination="PJSIP/safe")
    db_session.add(rule)
    db_session.commit()

    # simulate 3 consecutive failures to open the circuit
    for _ in range(3):
        routing_module.record_call_result(db_session, "PJSIP/flaky", success=False)

    req = RouteRequest(call_id="c3", caller_number="+15550001111")
    result = routing_module.decide_route(db_session, req)
    assert result.destination == "PJSIP/safe"
    assert result.matched_rule == "test-rule"  # the rule still matched, just redirected


def test_circuit_recovers_after_success(db_session):
    db_session.add(DestinationHealth(destination="PJSIP/flaky", consecutive_failures=5))
    db_session.commit()
    routing_module.record_call_result(db_session, "PJSIP/flaky", success=True)
    health = db_session.get(DestinationHealth, "PJSIP/flaky")
    assert health.consecutive_failures == 0
    assert health.open_until is None


def test_database_failure_still_returns_default_route(db_session, monkeypatch):
    def _boom(*args, **kwargs):
        raise RuntimeError("simulated database outage")

    monkeypatch.setattr(db_session, "execute", _boom, raising=False)
    req = RouteRequest(call_id="c4", caller_number="+15550001111")
    result = routing_module.decide_route(db_session, req)
    assert result.matched_rule == "error-default"
    assert result.destination == "PJSIP/default-endpoint"
    assert result.reason == "routing_engine_error"


# ---------------------------------------------------------------------------
# API-level tests
# ---------------------------------------------------------------------------
def test_api_route_requires_auth(client):
    resp = client.post("/api/v1/route", json={"call_id": "c5", "caller_number": "+15550001111"})
    assert resp.status_code == 401


def test_api_route_happy_path(client):
    resp = client.post(
        "/api/v1/route",
        headers=ROUTER_HEADERS,
        json={"call_id": "c6", "caller_number": "+15550001111", "called_number": "+18005551234"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["action"] == "dial"
    assert body["destination"]
    assert body["matched_rule"]


def test_api_route_malformed_request_returns_422(client):
    resp = client.post("/api/v1/route", headers=ROUTER_HEADERS, json={"caller_number": "+15550001111"})
    assert resp.status_code == 422


def test_api_rules_crud_requires_admin_auth(client):
    resp = client.get("/api/v1/rules")
    assert resp.status_code == 401

    resp = client.post(
        "/api/v1/rules",
        headers=ADMIN_HEADERS,
        json={
            "name": "api-created",
            "rule_type": "caller_number",
            "match_value": "+15551234567",
            "destination": "PJSIP/api-dest",
            "priority": 50,
            "enabled": True,
        },
    )
    assert resp.status_code == 201
    rule_id = resp.json()["id"]

    resp = client.put(
        f"/api/v1/rules/{rule_id}",
        headers=ADMIN_HEADERS,
        json={"enabled": False},
    )
    assert resp.status_code == 200
    assert resp.json()["enabled"] is False

    resp = client.delete(f"/api/v1/rules/{rule_id}", headers=ADMIN_HEADERS)
    assert resp.status_code == 204


def test_health_and_ready_endpoints(client):
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200


def test_routing_service_timeout_behavior_is_documented_in_dialplan():
    """The HTTP timeout itself is enforced by the Asterisk AGI adapter
    (asterisk/agi-bin/route_lookup.py), not by this service - a slow router
    must not be able to hang a live phone call. This test asserts the AGI
    script hard-codes a socket timeout so a reviewer can't silently remove it."""
    agi_path = os.path.join(
        os.path.dirname(__file__), "..", "..", "asterisk", "agi-bin", "route_lookup.py"
    )
    with open(agi_path, "r", encoding="utf-8") as fh:
        content = fh.read()
    assert "timeout=" in content
    assert "DEFAULT_DESTINATION" in content
