# Asterisk configuration - Voxy Call Router

## What's in this directory

| File | Purpose |
|---|---|
| `Dockerfile` | Builds Asterisk (Debian package, PJSIP enabled) + the Python AGI adapters |
| `entrypoint.sh` | Renders `pjsip.conf` from `pjsip.conf.example` using `.env` values at container start |
| `pjsip.conf.example` | PJSIP transports, provider trunk, outbound endpoint, local test extension |
| `extensions.conf` | Base dialplan entrypoint (`#include`s the file below) |
| `extensions_custom.conf` | The actual inbound call flow, routing lookup, dial, fallback, hangup reporting |
| `http.conf.example` | Built-in HTTP server config - **disabled by default** (see below) |
| `rtp.conf.example` | RTP port range and media hardening |
| `agi-bin/route_lookup.py` | Calls the FastAPI router with a hard timeout; always returns a decision |
| `agi-bin/report_call_result.py` | Reports DIALSTATUS back to the router for circuit-breaker state (best effort) |

## Every Asterisk feature used here is real and documented

This project deliberately avoids inventing dialplan syntax. Everything below
is a genuine, current Asterisk application/function:

* `NoOp`, `Set`, `GotoIf`, `Goto`, `Gosub`/`Return`, `Dial`, `Playback`, `Hangup`, `AGI`
* `CHANNEL(pjsip,remote_addr)` - real signaling source IP/port of the inbound INVITE
  (https://docs.asterisk.org/Latest_API/API_Documentation/Dialplan_Functions/CHANNEL/)
* `PJSIP_HEADER(read,<name>)` - reads an inbound SIP header, if actually present
  (https://docs.asterisk.org/Latest_API/API_Documentation/Dialplan_Functions/PJSIP_HEADER/)
* `CUT(varname,delimiter,field)` - operates on the **name** of a previously `Set()`
  channel variable, which is why the dialplan always does
  `Set(REMOTE_ADDR=${CHANNEL(...)})` before `Set(SOURCE_IP=${CUT(REMOTE_ADDR,:,1)})`
* `CHANNEL(hangup_handler_push)` - registers a Gosub to run after hangup, used
  purely for best-effort circuit-breaker reporting so it never delays live audio
* `ENV(VARNAME)` - reads the container's OS environment variable, used as the
  last-resort default destination if the AGI script cannot even execute
* `DIALSTATUS` - standard post-`Dial()` result: `ANSWER`, `BUSY`, `NOANSWER`,
  `CONGESTION`, `CHANUNAVAIL`, `CANCEL`

## Why AGI instead of the `CURL()` dialplan function

`CURL()`/`CURLOPT()` can call HTTP endpoints directly from the dialplan, but
building/escaping a correct JSON POST body purely in dialplan syntax (where
commas separate application arguments and must be backslash-escaped) is
fragile and hard to review for correctness. A small, auditable Python AGI
script gives us:

* Real JSON encoding/decoding (`json` stdlib module - no hand-rolled escaping)
* A single, explicit `socket` timeout (`urllib.request.urlopen(..., timeout=N)`)
  that is impossible to accidentally omit
* One place to guarantee **every** exception path still sets
  `ROUTE_ACTION`/`ROUTE_DESTINATION`, satisfying the "Asterisk must never hang"
  requirement

The AGI scripts use **only the Python standard library** - no extra pip
dependencies are needed inside the Asterisk image.

## Built-in HTTP server / ARI / AMI

`http.conf.example` ships with `enabled=no`. This project does not use
ARI or AMI for call routing (on purpose - see the main README's failure
behavior table), so there is no reason to expose Asterisk's HTTP server to
the internet. Only turn it on if you have a specific, separate need, and even
then bind it to `127.0.0.1` and reach it exclusively through an authenticated,
TLS-terminated reverse proxy or SSH tunnel - never directly.

## NAT / SDP correctness in Docker

Because Asterisk runs with `network_mode: host` (see the root
`docker-compose.yml`), the OS network stack is shared with the VPS host, so
`external_media_address`/`external_signaling_address` in `pjsip.conf.example`
must be set to the VPS's real public IP (`EXTERNAL_SIP_IP` in `.env`), and
`local_net` must describe your private network ranges so Asterisk does not
try to rewrite SDP for genuinely local traffic. If you ever switch to bridge
networking, you must additionally publish the SIP + full RTP port range and
re-verify one-way-audio behavior with a real call.

## Building from source instead of `apt install asterisk`

The Dockerfile installs Asterisk from Debian's package repository for a
simple, reliable MVP. If you need the very latest security patches faster
than Debian ships them, replace the `apt-get install asterisk` step with a
source build from https://downloads.asterisk.org/pub/telephony/asterisk/ and
`./configure && menuselect && make && make install`, keeping `chan_pjsip`
and `res_pjsip*` selected. This does not change any dialplan/config in this
repository.
