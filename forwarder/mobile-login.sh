#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
exec 9>/run/lock/avito-forwarder-mobile.lock
flock -n 9 || { echo 'Окно входа уже запущено.'; exit 1; }
id=$(docker compose ps -aq forwarder)
[[ -n "$id" ]] || {
    echo 'Контейнер forwarder не найден. Проверь docker compose ps -a.'
    exit 1
}
name=avito-forwarder-mobile-login
if docker container inspect "$name" >/dev/null 2>&1; then
    echo 'Временный контейнер уже существует. Проверь docker ps -a.'
    exit 1
fi
image=$(docker inspect -f '{{.Image}}' "$id")
host=$(docker inspect -f '{{.Config.Hostname}}' "$id")
restore() {
    trap - EXIT HUP INT TERM
    docker stop -t 15 "$name" >/dev/null 2>&1 || true
    echo 'Возвращаю обычный режим наблюдения.'
    docker compose start forwarder
    docker compose ps
}
trap restore EXIT
trap 'exit 130' INT TERM HUP
docker compose stop -t 20 forwarder
docker run --rm -it --init --name "$name" --hostname "$host" \
    --publish 127.0.0.1:16080:6080 --volumes-from "$id" \
    --shm-size 1g --cap-drop ALL --security-opt no-new-privileges:true \
    --tmpfs /tmp/.X11-unix:rw,mode=1777 \
    --volume "$PWD/mobile-login.js:/app/mobile-login.js:ro" "$image" \
    sh -c 'Xvfb :99 -screen 0 540x960x24 -nolisten tcp & sleep 1; test -S /tmp/.X11-unix/X99 || exit 1; exec node mobile-login.js'
