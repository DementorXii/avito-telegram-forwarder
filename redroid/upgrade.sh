#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
trap 'echo "Ошибка обновления, строка $LINENO"' ERR
docker compose --profile notifications build listener
docker compose -f ../forwarder/compose.yaml up -d --no-deps --force-recreate telegram
bash enable.sh
echo 'Проверяю связь с Telegram'
docker compose --profile notifications exec -T listener python -c 'import os;os.chdir("/app"); import relay; print("Telegram API OK" if "events" in relay.exchange("/updates", {"offset":0}) else "No updates")'
echo 'Запускаю локальную модель'
docker compose --profile ai up -d ollama
for i in {1..30}; do
    if docker compose --profile ai exec -T ollama ollama list >/dev/null 2>&1; then break; fi
    sleep 2
done
docker compose --profile ai exec -T ollama ollama pull qwen3:4b
docker compose --profile notifications exec -T listener python -c 'import os;os.chdir("/app"); import replies; print("AI test:",replies.suggest("DDR4","Здравствуйте!"))'
