import hashlib
import http.client
import re
import shlex
import socket
import sqlite3
import subprocess
import time
import xml.etree.ElementTree as ET
import os
import json
import replies
import dialog
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DEVICE = 'android:5555'
PACKAGE = 'com.avito.android'


class ChatRow(tuple):
    """Keep the original card tuple and the unformatted fields separately."""
    pass


def parse_chats(xml):
    start = xml.find('<hierarchy')
    end = xml.find('</hierarchy>')
    if start < 0 or end < start:
        return None
    root = ET.fromstring(xml[start:end + len('</hierarchy>')])

    def resource(node):
        return node.get('resource-id', '').split('/')[-1]

    nodes = [n for n in root.iter('node') if n.get('package') == PACKAGE]
    if not any(resource(n) == 'messenger_channels_screen_root' for n in nodes):
        return None
    rows = []
    for row in nodes:
        if resource(row) != 'chat_list_element':
            continue
        fields = {resource(n): n.get('text', '').strip() for n in row.iter('node')}
        title = fields.get('chat_title')
        item = fields.get('item_name', '')
        text = fields.get('last_message')
        if not title or not text:
            continue
        key = hashlib.sha256((title + '\0' + item).encode()).hexdigest()
        badge = fields.get('chat_list_item_unread_badge')
        unread = badge is not None and not text.lower().startswith(('вы:', 'я:'))
        signature = hashlib.sha256((text + '\0' + (badge or '')).encode()).hexdigest()
        body = '\n'.join(filter(None, ('Авито · Непрочитанное', title[:120], item[:200], text[:800])))
        entry = ChatRow((key,signature,unread,body))
        entry.meta = title,item,text
        entry.outgoing = text.lower().startswith(('вы:', 'я:'))
        rows.append(entry)
    return rows


def enqueue(db, body, target=None):
    db.execute('INSERT INTO jobs(body,ts,target) VALUES (?,?,?)',
               (body, time.time(), json.dumps(target) if target else None))


def scan_chats(db, rows, live=False):
    if not rows:
        return False
    with db:
        first = not db.execute("SELECT 1 FROM chats WHERE id='init'").fetchone()
        if first:
            db.execute("INSERT INTO chats VALUES ('init','',0)")
            enqueue(db, f'Авито · Наблюдение за списком включено. Видно превью: {len(rows)}. '
                        'Старые сообщения пропущены. Жду новое входящее.')
        counts = Counter(r[0] for r in rows)
        for row in rows:
            key,sig,unread,body = row
            old = db.execute('SELECT sig,unread FROM chats WHERE id=?', (key,)).fetchone()
            if counts[key]>1:
                if not dialog.manual(db,key):
                    dialog.pause(db,key,'Одинаковые имя и объявление')
                    enqueue(db,'Совпали имя и объявление. Проверь чаты вручную.')
                continue
            meta = getattr(row,'meta',None)
            previous = db.execute('SELECT digest FROM previews WHERE chat=?',(key,)).fetchone()
            if meta:
                digest = hashlib.sha256(meta[2].encode()).hexdigest()
                db.execute('INSERT OR REPLACE INTO previews VALUES (?,?)',(key,digest))
                if (not first and old and previous and previous[0]!=digest and not unread
                        and not getattr(row,'outgoing',False)):
                    # A second device can clear the badge before this device polls.
                    # Do not assume direction or permit AI sends on this signal.
                    notice = body.replace('Авито · Непрочитанное','Авито · Изменилось превью без отметки',1)
                    enqueue(db,notice+'\n\nПроверь чат вручную. Автоответ не отправлялся.',[key,sig,notice])
                    print('Changed preview without unread badge')
            if not first and unread and old != (sig, 1):
                notice = dialog.incoming(db,key,sig,body,getattr(row,'meta',None),live)
                enqueue(db, notice,
                        [key,sig,body])
            if not unread:
                dialog.finish(db,key,'cancelled','read')
                db.execute('DELETE FROM scheduled WHERE chat=?',(key,))
                if getattr(row,'outgoing',False) and old and old[0]!=sig:
                    sent = row.meta[2].split(':',1)[1].strip()
                    past = dialog.history(db,key)
                    if sent and (not past or past[-1][1]!=sent):
                        dialog.remember(db,key,'owner',sent)
                        dialog.pause(db,key,'Ответ продавца в Авито')
            db.execute('INSERT OR REPLACE INTO chats VALUES (?,?,?)', (key, sig, int(unread)))
    return True


def foreground():
    activity = shell('dumpsys', 'activity', 'activities')
    for line in activity.splitlines():
        if 'topResumedActivity=' in line:
            match = re.search(r'\bu\d+ ([\w.]+)/', line)
            if match:
                return match[1]
    return ''


def messages_tab(xml):
    start, end = xml.find('<hierarchy'), xml.find('</hierarchy>')
    if start < 0 or end < start:
        return None
    root = ET.fromstring(xml[start:end + 12])
    for bar in root.iter('node'):
        if bar.get('resource-id') != PACKAGE + ':id/bottom_navigation':
            continue
        for label in bar.iter('node'):
            if (label.get('resource-id') != PACKAGE + ':id/bn_title'
                    or label.get('text') not in ('Сообщения', 'Messages')
                    or label.get('selected') != 'false'):
                continue
            box = re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', label.get('bounds',''))
            if box:
                x,y,right,bottom = map(int,box.groups())
                if right > x and bottom > y:
                    return (x+right)//2, (y+bottom)//2
    return None


def read_chats(recover=False):
    app = foreground()
    if app in ('com.android.launcher3', 'com.google.android.apps.nexuslauncher') and recover:
        shell('am','start','-a','android.intent.action.MAIN','-c',
              'android.intent.category.LAUNCHER','-p',PACKAGE)
        print('Открываю Авито')
        return None
    if app != PACKAGE:
        return None
    raw = subprocess.run(['adb', '-s', DEVICE, 'exec-out', 'uiautomator', 'dump', '/dev/tty'],
                         capture_output=True, encoding='utf8', timeout=15, check=True)
    rows = parse_chats(raw.stdout)
    if recover and rows is None:
        tab = messages_tab(raw.stdout)
        if tab and foreground() == PACKAGE:
            shell('input','tap',*map(str,tab))
            print('Возвращаю список сообщений')
    return rows


def shell(*args):
    result = subprocess.run(['adb', '-s', DEVICE, 'shell', shlex.join(args)],
                            capture_output=True, text=True, timeout=12, check=True)
    return result.stdout


def preview(raw):
    lines = []
    for field in ('title', 'bigText', 'text'):
        match = re.search(r'(?m)^[ \t]*android\.' + field + r'=\w+[ \t]*\((.+)\)[ \t]*$', raw)
        if match and match[1].strip():
            lines.append(match[1].strip()[:900])
            if field != 'title':
                break
    return '\n'.join(lines) or 'Новое уведомление. Текст недоступен.'


def keys(raw):
    return [k for k in raw.splitlines() if k.startswith('0|' + PACKAGE + '|')]


def scan(db, rows):
    with db:
        ready = db.execute('PRAGMA user_version').fetchone()[0]
        active = set()
        for key, raw in rows:
            if not raw.strip() or 'NotificationRecord' not in raw:
                continue
            ident = hashlib.sha256(key.encode()).hexdigest()
            active.add(ident)
            body = preview(raw)
            sig = hashlib.sha256(body.encode()).hexdigest()
            old = db.execute('SELECT sig FROM seen WHERE id=?', (ident,)).fetchone()
            if not old or old[0] != sig:
                if ready:
                    db.execute('INSERT INTO jobs(body,ts) VALUES (?,?)', ('Авито · Android\n' + body, time.time()))
                db.execute('INSERT OR REPLACE INTO seen VALUES (?,?)', (ident, sig))
        for ident, in db.execute('SELECT id FROM seen').fetchall():
            if ident not in active:
                db.execute('DELETE FROM seen WHERE id=?', (ident,))
        db.execute('DELETE FROM jobs WHERE ts<?', (time.time()-86400,))
        db.execute('PRAGMA user_version=1')


class Bridge(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(35)
        self.sock.connect('/bridge/telegram.sock')


class BridgeError(OSError):
    def __init__(self,response):
        self.status = response.status
        self.delay = 0
        if self.status == 429:
            try:
                self.delay = max(1,int(response.getheader('Retry-After')))
            except (TypeError,ValueError):
                self.delay = 90
        super().__init__(self.status)


def retry_at(operation,error,default):
    delay = getattr(error,'delay',0) or default
    print('Telegram',operation,type(error).__name__,getattr(error,'status',0),'retry_seconds',delay)
    return time.time()+delay


def exchange(path, data):
    client = Bridge('localhost')
    try:
        client.request('POST', path, json.dumps(data,ensure_ascii=False).encode())
        response = client.getresponse()
        if response.status != 200:
            raise BridgeError(response)
        return json.loads(response.read())
    finally:
        client.close()


def deliver(db):
    job = db.execute('SELECT rowid,body,target FROM jobs ORDER BY rowid LIMIT 1').fetchone()
    if not job:
        return
    if job[2]:
        target = json.loads(job[2])
        write = len(target)==4 and target[3].get('write') is True
        if write:
            target = target[:3]
        result = exchange('/notify',dict(text=job[1],confirm=len(target)==4,write=write))
        with db:
            db.execute('INSERT OR REPLACE INTO cards VALUES (?,?,?)',(result['id'],json.dumps(target),time.time()))
            db.execute('DELETE FROM jobs WHERE rowid=?',(job[0],))
    else:
        client = Bridge('localhost')
        try:
            client.request('POST', '/send', job[1].encode())
            response = client.getresponse()
            if response.status != 200:
                raise BridgeError(response)
            with db:
                db.execute('DELETE FROM jobs WHERE rowid=?', (job[0],))
        finally:
            client.close()
    print('Уведомление доставлено')


def connect(path):
    db = sqlite3.connect(path)
    db.executescript('CREATE TABLE IF NOT EXISTS seen(id TEXT PRIMARY KEY,sig TEXT);'
                     'CREATE TABLE IF NOT EXISTS previews(chat TEXT PRIMARY KEY,digest TEXT);'
                     'CREATE TABLE IF NOT EXISTS chats(id TEXT PRIMARY KEY,sig TEXT,unread INTEGER);'
                     'CREATE TABLE IF NOT EXISTS cards(id INTEGER PRIMARY KEY,target TEXT,ts REAL);'
                     'CREATE TABLE IF NOT EXISTS cursor_tg(offset INTEGER);'
                     'CREATE TABLE IF NOT EXISTS jobs(body TEXT,ts REAL);')
    if not any(c[1]=='target' for c in db.execute('PRAGMA table_info(jobs)')):
        db.execute('ALTER TABLE jobs ADD COLUMN target TEXT')
    dialog.init(db)
    return db


if __name__ == '__main__':
    db = connect('/state/events.db')
    online = False
    retry = 0
    poll_at = 0
    polling = ThreadPoolExecutor(max_workers=1)
    pending_poll = None
    ui = os.environ.get('AVITO_SOURCE', 'chats') == 'chats'
    last_good = time.monotonic()
    next_recovery = 0
    first_read = True
    for marker in ('list-ready','android-ready'):
        Path('/tmp',marker).unlink(missing_ok=True)
    warned = False
    while True:
        rows = None
        if ui and pending_poll is None and time.time()>=poll_at:
            cursor = db.execute('SELECT offset FROM cursor_tg').fetchone()
            pending_poll = polling.submit(exchange,'/updates',{'offset':cursor[0] if cursor else 0})
        try:
            if not online:
                subprocess.run(['adb','connect',DEVICE], capture_output=True, timeout=15, check=True)
                if shell('getprop','sys.boot_completed').strip() != '1':
                    raise OSError()
            if ui:
                now = time.monotonic()
                recover = now >= next_recovery and (first_read or now-last_good >= 45)
                if recover:
                    next_recovery = now + 15
                rows = read_chats(recover)
                if scan_chats(db, rows, live=not first_read and online and now-last_good<30):
                    if first_read:
                        print('Список распознан')
                    first_read = False
                    if warned:
                        with db:
                            enqueue(db, 'Авито · Список чатов снова доступен.')
                    warned = False
                    last_good = time.monotonic()
                    Path('/tmp/list-ready').touch()
            else:
                listing = shell('cmd','notification','list')
                if 'Exception' in listing or 'Unknown command' in listing:
                    raise OSError()
                scan(db, [(k,shell('cmd','notification','get',k)) for k in keys(listing)])
            if not online:
                print('Подключено к Android')
                if not ui and not Path('/state/confirmed').exists():
                    with db:
                        db.execute('INSERT INTO jobs(body,ts) VALUES (?,?)',
                                   ('Форвардер подключился к Android. Жду новые уведомления Авито.',time.time()))
                    Path('/state/confirmed').touch()
            online = True
            Path('/tmp/android-ready').touch()
        except (OSError,subprocess.SubprocessError,ET.ParseError,UnicodeError):
            online = False
            print('Ожидание Android')
        Path('/tmp/heartbeat').touch()
        replies.collect(db,enqueue)
        with db:
            db.execute('DELETE FROM jobs WHERE ts<?', (time.time()-86400,))
            db.execute('DELETE FROM cards WHERE ts<?', (time.time()-86400,))
            if ui and not warned and time.monotonic()-last_good > 90:
                enqueue(db, 'Авито · Не вижу список чатов. Открой «Сообщения» в reDroid и оставь список на экране.')
                warned = True
        if pending_poll is not None and pending_poll.done():
            completed,pending_poll = pending_poll,None
            try:
                replies.poll(db, rows, lambda *_:completed.result(), enqueue, DEVICE)
                dialog.run_one(db,rows,enqueue,replies.operate,DEVICE)
            except (OSError,http.client.HTTPException,ValueError) as exc:
                poll_at = retry_at('poll',exc,20)
                if getattr(exc,'delay',0):
                    retry = max(retry,poll_at)
        if time.time() >= retry:
            try:
                deliver(db)
            except (OSError,http.client.HTTPException,ValueError) as exc:
                retry = retry_at('delivery',exc,30)
                if getattr(exc,'delay',0):
                    poll_at = max(poll_at,retry)
        time.sleep(3 if online else 20)
