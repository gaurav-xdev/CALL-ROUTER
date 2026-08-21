# Troubleshooting

## Quick diagnostics

```bash
docker compose ps
docker compose logs -f router
docker compose logs -f asterisk
bash scripts/healthcheck.sh
curl -s http://127.0.0.1:8127/health
curl -s http://127.0.0.1:8127/ready
docker compose exec asterisk asterisk -rx "core show channels"
docker compose exec asterisk asterisk -rx "pjsip show endpoints"
docker compose exec asterisk asterisk -rx "pjsip show registrations"
```

## Registration failures / 401 to provider

* Confirm `SIP_PROVIDER_USERNAME`/`SIP_PROVIDER_PASSWORD` are correct and the
  auth model in `pjsip.conf.example` matches what the provider documents
  (IP-auth vs. registration).
* `docker compose exec asterisk asterisk -rx "pjsip show registrations"` -
  status should be `Registered`. If `Rejected`, check credentials; if
  `Timeout`, check `SIP_PROVIDER_HOST`/`SIP_PROVIDER_PORT` and firewall rules.

## Inbound calls never reach Asterisk

* Confirm UFW allows `5060/udp` and (if used) `5061/tcp`:
  `sudo ufw status verbose`.
* Confirm the provider's termination target matches your VPS's actual public
  IP: `curl ifconfig.me` on the VPS vs. what you gave the provider.
* `sudo tcpdump -n -i any udp port 5060` on the VPS while the provider tries
  a test call - you should see INVITE packets arriving.
* Check `[provider-identify]` in `pjsip.conf.example` actually lists the
  provider's real signaling IP(s) if you're using IP-based auth.

## One-way or no audio

* Almost always a NAT/SDP IP mismatch. Confirm `EXTERNAL_SIP_IP` in `.env` is
  your VPS's real public IP (not a private/docker IP), and `LOCAL_NETWORK_CIDR`
  correctly describes any private network segments.
* Confirm the RTP port range (`10000-20000/udp`) is open in UFW and matches
  `asterisk/rtp.conf.example`.
* `docker compose exec asterisk asterisk -rx "rtp show stats"` while a test
  call is active - you should see packet counters increasing in both
  directions.

## Call always goes to the default destination, never a specific rule

* Confirm the rule is `enabled: true` and check its priority relative to
  other rules: `curl -H "X-API-Key: $ADMIN_API_KEY" https://$DOMAIN/admin/api/v1/rules`.
* Confirm the `caller_number` your provider actually sends matches what you
  expect - some providers send national format instead of E.164. Check
  `docker compose logs router` for the `routing_decision` log line, which
  includes the raw `caller_number` received.
* For `source_ip`/`sip_header`/`city` rules: remember these only work if the
  provider genuinely supplies that data (see `docs/PROVIDER_SETUP.md`). Check
  `matched_rule` in the log - if it says `default-route`, no rule matched.

## Router unreachable / "agi-default-unreachable" in Asterisk console

* This is expected, safe behavior - the call still routed via
  `DEFAULT_DESTINATION`. Investigate why: `docker compose logs router`,
  `docker compose ps` (is it `Up (healthy)`?), and confirm
  `ROUTER_ASTERISK_URL`/port `8127` matches the router's published port in
  `docker-compose.yml`.

## Database temporarily down

* `/api/v1/route` catches DB errors internally and still returns HTTP 200
  with `matched_rule: "error-default"` - Asterisk should never notice beyond
  temporarily losing rule-based routing. Confirm with:
  ```bash
  docker compose stop postgres
  curl -s -X POST http://127.0.0.1:8127/api/v1/route \
    -H "X-API-Key: $ROUTER_API_KEY" -H "Content-Type: application/json" \
    -d '{"call_id":"test","caller_number":"+15550001111"}'
  docker compose start postgres
  ```

## End-to-end SIP test procedure

You do not need a live PSTN trunk to validate the whole stack end-to-end -
use two real SIP softphone registrations:

1. In `.env`, set `TEST_EXTENSION=6001` and a strong `TEST_EXTENSION_PASSWORD`.
   Add a second one manually in `pjsip.conf.example` (copy the `[__TEST_EXTENSION__]`
   block, e.g. as `6002`) if you want two independent test phones.
2. `docker compose up -d --build asterisk`.
3. Install a real SIP client (Zoiper, Linphone, MicroSIP, or any RFC3261
   compliant softphone) on your laptop/phone and register:
   * Server: `<your-vps-ip-or-domain>`
   * Port: `5060`
   * Username: `6001`
   * Password: (`TEST_EXTENSION_PASSWORD`)
   * Transport: UDP
4. Confirm registration: `docker compose exec asterisk asterisk -rx "pjsip show endpoints"`
   should show `6001` as `Avail`.
5. Create a routing rule that dials your test extension:
   ```bash
   curl -X POST https://$DOMAIN/admin/api/v1/rules \
     -H "X-API-Key: $ADMIN_API_KEY" -H "Content-Type: application/json" \
     -d '{"name":"test-route","rule_type":"caller_number","match_value":"*","destination":"PJSIP/6001","priority":1,"enabled":true}'
   ```
   (A `match_value` of `*` matches any caller number - use only for testing,
   remove or disable afterwards.)
6. Once a real provider trunk is connected (see `docs/PROVIDER_SETUP.md`),
   call your DID from an external phone. Your softphone should ring, and
   `docker compose logs router` should show a `routing_decision` log entry
   with `matched_rule: "test-route"`.
7. Hang up and confirm a `call_result`/circuit-breaker log entry appears if
   you intentionally reject the call a few times (`DIALSTATUS=BUSY`), then
   confirm subsequent calls redirect to the fallback destination while the
   circuit is open (`CIRCUIT_OPEN_SECONDS` window).

## Running the automated test suite

```bash
cd router
pip install -r requirements.txt
pytest -v
```

Covers: caller-number match, source-IP match (exact + CIDR), city metadata
match, priority ordering, disabled rules, default route, fallback on circuit
open, malformed requests (422), simulated database failure, and API auth
enforcement. The AGI adapter's timeout enforcement is asserted statically
(see `test_routing_service_timeout_behavior_is_documented_in_dialplan`).
