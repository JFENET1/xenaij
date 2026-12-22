#!/usr/bin/env bash
# Liga a Xenai se ela não estiver rodando (usado quando a máquina acorda).
if ! pgrep -f "deploy/sempre.sh" >/dev/null; then
  setsid nohup bash /home/user/xenai/deploy/sempre.sh > /home/user/xenai/deploy/sempre.log 2>&1 < /dev/null &
  disown
  echo "Xenai: servidor estava desligado e foi ligado agora."
fi
exit 0
