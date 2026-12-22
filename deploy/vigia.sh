#!/bin/bash
# Mantém a Xenai no ar: confere a cada minuto e religa se o site parar de responder.
# Uso: vigia.sh <minutos>
FIM=$(( $(date +%s) + ${1:-120} * 60 ))
while [ "$(date +%s)" -lt "$FIM" ]; do
  bash /home/user/xenai/deploy/ligar_se_preciso.sh >/dev/null 2>&1
  c=$(curl -s -o /dev/null -w "%{http_code}" --max-time 15 http://127.0.0.1:8000/login)
  [ "$c" != 200 ] && echo "$(date -u +%H:%M) site sem resposta ($c)"
  sleep 60
done
echo "$(date -u +%H:%M) bloco do vigia terminou"
