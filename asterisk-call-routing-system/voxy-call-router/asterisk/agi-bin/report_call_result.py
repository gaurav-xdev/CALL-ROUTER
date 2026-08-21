#!/usr/bin/env python3
"""Voxy Asterisk AGI adapter - call outcome reporter.

Invoked from a hangup handler subroutine (see extensions_custom.conf,
[sub-report-result]) so it never delays call teardown perceived by either
party. Reports the final DIALSTATUS for the destination that was actually
dialed so the router's circuit breaker can react to repeated failures.

This is best-effort: if it fails or times out, nothing about the live/ended
call is affected - the socket timeout below simply bounds how long the
hangup handler subroutine takes to finish.
"""
import json
import os
import sys
import urllib.error
import urllib.request

AGI_IN = sys.stdin
AGI_OUT = sys.stdout


def agi_read_env() -> dict:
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
    if "result=1" in response and "(" in response:
        return response.split("(", 1)[1].rsplit(")", 1)[0]
    return ""


def main() -> None:
    agi_read_env()

    call_id = agi_get_variable("UNIQUEID") or "unknown"
    destination = agi_get_variable("ROUTE_DESTINATION")
    dial_status = agi_get_variable("DIALSTATUS") or "FAILED"

    if not destination:
        return  # nothing meaningful to report

    router_url = os.environ.get("ROUTER_API_URL", "http://127.0.0.1:8127").rstrip("/")
    router_api_key = os.environ.get("ROUTER_API_KEY", "")
    try:
        timeout_seconds = float(os.environ.get("ROUTER_TIMEOUT_SECONDS", "3"))
    except ValueError:
        timeout_seconds = 3.0

    valid_statuses = {"ANSWERED", "BUSY", "NOANSWER", "CONGESTION", "CHANUNAVAIL", "FAILED", "CANCEL"}
    if dial_status not in valid_statuses:
        dial_status = "FAILED"

    payload = {"call_id": call_id, "destination": destination, "status": dial_status}

    try:
        request = urllib.request.Request(
            url=f"{router_url}/api/v1/call-result",
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json", "X-API-Key": router_api_key},
        )
        urllib.request.urlopen(request, timeout=timeout_seconds).read()
    except Exception:  # noqa: BLE001 - best effort, must never raise
        pass


if __name__ == "__main__":
    main()
