#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
echo 'reDroid запускается в привилегированном контейнере. ADB доступен на localhost.'
docker compose config -q
if ! grep -qw binder /proc/filesystems; then
    modprobe binder_linux devices=binder,hwbinder,vndbinder
fi
docker compose up -d android
for i in {1..60}; do
    ready=$(docker compose exec -T android /system/bin/getprop sys.boot_completed 2>/dev/null || true)
    if [[ "$ready" == 1 ]]; then
        echo 'Android загрузился.'
        docker compose exec -T android /system/bin/getprop ro.build.version.release
        docker compose exec -T android /system/bin/getprop ro.product.cpu.abilist
        exit 0
    fi
    sleep 3
done
docker compose ps -a
echo 'Android не подтвердил загрузку за 3 минуты.'
exit 1
