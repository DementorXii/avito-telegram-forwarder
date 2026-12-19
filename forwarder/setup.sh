#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
trap 'echo "Установка остановлена, строка $LINENO. Смотри сообщение выше." >&2' ERR
echo '1/4 Сборка и проверка браузера'
touch .proxy
chmod 600 .proxy
docker compose build
docker compose run --rm -T forwarder node test.js
if [[ ! -s .env ]]; then
    read -rsp 'Токен отдельного бота @BotFather (ввод скрыт): ' token
    echo
    [[ $token =~ ^[0-9]+:[[:alnum:]_-]+$ ]] || exit 1
    printf 'BOT_TOKEN=%s\n' "$token" > .env
    unset token
fi
chmod 600 .env
echo '2/4 Проверка Telegram'
python3 pair.py
echo '3/4 Запуск форвардера'
docker compose up -d
sleep 4
docker compose ps -a
echo '4/4 Вход в Авито'
echo 'Открой http://127.0.0.1:16080/vnc.html и подключись в течение 10 минут.'
docker compose exec -T forwarder sh login.sh
