#!/bin/sh
# Renders pjsip.conf from the template using environment variables supplied
# by docker-compose, then execs Asterisk in the foreground (-f) so Docker can
# supervise the process and forward signals correctly.
set -eu

TEMPLATE=/etc/asterisk/pjsip.conf.template
TARGET=/etc/asterisk/pjsip.conf

render() {
  sed \
    -e "s#__EXTERNAL_SIP_IP__#${EXTERNAL_SIP_IP:-0.0.0.0}#g" \
    -e "s#__LOCAL_NETWORK_CIDR__#${LOCAL_NETWORK_CIDR:-172.16.0.0/12}#g" \
    -e "s#__SIP_PROVIDER_HOST__#${SIP_PROVIDER_HOST:-sip.invalid}#g" \
    -e "s#__SIP_PROVIDER_PORT__#${SIP_PROVIDER_PORT:-5060}#g" \
    -e "s#__SIP_PROVIDER_TRANSPORT__#${SIP_PROVIDER_TRANSPORT:-udp}#g" \
    -e "s#__SIP_PROVIDER_USERNAME__#${SIP_PROVIDER_USERNAME:-changeme}#g" \
    -e "s#__SIP_PROVIDER_PASSWORD__#${SIP_PROVIDER_PASSWORD:-changeme}#g" \
    -e "s#__SIP_PROVIDER_DID__#${SIP_PROVIDER_DID:-+10000000000}#g" \
    -e "s#__SIP_PROVIDER_TRUSTED_IPS__#${SIP_PROVIDER_TRUSTED_IPS:-203.0.113.5}#g" \
    -e "s#__TEST_EXTENSION__#${TEST_EXTENSION:-6001}#g" \
    -e "s#__TEST_EXTENSION_PASSWORD__#${TEST_EXTENSION_PASSWORD:-changeme}#g" \
    "$TEMPLATE" > "$TARGET"
}

render
chown asterisk:asterisk "$TARGET"
chmod 640 "$TARGET"

exec "$@"
