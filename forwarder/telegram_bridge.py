import json
import os
import socketserver
import sys
import time
import http.client
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler
from pathlib import Path


def request_api(token, method, args, proxy_file=Path('.proxy')):
    url = proxy_file.read_text().strip()
    proxy = urllib.request.ProxyHandler({'https': url} if url else {})
    opener = urllib.request.build_opener(proxy)
    req = urllib.request.Request('https://api.telegram.org/bot' + token + '/' + method,
                                 json.dumps(args).encode(), {'Content-Type': 'application/json'})
    timeout = {'getUpdates':8, 'answerCallbackQuery':4}.get(method,28)
    with opener.open(req, timeout=max(timeout, int(args.get('timeout',0))+5)) as response:
        return json.load(response)['result']


def owner_updates(updates, owner, bot):
    result = []
    for update in updates:
        cb = update.get('callback_query', {})
        message = cb.get('message') if cb else update.get('message')
        if not message:
            continue
        chat = message.get('chat', {})
        if (chat.get('type') != 'private' or str(chat.get('id')) != owner
                or str((cb or message).get('from', {}).get('id')) != owner):
            continue
        reply = message if cb else message.get('reply_to_message', {})
        reply_id = reply.get('message_id') if str(reply.get('from', {}).get('id')) == bot else None
        if cb and not reply_id:
            continue
        result.append(dict(id=update['update_id'], reply=reply_id,
                           text='' if cb else message.get('text',''),
                           date=message.get('date',0), action=cb.get('data',''),
                           callback=cb.get('id')))
    return result


MENU = {'💬 Чаты':'/chats', '📊 Статус':'/status', '⏸ Пауза ИИ':'/pause',
        '▶️ Включить ИИ':'/auto', '❓ Помощь':'/help'}


def keyboard(card, confirm):
    if not card:
        labels = list(MENU)
        return dict(keyboard=[labels[:2],labels[2:4],labels[4:]],resize_keyboard=True,
                    is_persistent=True)
    rows = [[('Отправить в Авито','send'),('Отменить','cancel')]] if confirm else [
        [('✍️ Ответить','write'),('🤖 Черновик ИИ','ai')],
        [('🙋 Забрать чат','take'),('▶️ Вернуть ИИ','resume')],
        [('📜 История','history'),('☰ Меню','menu')]]
    return {'inline_keyboard':[[dict(text=t,callback_data=a) for t,a in row] for row in rows]}


def exchange(path, data):
    token, owner = os.environ['BOT_TOKEN'], os.environ['OWNER_ID']
    def api(method, **kwargs):
        return request_api(token, method, kwargs, Path('/run/tg-proxy'))
    if path == '/updates':
        for attempt in range(2):
            try:
                updates = api('getUpdates', offset=int(data['offset']), timeout=0, limit=20,
                              allowed_updates=['message','callback_query'])
                break
            except (OSError,http.client.HTTPException) as exc:
                status = getattr(exc,'code',0)
                if attempt or (status and status not in (502,503,504)):
                    raise
                print('getUpdates retry',type(exc).__name__,status,flush=True)
                time.sleep(0.5)
        events = owner_updates(updates, owner, token.split(':')[0])
        for e in events:
            if not e['callback']:
                e['text'] = MENU.get(e['text'],e['text'])
            if e['callback']:
                try:
                    api('answerCallbackQuery',callback_query_id=e['callback'])
                except (OSError,http.client.HTTPException,ValueError):
                    pass
            # The listener consumes only through the first card action.
            if e['reply']:
                break
        return {'events':events, 'next':updates[-1]['update_id']+1 if updates else data['offset']}
    opts = {'reply_markup':keyboard(path=='/notify', data.get('confirm'))}
    if data.get('write'):
        opts['reply_markup'] = dict(force_reply=True,input_field_placeholder='Текст для покупателя')
    sent = api('sendMessage',chat_id=owner, text=data['text'],protect_content=True,
               link_preview_options={'is_disabled':True}, **opts)
    return {'id':sent['message_id']}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.connection.settimeout(5)
        try:
            size = int(self.headers.get('Content-Length', 0))
            if self.path not in ('/send','/notify','/updates') or not 0 < size <= 16384:
                self.send_error(400)
                return
            message = self.rfile.read(size).decode()
            result = exchange(self.path, {'text':message} if self.path=='/send' else json.loads(message))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(result).encode())
            return
        except urllib.error.HTTPError as error:
            print('Telegram HTTP',self.path,error.code,flush=True)
            self.send_response(error.code)
            if error.code == 429:
                try:
                    delay = max(1,int(json.loads(error.read(4096))['parameters']['retry_after']))
                except (OSError,ValueError,KeyError,TypeError,OverflowError,http.client.HTTPException):
                    delay = 90
                self.send_header('Retry-After', str(delay))
        except Exception as error:
            print('Bridge failure',type(error).__name__,flush=True)
            self.send_response(503)
        self.end_headers()


if __name__ == '__main__':
    sock = Path('/bridge/telegram.sock')
    sock.unlink(missing_ok=True)
    with socketserver.ThreadingUnixStreamServer(str(sock), Handler) as server:
        sock.chmod(0o666)
        server.serve_forever()
