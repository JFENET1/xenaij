#!/usr/bin/env bash
# Sobe o site da Xenai + Tailscale nesta máquina e fica esperando (mantém tudo vivo).
# Se o servidor cair (erro ou falta de memória), ele volta sozinho em poucos segundos.
mkdir -p /var/run/tailscale
cd /home/user/xenai/web
(
  while true; do
    ONEDNN_MAX_CPU_ISA=AVX512_CORE_BF16 XENAI_MODEL=/home/user/xenai/qwen/xenai-chat \
      python3 -m uvicorn app:app --host 127.0.0.1 --port 8000 --timeout-graceful-shutdown 5 >> server.log 2>&1
    echo "[$(date -u +%H:%M:%S)] servidor parou (código $?); reiniciando..." >> server.log
    sleep 3
  done
) &
WEB=$!
tailscaled --tun=userspace-networking --no-logs-no-support \
  --state=/var/lib/tailscale/tailscaled.state --socket=/var/run/tailscale/tailscaled.sock \
  > /tmp/claude-0/s/096314925522/scratchpad/tailscaled.log 2>&1 &
TS=$!
echo "web=$WEB tailscaled=$TS"
trap 'kill $WEB $TS 2>/dev/null; pkill -f "uvicorn app:app"' EXIT
wait -n $WEB $TS
echo "Um dos processos parou (web ou tailscaled)."
