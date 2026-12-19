#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
trap 'echo "Ошибка установки, строка $LINENO" >&2' ERR
test "$EUID" = 0
for n in relay-redroid-android-1 relay-redroid-listener-1 avito-forwarder-telegram-1; do
    docker inspect -f '{{.Name}} {{.State.Status}}' "$n"
done
docker compose --profile notifications config -q
docker compose --profile notifications build listener
printf '%s\n' 'options binder_linux devices=binder,hwbinder,vndbinder' > /etc/modprobe.d/relay-avito-binder.conf
printf '%s\n' binder_linux > /etc/modules-load.d/relay-avito-binder.conf
modprobe binder_linux
systemctl enable docker.service
docker update --restart unless-stopped avito-forwarder-telegram-1
install -m 0755 watchdog.sh /usr/local/sbin/relay-avito-watch
install -m 0644 relay-avito-watch.service relay-avito-watch.timer /etc/systemd/system/
systemctl daemon-reload
systemd-analyze verify /etc/systemd/system/relay-avito-watch.{service,timer}
echo 'Проверка холодного старта Android с сохранением данных'
docker compose up -d --force-recreate --pull never android
for i in {1..60}; do
    if [[ $(docker compose exec -T android /system/bin/getprop sys.boot_completed 2>/dev/null || true) == 1 ]]; then break; fi
    sleep 3
done
systemctl enable --now relay-avito-watch.timer
bash enable.sh
systemctl start relay-avito-watch.service
for n in relay-redroid-android-1 relay-redroid-listener-1 avito-forwarder-telegram-1; do
    docker inspect -f '{{.Name}} {{.HostConfig.RestartPolicy.Name}} {{.State.Status}}' "$n"
    test "$(cat "/run/relay-avito-watch/$n.count")" = 0
done
systemctl is-active relay-avito-watch.timer
echo 'Автозапуск и контроль сервисов включены.'
