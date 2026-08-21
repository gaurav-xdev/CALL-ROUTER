"""Deterministic rule matching.

Every function here is pure (no I/O, no randomness) so the same input always
produces the same result - a hard requirement for predictable call routing.
"""
from __future__ import annotations

import datetime as dt
import fnmatch
import ipaddress
import re

from .models import RoutingRule
from .schemas import RouteRequest

_DAY_KEYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def _normalize_number(value: str) -> str:
    return re.sub(r"[^\d+]", "", value or "")


def match_caller_number(rule_value: str, caller_number: str | None) -> bool:
    if not caller_number:
        return False
    caller_number = _normalize_number(caller_number)
    if rule_value.startswith("regex:"):
        pattern = rule_value[len("regex:") :]
        return re.fullmatch(pattern, caller_number) is not None
    if any(ch in rule_value for ch in "*?["):
        # Wildcard patterns are matched as-authored (e.g. "+9199*") - do not
        # strip the wildcard characters during normalization.
        return fnmatch.fnmatch(caller_number, rule_value)
    return caller_number == _normalize_number(rule_value)


def match_source_ip(rule_value: str, source_ip: str | None) -> bool:
    """Only meaningful when the call genuinely arrived over SIP and Asterisk
    reported the real signaling source IP (CHANNEL(pjsip,remote_addr)).
    Ordinary PSTN calls will not have a trustworthy source_ip."""
    if not source_ip:
        return False
    try:
        candidate = ipaddress.ip_address(source_ip)
    except ValueError:
        return False
    try:
        if "/" in rule_value:
            network = ipaddress.ip_network(rule_value, strict=False)
            return candidate in network
        return candidate == ipaddress.ip_address(rule_value)
    except ValueError:
        return False


def match_sip_header(header_name: str | None, rule_value: str, headers: dict[str, str]) -> bool:
    """Only matches headers actually supplied by the SIP provider/peer. We
    never invent header values."""
    if not header_name:
        return False
    # header lookups are case-insensitive per SIP semantics
    lowered = {k.lower(): v for k, v in (headers or {}).items()}
    actual = lowered.get(header_name.lower())
    if actual is None:
        return False
    if any(ch in rule_value for ch in "*?["):
        return fnmatch.fnmatch(actual, rule_value)
    return actual.strip().lower() == rule_value.strip().lower()


def match_city_area(rule_value: str, provided_value: str | None) -> bool:
    """Only matches when the provider/metadata genuinely supplied a city/area.
    Never inferred from an arbitrary internet IP address."""
    if not provided_value:
        return False
    return provided_value.strip().lower() == rule_value.strip().lower()


def match_time_window(extra: dict, at: dt.datetime) -> bool:
    """Optional time/day constraint layered on top of any rule type. If a
    rule defines no time window, it is always considered "in window"."""
    days = extra.get("days")
    time_start = extra.get("time_start")
    time_end = extra.get("time_end")

    if not days and not time_start and not time_end:
        return True

    local = at
    if days:
        day_key = _DAY_KEYS[local.weekday()]
        if day_key not in [d.lower() for d in days]:
            return False

    if time_start and time_end:
        try:
            start_h, start_m = (int(x) for x in time_start.split(":"))
            end_h, end_m = (int(x) for x in time_end.split(":"))
        except (ValueError, AttributeError):
            return True  # malformed window config - fail open on time, not on routing
        start_minutes = start_h * 60 + start_m
        end_minutes = end_h * 60 + end_m
        now_minutes = local.hour * 60 + local.minute
        if start_minutes <= end_minutes:
            return start_minutes <= now_minutes <= end_minutes
        # window wraps past midnight, e.g. 22:00 -> 06:00
        return now_minutes >= start_minutes or now_minutes <= end_minutes

    return True


def rule_matches(rule: RoutingRule, request: RouteRequest, now: dt.datetime) -> bool:
    if not rule.enabled:
        return False

    if not match_time_window(rule.extra or {}, now):
        return False

    if rule.rule_type == "caller_number":
        return match_caller_number(rule.match_value, request.caller_number)
    if rule.rule_type == "source_ip":
        return match_source_ip(rule.match_value, request.source_ip)
    if rule.rule_type == "sip_header":
        header_name = (rule.extra or {}).get("header_name")
        return match_sip_header(header_name, rule.match_value, request.sip_headers)
    if rule.rule_type == "city":
        return match_city_area(rule.match_value, request.city)
    if rule.rule_type == "area":
        return match_city_area(rule.match_value, request.area)
    return False
