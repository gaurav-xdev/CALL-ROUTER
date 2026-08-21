#!/usr/bin/env bash
# Voxy Call Router - fresh Ubuntu 24.04 VPS bootstrap.
# Installs Docker, configures UFW and Fail2ban, and prepares the host for a
# production Asterisk deployment. Run as root (or with sudo) ONCE per VPS.
#
# Usage:
#   sudo bash scripts/install.sh
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Please run as root: sudo bash scripts/install.sh" >&2
  exit 1
fi

echo "==> Updating apt and installing base packages"
apt-get update -y
apt-get install -y --no-install-recommends \
  ca-certificates curl gnupg ufw fail2ban jq

echo "==> Installing Docker Engine + Compose plugin (official Docker repo)"
if ! command -v docker >/dev/null 2>&1; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  . /etc/os-release
  echo \
    "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -y
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  systemctl enable --now docker
else
  echo "Docker already installed, skipping."
fi

echo "==> Configuring UFW firewall"
ufw --force reset
ufw default deny incoming
ufw default allow outgoing

# SSH - adjust the port if you have changed it from the default.
ufw limit 22/tcp comment 'SSH (rate limited)'

# Caddy - admin API (behind auth) + n8n (behind auth) + ACME challenge
ufw allow 80/tcp comment 'HTTP (ACME + redirect)'
ufw allow 443/tcp comment 'HTTPS (admin API + n8n)'

# SIP signaling - REQUIRED for inbound calls from your provider
ufw allow 5060/udp comment 'SIP UDP signaling'
ufw allow 5060/tcp comment 'SIP TCP signaling'
# Only needed if you enabled the TLS transport in pjsip.conf.example
ufw allow 5061/tcp comment 'SIP TLS signaling (optional)'

# RTP media - REQUIRED, must match asterisk/rtp.conf.example
ufw allow 10000:20000/udp comment 'RTP media range'

# Explicitly do NOT open: 5432 (postgres), 8000/8127 (router API), 5678 (n8n)
# These are only reachable inside the docker network or via Caddy on 443.

ufw --force enable
ufw status verbose

echo "==> Configuring Fail2ban"
cp -f "$(dirname "$0")/fail2ban/asterisk-auth.conf" /etc/fail2ban/filter.d/asterisk-auth.conf
cp -f "$(dirname "$0")/fail2ban/jail-voxy.local" /etc/fail2ban/jail.d/voxy.local
systemctl enable --now fail2ban
systemctl restart fail2ban
fail2ban-client status || true

echo "==> Basic kernel/network hardening"
cat > /etc/sysctl.d/99-voxy.conf <<'EOF'
# Reduce SYN-flood impact on the SIP/HTTP ports
net.ipv4.tcp_syncookies = 1
# Do not accept ICMP redirects
net.ipv4.conf.all.accept_redirects = 0
net.ipv6.conf.all.accept_redirects = 0
# Ignore broadcast pings
net.ipv4.icmp_echo_ignore_broadcasts = 1
EOF
sysctl --system

echo "==> Done. Next steps:"
echo "   cp .env.example .env && nano .env"
echo "   docker compose up -d --build"
echo "   bash scripts/healthcheck.sh"
