# Connecting a real SIP/PSTN provider

This project cannot receive real phone calls by itself. A licensed telephony
provider must terminate PSTN calls to your VPS over SIP. This document
explains exactly what to buy, what information you need from the provider,
and how to fill in the configuration templates.

## 1. What you need to obtain

* A **SIP trunk** product from a provider such as:
  * Twilio Elastic SIP Trunking - https://www.twilio.com/docs/sip-trunking
  * Telnyx SIP Trunking - https://developers.telnyx.com/docs/voice/sip-trunking
  * Flowroute (a Sinch company) - https://developer.flowroute.com/
  * Bandwidth - https://www.bandwidth.com/products/voice/
  * Vonage/Nexmo Voice API SIP trunking
  * Or a regional/local ITSP that sells SIP trunks with DID numbers
* At least one **DID (phone number)** assigned to that trunk.
* Your VPS's **public static IP address** and, ideally, a **DNS name**.

## 2. Information the provider must give you

| Field | Used in |
|---|---|
| SIP registrar/proxy hostname & port | `SIP_PROVIDER_HOST`, `SIP_PROVIDER_PORT` in `.env` |
| Transport (UDP/TCP/TLS) | `SIP_PROVIDER_TRANSPORT` in `.env` |
| Authentication model: IP-based or username/password | Determines which block of `pjsip.conf.example` you enable |
| Username/password (if credential auth) | `SIP_PROVIDER_USERNAME`, `SIP_PROVIDER_PASSWORD` |
| Their signaling IP address(es) (if IP-based auth / for your firewall) | `SIP_PROVIDER_TRUSTED_IPS` |
| Your assigned DID(s) | `SIP_PROVIDER_DID`, and as the `match_value`/`called_number` in routing rules |
| Codec support (usually PCMU/PCMA/G.722) | Already configured in `pjsip.conf.example` (`allow=ulaw`, `allow=alaw`, `allow=g722`) |
| Whether they pass a P-Asserted-Identity / privacy header | Caller-ID preservation behavior |
| Whether they support any custom metadata headers (city/area/routing hints) | Only if documented by the provider - see §5 |

## 3. Point the provider at your VPS

Most providers ask for a "termination URI" or "SIP trunk origination
destination". Give them:

```
sip:<your-did>@<your-vps-public-ip-or-domain>:5060
```

If they support SRV/DNS, you can instead publish an SRV record for
`_sip._udp.your-domain.example.com` pointing at your VPS.

## 4. Fill in `.env` and `pjsip.conf.example`

1. Edit `.env`:
   ```
   SIP_PROVIDER_HOST=sip.your-provider.example.com
   SIP_PROVIDER_PORT=5060
   SIP_PROVIDER_TRANSPORT=udp
   SIP_PROVIDER_USERNAME=your_real_username        # only if credential-based
   SIP_PROVIDER_PASSWORD=your_real_password        # only if credential-based
   SIP_PROVIDER_DID=+15551234567
   SIP_PROVIDER_TRUSTED_IPS=192.0.2.10,192.0.2.11  # only if IP-based
   EXTERNAL_SIP_IP=203.0.113.100                   # your VPS public IP
   ```
2. In `asterisk/pjsip.conf.example`, keep **either** the IP-authenticated
   `[provider-identify]`/`[provider-in]` block **or** uncomment the
   `[provider-auth]`/`[provider-registration]` block - use exactly what your
   provider documents. Do not enable both auth models unless your provider
   explicitly tells you to.
3. Rebuild/restart: `docker compose up -d --build asterisk`.
4. Confirm registration/reachability:
   ```
   docker compose exec asterisk asterisk -rx "pjsip show registrations"
   docker compose exec asterisk asterisk -rx "pjsip show endpoints"
   ```
5. Place a real test call to your DID from an outside phone. Watch:
   ```
   docker compose logs -f asterisk
   ```

## 5. Provider-supplied metadata (city/area/custom headers) - be realistic

* Ordinary PSTN/mobile calls **do not** expose the caller's personal IP
  address or exact GPS location to Asterisk. Do not configure `source_ip` or
  `city` rules expecting this for normal mobile/landline callers.
* Some providers optionally attach **non-standard SIP headers** with limited,
  self-reported metadata (e.g. a coarse "state" derived from the NANP area
  code, or an internal routing tag you configured in their portal). If, and
  only if, your provider's documentation confirms they send such a header,
  add it to the `SIP_HDR_NAMES` list in `asterisk/extensions_custom.conf` and
  create a `sip_header` rule via the router API referencing that header name.
* `source_ip` rules are only meaningful for **genuine SIP peering** (e.g. a
  partner PBX or SIP trunk from a provider with a small, published set of
  signaling IPs) - not for arbitrary internet callers.
* Never configure a rule that pretends to know an ordinary caller's city from
  their number alone; area-code-based guesses are not reliable location data
  and this project does not fabricate them.

## 6. Caller ID passthrough

* `trust_id_inbound=yes` / `trust_id_outbound=yes` and `send_pai=yes` in
  `pjsip.conf.example` preserve the caller's real number end-to-end wherever
  the provider supports it (via `P-Asserted-Identity` or plain `From`/
  `Remote-Party-ID`).
* If your outbound provider requires the `From`/CLI to be one of your
  verified DIDs (many US providers require STIR/SHAKEN-compliant CLI), you
  must use a number you are authorized to present - configure
  `from_user`/`from_domain` on the relevant `[provider-out]` endpoint to a
  verified DID rather than trying to pass through an unverified number. This
  is a compliance requirement, not caller-ID spoofing.
