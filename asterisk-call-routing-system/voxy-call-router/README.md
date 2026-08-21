# Voxy Call Router

A **real, self-hosted inbound call-routing system** for Asterisk. It receives inbound
SIP/PSTN calls on your own Asterisk instance, asks a deterministic FastAPI routing
service "where should this call go?", and dials the resulting destination — with
strict timeouts, a default route and a fallback route so calls **never hang** even if
every non-Asterisk component is down.

n8n is used only for administration/notifications. It is **never** in the real-time
audio path.

```
Caller
  │
  ▼
SIP/PSTN Provider  (you must buy this — see "What you must bring")
  │
  ▼
Internet
  │
  ▼
VPS (Ubuntu 24.04)
  │
  ▼
Asterisk (PJSIP) ──HTTP(AGI)──► Call Routing Service (FastAPI) ──► PostgreSQL
  │                                        ▲
  │                                        │ authenticated REST (admin only)
  ▼                                        │
Destination number / SIP endpoint     n8n (admin/notifications, off the call path)
```

---

## 1. What is free vs. what you must bring

### Included, free, self-hosted (this repo)

* Asterisk + PJSIP (dockerized)
* Python 3.11 / FastAPI routing microservice
* PostgreSQL
* n8n (admin automation, not in the call path)
* Caddy (reverse proxy + automatic TLS for the admin/API surface)
* Fail2ban + UFW hardening scripts
* Structured JSON logging, Prometheus `/metrics`
* Deterministic routing engine with priority, time/day, IP, header and city rules
* Automated tests

### You must obtain separately (real telephony)

* A **SIP trunk / PSTN connectivity provider** (e.g. Twilio Elastic SIP Trunking,
  Telnyx, Flowroute, Bandwidth, Vonage, or a local ITSP). This repo does **not**,
  and cannot, give you a phone number or PSTN access.
* A **real DID (phone number)** assigned by that provider, pointed at your VPS.
* A **public IP address / DNS name** for your VPS.

**A free VPS by itself cannot receive calls to an ordinary mobile/SIM number.**
Asterisk only becomes reachable from the real telephone network once a licensed
telephony provider routes calls to your SIP endpoint. See
[`docs/PROVIDER_SETUP.md`](docs/PROVIDER_SETUP.md).

---

## 2. Architecture decisions (why it's built this way)

* **Asterisk owns the real-time call.** It never blocks indefinitely on the
  routing service: the AGI script that calls the router enforces a hard socket
  timeout (`ROUTER_TIMEOUT_SECONDS`, default 3s) and *always* emits a routing
  decision — falling back to `DEFAULT_DESTINATION` from the container
  environment if the HTTP call fails, times out, or returns garbage.
* **The routing engine is deterministic.** Same input + same rule set + same
  time = same output. No LLM, no randomness.
* **n8n is decoupled.** It talks to the router's authenticated REST API for
  rule management/notifications. It is never called synchronously during
  call setup.
* **Caller ID is preserved**, never spoofed. The dialplan passes the caller's
  original `CALLERID` straight through to the destination leg unless the
  destination provider technically requires re-formatting the same number
  (e.g. to E.164) — never a different identity.
* **Circuit breaker**: repeated dial failures to a destination temporarily
  "open" that destination in the router (via `POST /api/v1/call-result`,
  reported by an Asterisk hangup handler) so subsequent calls skip straight to
  the configured fallback for a cooldown window.

---

## 3. Repository layout

```
voxy-call-router/
├── docker-compose.yml        Orchestrates postgres, router, asterisk, caddy, n8n
├── .env.example              All required secrets/config (copy to .env)
├── Makefile                  make up / down / logs / backup / healthcheck
├── router/                   FastAPI routing microservice (the "brain")
├── asterisk/                 PJSIP config templates + dialplan + AGI adapter
├── proxy/                    Caddy reverse proxy config (TLS + admin auth)
├── n8n/workflow.json         Importable admin/notification workflow
├── scripts/                  install.sh, healthcheck.sh, backup.sh, fail2ban
└── docs/                     Provider setup, security, troubleshooting
```

---

## 4. Deploy on a fresh Ubuntu 24.04 VPS

```bash
git clone <your-fork-url> voxy-call-router
cd voxy-call-router
sudo bash scripts/install.sh        # docker, UFW, fail2ban, kernel/network prep
cp .env.example .env
nano .env                           # set real secrets, domain, provider values
docker compose up -d --build
```

Verify:

```bash
docker compose ps
docker compose logs -f router
curl -s http://127.0.0.1:8127/health        # router health, loopback only
curl -s https://YOUR_DOMAIN/admin/api/v1/rules -H "X-API-Key: $ADMIN_API_KEY"
```

Full firewall/port list, hardening steps and the exact `ufw`/`fail2ban`
commands are in [`docs/SECURITY.md`](docs/SECURITY.md).

---

## 5. Connecting a real SIP/PSTN provider

See [`docs/PROVIDER_SETUP.md`](docs/PROVIDER_SETUP.md) for step-by-step
instructions (Twilio, Telnyx, generic ITSP), what information the provider
must supply, and exactly which fields in `asterisk/pjsip.conf.example` to
fill in.

---

## 6. Managing routing rules

Rules are managed through the authenticated router API (directly, or via the
included n8n workflow). Example — highest priority wins, first match routes:

```bash
# Caller-number rule
curl -X POST https://YOUR_DOMAIN/admin/api/v1/rules \
  -H "X-API-Key: $ADMIN_API_KEY" -H "Content-Type: application/json" \
  -d '{
        "name": "VIP customer",
        "rule_type": "caller_number",
        "match_value": "+91XXXXXXXXXX",
        "destination": "PJSIP/1000",
        "fallback_destination": "PJSIP/voicemail-endpoint",
        "priority": 100,
        "enabled": true
      }'

# Trusted SIP source-IP rule (only meaningful for genuine SIP peers, not PSTN)
curl -X POST https://YOUR_DOMAIN/admin/api/v1/rules \
  -H "X-API-Key: $ADMIN_API_KEY" -H "Content-Type: application/json" \
  -d '{
        "name": "Partner PBX",
        "rule_type": "source_ip",
        "match_value": "203.0.113.10/32",
        "destination": "PJSIP/partner-trunk",
        "priority": 90,
        "enabled": true
      }'

# Provider-supplied city/area metadata rule (only if the provider truly sends it)
curl -X POST https://YOUR_DOMAIN/admin/api/v1/rules \
  -H "X-API-Key: $ADMIN_API_KEY" -H "Content-Type: application/json" \
  -d '{
        "name": "Mumbai queue",
        "rule_type": "city",
        "match_value": "Mumbai",
        "destination": "PJSIP/mumbai-queue",
        "priority": 80,
        "enabled": true
      }'
```

Every rule optionally accepts `days` (e.g. `["mon","tue","wed","thu","fri"]`),
`time_start` / `time_end` (`"HH:MM"`, server local time) to add a time/day
constraint on top of the primary match type.

Full API reference is served at `GET /docs` on the router (disable in
production or protect behind Caddy basic-auth — see `proxy/Caddyfile`).

---

## 7. Failure behavior (what happens when things break)

| Failure | Behavior |
|---|---|
| Router process crashes | AGI call fails fast (connection refused) → Asterisk uses `DEFAULT_DESTINATION` env var |
| Router times out (slow DB, etc.) | AGI enforces `ROUTER_TIMEOUT_SECONDS` socket timeout → default route |
| Database temporarily down | `/api/v1/route` catches the error and returns the *default* route with HTTP 200 so Asterisk still gets a clean decision |
| n8n crashes | No effect on call routing — n8n is not called during call setup |
| Destination busy/no-answer/unreachable | Dialplan reads `DIALSTATUS` and dials `fallback_destination` (per-rule) or `DEFAULT_FALLBACK_DESTINATION` |
| Destination repeatedly fails | Circuit breaker opens for `CIRCUIT_OPEN_SECONDS`; new calls go straight to fallback |

---

## 8. Testing

```bash
cd router
pip install -r requirements.txt
pytest -v
```

For an end-to-end SIP test using a real softphone account, see
[`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md#end-to-end-sip-test-procedure).

---

## 9. Legal / ethical note on Caller ID

This system preserves the caller's real identity end-to-end wherever the
providers involved support it. It contains **no functionality to spoof,
forge, or misrepresent Caller ID**, and it must not be modified to do so.
Comply with your provider's terms of service and local telecom regulations
(e.g. STIR/SHAKEN attestation requirements in the US).
