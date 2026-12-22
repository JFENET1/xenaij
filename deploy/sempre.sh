#!/usr/bin/env bash
# Mantém a Xenai ligada para sempre: se o site ou o Tailscale caírem, sobe tudo de novo.
while true; do
  bash /home/user/xenai/deploy/rodar_aqui.sh
  echo "[$(date -u +%H:%M:%S)] reiniciando tudo..." >> /home/user/xenai/web/server.log
  sleep 5
done
