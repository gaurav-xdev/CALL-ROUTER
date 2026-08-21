# Security

This stack will be reachable from the public internet. Follow this checklist
before pointing a real provider at it.

## 1. Exact ports to open (and why)

Run by `scripts/install.sh` automatically; documented here for review:

| Port | Protocol | Purpose | Exposed to |
|---|---|---|---|
| 22 | TCP | SSH admin access | Internet (rate-limited via `ufw limit`) |
| 80 | TCP | Caddy ACME challenge + HTTP->HTTPS | Internet |
| 443 | TCP | Caddy: admin API (`/admin/*`, basic-auth + API key) + n8n (`/n8n/*`, basic-auth) | Internet |
| 5060 | UDP + TCP | SIP signaling from your provider | Internet (ideally restrict source to provider IP ranges with `ufw allow from`) |
| 5061 | TCP | SIP over TLS (only if you enabled the TLS transport) | Internet |
| 10000-20000 | UDP | RTP media | Internet |

### Ports that must NEVER be exposed

| Port | Service | Why |
|---|---|---|
| 5432 | PostgreSQL | No `ports:` mapping in `docker-compose.yml` at all - only reachable inside the `backend` docker network |
| 8000 / 8127 | Router FastAPI | Published to `127.0.0.1` only - reachable solely by the host-networked Asterisk container via loopback |
| 5678 | n8n | No `ports:` mapping - only reachable through Caddy at `/n8n/*` with basic auth |
| 8088 / 8089 | Asterisk built-in HTTP (ARI/AMI) | `http.conf.example` ships `enabled=no`; not used by this project |

If your provider publishes a small, fixed set of signaling IPs, tighten the
SIP rule further:

```bash
sudo ufw delete allow 5060/udp
sudo ufw allow from 203.0.113.5 to any port 5060 proto udp
sudo ufw allow from 203.0.113.6 to any port 5060 proto udp
```

## 2. Secrets

* `.env` is **not** committed to git (add it to `.gitignore` in your fork)
  and must only exist on the VPS with `chmod 600 .env`.
* Generate strong random secrets:
  ```bash
  openssl rand -hex 32   # ADMIN_API_KEY, ROUTER_API_KEY, N8N_ENCRYPTION_KEY
  openssl rand -base64 24  # POSTGRES_PASSWORD, N8N_BASIC_AUTH_PASSWORD, TEST_EXTENSION_PASSWORD
  ```
* Generate the Caddy basic-auth hash (never store the plaintext password in `.env`):
  ```bash
  docker run --rm caddy caddy hash-password --plaintext 'your-strong-password'
  ```
  Paste the resulting hash into `CADDY_ADMIN_PASSWORD_HASH`.
* No default/example password from `.env.example` will work - the router
  refuses to start meaningfully with an empty `ADMIN_API_KEY`/`ROUTER_API_KEY`
  (every management/route request will simply 401).

## 3. Management API protection

* `/api/v1/rules*` requires `X-API-Key: $ADMIN_API_KEY` on every request
  (see `router/app/main.py::require_admin_key`).
* `/api/v1/route` and `/api/v1/call-result` require `X-API-Key` set to either
  `ROUTER_API_KEY` or `ADMIN_API_KEY` - only Asterisk's AGI scripts and
  trusted automation should ever call these.
* The public admin surface is additionally protected by Caddy `basicauth` in
  front of the API key (`proxy/Caddyfile`), and `/api/v1/route` is explicitly
  blocked at the proxy layer so it is never reachable from the internet even
  by mistake.
* A simple in-process rate limiter (`RATE_LIMIT_PER_MINUTE`, default 120/min
  per client IP) protects `/api/v1/route`; add `rate_limit` directives at the
  Caddy layer too if you need stricter global protection.

## 4. SIP hardening

* Do not define a catch-all "anonymous" PJSIP endpoint - only the specific
  provider endpoint(s) and the local test extension are defined.
* `[provider-identify]` restricts which source IPs may reach the
  `provider-in` endpoint unauthenticated (only appropriate for IP-authenticated
  trunks - see `docs/PROVIDER_SETUP.md`).
* The local test extension (`TEST_EXTENSION`) requires a strong password
  (`TEST_EXTENSION_PASSWORD`) and limits `max_contacts=1`.
* Enable the TLS transport (commented out in `pjsip.conf.example`) whenever
  your provider supports SIP-TLS/SRTP, and use a certificate issued for your
  domain (e.g. via Let's Encrypt/`certbot`, copied into
  `asterisk/keys/` and mounted into the container).

## 5. Fail2ban

* `scripts/install.sh` installs `scripts/fail2ban/asterisk-auth.conf` as a
  filter and `scripts/fail2ban/jail-voxy.local` as a jail definition.
* Copy `asterisk/logger.conf.example` to `/etc/asterisk/logger.conf` (already
  done by the Dockerfile) - this makes Asterisk also write a plain-text
  `security` log to `/var/log/asterisk/security.log` inside the container,
  which is bind-mounted to `./logs/asterisk` on the host so Fail2ban (running
  on the host) can tail it.
* Verify bans are being applied: `sudo fail2ban-client status asterisk-auth`.

## 6. Docker isolation

* The router container runs as a non-root user (`voxy`, uid 10001).
* PostgreSQL and n8n use their official, actively maintained images.
* Only `postgres`, `router`, `caddy`, and `n8n` share the `backend` bridge
  network; `asterisk` uses `network_mode: host` deliberately (documented in
  `asterisk/README.md`) and reaches the router only via `127.0.0.1:8127`.
* No container needs `--privileged` or extra capabilities; none are granted.

## 7. TLS

* Caddy automatically provisions and renews a Let's Encrypt certificate for
  `DOMAIN` for the admin API and n8n over HTTPS - no manual certbot steps
  needed for the web/API surface.
* SIP-TLS/SRTP for the trunk itself is provider-dependent - enable the
  commented `[transport-tls]` block in `pjsip.conf.example` only if your
  provider actually supports it, using a real certificate.

## 8. Operational hygiene

* Rotate `ADMIN_API_KEY`/`ROUTER_API_KEY` periodically: update `.env`, then
  `docker compose up -d router` (router reads env at process start).
* Review `docker compose logs router` (structured JSON) and
  `docker compose logs asterisk` regularly; ship them to a log aggregator if
  you operate at scale.
* Run `bash scripts/backup.sh` on a daily cron job and store backups off-VPS.
