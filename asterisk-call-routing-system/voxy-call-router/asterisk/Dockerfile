# Debian's package repository ships a maintained, patched Asterisk build with
# PJSIP support enabled by default (chan_pjsip / res_pjsip*). For an MVP/self
# hosted deployment this is the simplest reliable path. For a hardened
# production deployment, consider compiling the latest stable Asterisk from
# https://downloads.asterisk.org (see asterisk/README.md) so you control the
# exact security patch level.
FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       asterisk \
       asterisk-modules \
       python3 \
       python3-minimal \
       ca-certificates \
       curl \
       procps \
    && rm -rf /var/lib/apt/lists/*

# Config templates are copied at build time. Real secrets are injected by
# entrypoint.sh from environment variables at container start so the same
# image can be reused across environments without rebuilding.
COPY pjsip.conf.example /etc/asterisk/pjsip.conf.template
COPY extensions.conf /etc/asterisk/extensions.conf
COPY extensions_custom.conf /etc/asterisk/extensions_custom.conf
COPY http.conf.example /etc/asterisk/http.conf
COPY rtp.conf.example /etc/asterisk/rtp.conf
COPY logger.conf.example /etc/asterisk/logger.conf
COPY agi-bin/route_lookup.py /var/lib/asterisk/agi-bin/route_lookup.py
COPY entrypoint.sh /entrypoint.sh

RUN chmod +x /var/lib/asterisk/agi-bin/route_lookup.py /entrypoint.sh \
    && mkdir -p /var/spool/asterisk/recording \
    && chown -R asterisk:asterisk /var/lib/asterisk /var/spool/asterisk /etc/asterisk /var/log/asterisk /var/run/asterisk

EXPOSE 5060/udp 5061/tcp
# RTP port range - keep in sync with rtp.conf.example and docs/SECURITY.md
EXPOSE 10000-20000/udp

ENTRYPOINT ["/entrypoint.sh"]
CMD ["asterisk", "-f", "-vvv", "-U", "asterisk", "-G", "asterisk"]
