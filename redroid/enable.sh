#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
bridge=$(docker compose -f ../forwarder/compose.yaml ps -q telegram)
[[ -n "$bridge" ]] || { echo 'Сначала запусти Telegram-модуль.'; exit 1; }
export BRIDGE_VOLUME=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/bridge"}}{{.Name}}{{end}}{{end}}' "$bridge")
[[ -n "$BRIDGE_VOLUME" ]] || exit 1
docker compose exec -T android /system/bin/pm path com.avito.android | grep -q '^package:' || {
    echo 'Приложение Авито пока не найдено.'
    exit 1
}
docker compose --profile notifications up -d --build listener
for i in {1..30}; do
    if docker compose --profile notifications exec -T listener test -f /tmp/list-ready; then
        echo 'Список чатов распознан. Проверь Telegram.'
        docker compose --profile notifications logs --tail 8 listener
        exit 0
    fi
    sleep 2
done
docker compose --profile notifications logs --tail 12 listener
echo 'Не вижу превью. Открой список сообщений Авито в reDroid.'
exit 1
