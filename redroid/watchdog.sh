#!/usr/bin/env bash
set -eu
cd /run/relay-avito-watch
now=$(date +%s)
check() {
    local name=$1 count=0 last=0
    shift
    # Respect manual stops and maintenance. Docker handles process exits.
    if [[ $(timeout 8 docker inspect -f '{{.State.Status}}' "$name" 2>/dev/null || true) != running ]]; then
        echo 0 > "$name.count"
        return
    fi
    if timeout 12 docker exec "$name" "$@" >/dev/null 2>&1; then
        echo 0 > "$name.count"
        return
    fi
    if [[ -f $name.count ]]; then read -r count < "$name.count"; fi
    if [[ -f $name.last ]]; then read -r last < "$name.last"; fi
    count=$((count + 1))
    echo "$count" > "$name.count"
    echo "$name: failed probe $count"
    if (( count >= 3 && now-last >= 900 )); then
        echo "$now" > "$name.last"
        echo 0 > "$name.count"
        echo "Restarting $name"
        timeout 45 docker restart -t 15 "$name"
    fi
}
check relay-redroid-android-1 /system/bin/sh -c 'test "$(/system/bin/getprop sys.boot_completed)" = 1 && /system/bin/cmd activity get-current-user >/dev/null'
check relay-redroid-listener-1 python -c 'import os,time; assert time.time()-os.stat("/tmp/heartbeat").st_mtime < 110 and time.time()-os.stat("/tmp/android-ready").st_mtime < 150'
check avito-forwarder-telegram-1 python -c 'import socket; s=socket.socket(socket.AF_UNIX); s.settimeout(6); s.connect("/bridge/telegram.sock"); s.sendall(b"POST /health HTTP/1.0\r\nContent-Length: 0\r\n\r\n"); assert b" 400 " in s.recv(256)'
