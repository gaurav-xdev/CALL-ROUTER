#!/usr/bin/env python3
"""Voxy Asterisk AGI adapter.

This script is invoked by the dialplan as `AGI(route_lookup.py)`. It reads
call metadata Asterisk already extracted (caller ID, source IP, SIP headers),
calls the FastAPI routing service over HTTP with a strict timeout, and sets
channel variables with the routing decision.

CRITICAL FAILURE-SAFETY GUARANTEE:
This script must ALWAYS terminate quickly and ALWAYS set ROUTE_ACTION /
ROUTE_DESTINATION, even if:
  - the router service is completely down (connection refused)
  - the router service is hanging (socket timeout enforced below)
  - the router returns malformed/invalid JSON
  - any unexpected exception occurs
In every one of those cases we fall back to the DEFAULT_DESTINATION /
DEFAULT_FALLBACK_DESTINATION environment variables so Asterisk can keep the
call alive instead of hanging forever.

Only the Python standard library is used (urllib, json) so the Asterisk
container image does not need extra pip dependencies.
"""
import json
import os
import sys
import urllib.error
import urllib.request

AGI_IN = sys.stdin
AGI_OUT = sys.stdout


def agi_read_env() -> dict:
    """Reads the AGI environment block Asterisk sends on stdin at startup."""
    env = {}
    while True:
        line = AGI_IN.readline()
        if not line or line.strip() == "":
            break
        if ":" in line:
            key, _, value = line.partition(":")
            env[key.strip()] = value.strip()
    return env


def agi_command(cmd: str) -> str:
    AGI_OUT.write(cmd.strip() + "\n")
    AGI_OUT.flush()
    return AGI_IN.readline()


def agi_get_variable(name: str) -> str:
    response = agi_command(f'GET VARIABLE "{name}"')
    # Typical response: 200 result=1 (value)
    if "result=1" in response and "(" in response:
        return response.split("(", 1)[1].rsplit(")", 1)[0]
    return ""


def agi_set_variable(name: str, value: str) -> None:
    safe_value = (value or "").replace('"', "'")
    agi_command(f'SET VARIABLE "{name}" "{safe_value}"')


def agi_verbose(message: str, level: int = 1) -> None:
    safe_message = message.replace('"', "'")
    agi_command(f'VERBOSE "{safe_message}" {level}')


def build_headers_dict() -> dict:
    """Pulls whatever provider-supplied SIP headers were captured into
    channel variables SIP_HDR_1 .. SIP_HDR_N by the dialplan (see
    extensions_custom.conf, [sub-route-lookup]). We never invent headers
    that were not actually present on the inbound INVITE."""
    headers = {}
    raw_names = agi_get_variable("SIP_HDR_NAMES")
    if not raw_names:
        return headers
    for name in [n for n in raw_names.split(",") if n.strip()]:
        safe_var = "SIP_HDR_VAL_" + "".join(ch if ch.isalnum() else "_" for ch in name)
        value = agi_get_variable(safe_var)
        if value:
            headers[name] = value
    return headers


def main() -> None:
    agi_read_env()  # required to consume the AGI handshake, even if unused

    call_id = agi_get_variable("UNIQUEID") or agi_get_variable("CALL_ID") or "unknown"
    caller_number = agi_get_variable("CALLERID_NUM")
    called_number = agi_get_variable("EXTEN_DIALED") or agi_get_variable("CALLED_NUM")
    source_ip = agi_get_variable("SOURCE_IP")
    city = agi_get_variable("PROVIDER_CITY") or None
    area = agi_get_variable("PROVIDER_AREA") or None
    headers = build_headers_dict()

    default_destination = os.environ.get("DEFAULT_DESTINATION", "PJSIP/default-endpoint")
    default_fallback = os.environ.get("DEFAULT_FALLBACK_DESTINATION", "PJSIP/voicemail-endpoint")
    router_url = os.environ.get("ROUTER_API_URL", "http://127.0.0.1:8127").rstrip("/")
    router_api_key = os.environ.get("ROUTER_API_KEY", "")
    try:
        timeout_seconds = float(os.environ.get("ROUTER_TIMEOUT_SECONDS", "3"))
    except ValueError:
        timeout_seconds = 3.0

    payload = {
        "call_id": call_id,
        "caller_number": caller_number or None,
        "called_number": called_number or None,
        "source_ip": source_ip or None,
        "sip_headers": headers,
        "city": city,
        "area": area,
    }

    action = "dial"
    destination = default_destination
    fallback = default_fallback
    matched_rule = "agi-default-unreachable"

    try:
        request = urllib.request.Request(
            url=f"{router_url}/api/v1/route",
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-API-Key": router_api_key,
            },
        )
        with urllib.request.urlopen(request, timeout=timeout_seconds) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            action = body.get("action", "dial")
            destination = body.get("destination") or default_destination
            fallback = body.get("fallback") or default_fallback
            matched_rule = body.get("matched_rule", "unknown")
    except urllib.error.HTTPError as exc:
        agi_verbose(f"voxy-router HTTP error {exc.code}: falling back to default route", 2)
        matched_rule = f"agi-default-http-{exc.code}"
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        agi_verbose(f"voxy-router unreachable/timeout ({exc}): falling back to default route", 2)
        matched_rule = "agi-default-unreachable"
    except (ValueError, json.JSONDecodeError) as exc:
        agi_verbose(f"voxy-router returned invalid JSON ({exc}): falling back to default route", 2)
        matched_rule = "agi-default-bad-response"
    except Exception as exc:  # noqa: BLE001 - absolute last resort, never crash the call
        agi_verbose(f"voxy-router unexpected error ({exc}): falling back to default route", 2)
        matched_rule = "agi-default-unexpected-error"

    agi_set_variable("ROUTE_ACTION", action)
    agi_set_variable("ROUTE_DESTINATION", destination)
    agi_set_variable("ROUTE_FALLBACK", fallback)
    agi_set_variable("ROUTE_MATCHED_RULE", matched_rule)
    agi_verbose(f"voxy route decision: {matched_rule} -> {destination} (fallback={fallback})", 1)


if __name__ == "__main__":
    main()
