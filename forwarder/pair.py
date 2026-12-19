import json
import re
import secrets
import time
import urllib.error
from telegram_bridge import request_api
from pathlib import Path


def pair(path):
    lines = path.read_text().splitlines()
    settings = dict(line.split('=', 1) for line in lines if '=' in line)
    token = settings.get('BOT_TOKEN', '').strip()
    if not re.fullmatch(r'[0-9]+:[a-zA-Z0-9_-]+', token):
        raise SystemExit('Проверь формат BOT_TOKEN через sudoedit .env')

    def api(method, **args):
        try:
            return request_api(token, method, args)
        except urllib.error.HTTPError as exc:
            hint = {401: 'Проверь токен через sudoedit .env',
                    404: 'Проверь токен через sudoedit .env',
                    409: 'Другой процесс получает сообщения этого бота',
                    429: 'Повтори попытку позже'}.get(exc.code, '')
            raise SystemExit(f'Telegram {method} HTTP {exc.code}. {hint}') from None
        except (OSError, ValueError, KeyError):
            raise SystemExit(f'Нет корректного ответа Telegram на {method}. Проверь сеть.') from None

    name = api('getMe')['username']
    if re.fullmatch('[1-9][0-9]*', settings.get('OWNER_ID', '')):
        print(f'@{name} уже привязан.')
        return
    if api('getWebhookInfo')['url']:
        raise SystemExit('У бота активен webhook. Используй отдельного бота.')
    code = secrets.token_hex(10)
    print(f'Открой https://t.me/{name}?start={code} и нажми Старт.\n'
          f'Или отправь в личный чат @{name} всю строку ниже в течение 10 минут\n'
          f'/start {code}', flush=True)
    offset = 0
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        for update in api('getUpdates', offset=offset, timeout=15, allowed_updates=['message']):
            offset = update['update_id'] + 1
            msg = update.get('message', {})
            chat = msg.get('chat', {})
            if (chat.get('type') == 'private' and chat['id'] == msg['from']['id']
                    and msg.get('text', '').strip() == '/start ' + code):
                with path.open('a') as f:
                    f.write(f"\nOWNER_ID={chat['id']}\n")
                print('Telegram привязан.')
                return
    raise SystemExit('Время привязки истекло. Запусти setup.sh снова для получения новой ссылки.')


if __name__ == '__main__':
    pair(Path('.env'))
