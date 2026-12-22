#!/usr/bin/env bash
# Sobe o site da Xenai + Tailscale nesta máquina e fica esperando (mantém tudo vivo).
mkdir -p /var/run/tailscale
cd /home/user/xenai/web
XENAI_MODEL=/home/user/xenai/qwen/xenai-chat python3 -m uvicorn app:app --host 127.0.0.1 --port 8000 --timeout-graceful-shutdown 5 > server.log 2>&1 &
WEB=$!
tailscaled --tun=userspace-networking --no-logs-no-support \
  --state=/var/lib/tailscale/tailscaled.state --socket=/var/run/tailscale/tailscaled.sock \
  > /tmp/claude-0/s/096314925522/scratchpad/tailscaled.log 2>&1 &
TS=$!
echo "web=$WEB tailscaled=$TS"
wait -n $WEB $TS
echo "Um dos processos parou (web ou tailscaled)."
kill $WEB $TS 2>/dev/null
