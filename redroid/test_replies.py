import json
import time
import unittest
from unittest.mock import patch
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'forwarder'))
import telegram_bridge
import replies
import relay


class ReplyTest(unittest.TestCase):
    def setUp(self):
        self.db = relay.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.execute("UPDATE flags SET value=1 WHERE name='auto'")
        self.card(1,['key','sig','body'])
        self.op = patch('replies.operate').start()
        self.addCleanup(patch.stopall)
        self.op.return_value = ('user','item','preview','question','stamp')

    def card(self,mid,target,age=0):
        self.db.execute('INSERT INTO cards VALUES (?,?,?)',(mid,json.dumps(target),time.time()-age))

    def do(self,mid,text='',action=''):
        replies.process(self.db,dict(reply=mid,text=text,action=action,date=time.time()),
                        [],relay.enqueue,'android')

    def test_buttons(self):
        import dialog
        self.do(1,action='take')
        self.assertTrue(dialog.manual(self.db,'key'))
        self.do(1,action='history')
        self.do(1,action='resume')
        self.assertFalse(dialog.manual(self.db,'key'))
        self.do(1,action='menu')
        self.op.assert_not_called()
        self.assertEqual(self.db.execute('select count(*) from jobs').fetchone()[0],4)

    def test_write(self):
        self.do(1,action='write')
        with patch('relay.exchange',return_value={'id':12}) as bridge:
            relay.deliver(self.db)
            self.assertTrue(bridge.call_args.args[1]['write'])
            self.assertFalse(bridge.call_args.args[1]['confirm'])
        self.do(12,action='send')
        self.op.assert_not_called()
        self.do(12,'Добрый вечер')
        self.op.assert_called_once_with('android','key','sig')

    def test_markup(self):
        with patch.dict('os.environ',BOT_TOKEN='123:test',OWNER_ID='1'),patch('telegram_bridge.request_api',return_value={'message_id':9}) as api:
            for args,field in [({},'keyboard'),({'write':True},'force_reply'),({'confirm':True},'inline_keyboard'),({'confirm':False},'inline_keyboard')]:
                telegram_bridge.exchange('/notify' if args else '/send',dict(text='test',**args))
                markup=api.call_args.args[2]['reply_markup']
                self.assertIn(field,markup)
                if field=='inline_keyboard':
                    actions={b['callback_data'] for row in markup[field] for b in row}
                    self.assertEqual(actions,{'send','cancel'} if args['confirm'] else {'write','take','resume','ai','history','menu'})
            for label,command in telegram_bridge.MENU.items():
                api.return_value=[{'update_id':3,'message':{'chat':{'id':1,'type':'private'},'from':{'id':1},'text':label}}]
                self.assertEqual(telegram_bridge.exchange('/updates',{'offset':0})['events'][0]['text'],command)

    def test_owner(self):
        msg = dict(chat=dict(id=1,type='private'),message_id=3)
        m = {'chat':msg['chat'],'from':{'id':1},'reply_to_message':{**msg,'from':{'id':123}}}
        self.assertEqual(telegram_bridge.owner_updates([{'message':m,'update_id':1}],'1','123')[0]['reply'],3)
        m['from']['id']=2
        self.assertFalse(telegram_bridge.owner_updates([{'message':m}],'1','123'))
        m['from']['id']=1
        m['chat']['type']='group'
        self.assertFalse(telegram_bridge.owner_updates([{'message':m}],'1','123'))

    def test_transient_poll_only(self):
        import os
        with patch.dict(os.environ,BOT_TOKEN='123:test',OWNER_ID='1'), patch('telegram_bridge.time.sleep'), patch('telegram_bridge.request_api') as api:
            api.side_effect=[TimeoutError(),[]]
            self.assertEqual(telegram_bridge.exchange('/updates',{'offset':55}),{'events':[],'next':55})
            self.assertEqual(api.call_count,2)
            self.assertEqual(api.call_args_list[0],api.call_args_list[1])
            api.reset_mock()
            api.side_effect=TimeoutError()
            with self.assertRaises(TimeoutError):
                telegram_bridge.exchange('/notify',{'text':'test'})
            self.assertEqual(api.call_count,1)

    def test_rate_limit(self):
        import os,urllib.error
        with patch.dict(os.environ,BOT_TOKEN='123:test',OWNER_ID='1'), patch('telegram_bridge.request_api') as api:
            api.side_effect=urllib.error.HTTPError('test',429,'limited',{},None)
            with self.assertRaises(urllib.error.HTTPError):
                telegram_bridge.exchange('/updates',{'offset':5})
            api.assert_called_once()
        with patch('relay.Bridge') as client,patch('relay.time.time',return_value=100):
            response=client.return_value.getresponse.return_value
            response.status=429
            response.getheader.return_value='48'
            relay.enqueue(self.db,'queued',['key','sig','body'])
            with self.assertRaises(relay.BridgeError) as error:
                relay.deliver(self.db)
            self.assertEqual(relay.retry_at('delivery',error.exception,30),148)
            self.assertEqual(self.db.execute('SELECT count(*) FROM jobs').fetchone()[0],1)

    def test_pause_survives_reconnect(self):
        import dialog
        self.do(None,'/pause')
        dialog.init(self.db)
        self.assertFalse(dialog.enabled(self.db))
        with self.db:
            notice=dialog.incoming(self.db,'key','next','body',('Имя','GPU','Новая?'),True)
        self.assertIn('Ручной',notice)
        self.assertFalse(self.db.execute('SELECT * FROM scheduled').fetchall())

    def test_manual(self):
        self.do(1,'Привет')
        self.op.assert_called_once_with('android','key','sig')
        target=json.loads(self.db.execute('select target from jobs').fetchone()[0])
        self.card(2,target)
        self.op.return_value='sent'
        self.do(2,action='send')
        self.do(2,action='send')
        self.assertEqual(self.op.call_count,2)
        self.op.assert_called_with('android','key','sig','Привет','stamp')

    def test_cancel_expiry(self):
        for mid,action,age in [(2,'cancel',0),(3,'send',400)]:
            self.card(mid,['key','sig','body',dict(draft='Hi',stamp='stamp')],age)
            self.do(mid,action=action)
            self.do(mid,action='send')
        self.op.assert_not_called()

    def test_ai(self):
        with patch('replies.suggest',return_value='Ответ') as model:
            self.do(1,action='ai')
            replies.pending['key'][0].result(timeout=3)
            replies.collect(self.db,relay.enqueue)
            model.assert_called_once_with('item','question')
            self.assertEqual(self.op.call_count,1)
            self.assertIn('Ответ',self.db.execute('select body from jobs order by rowid desc').fetchone()[0])

    def test_wrong_chat(self):
        duplicate = '<node package="com.avito.android" resource-id="channel_screen_root"/>'
        with self.assertRaises(replies.Refused):
            replies.inspect_chat(replies.ET.fromstring('<h>'+duplicate*2+'</h>'),('x','y'))


    def test_callback_authorization(self):
        cb=dict(id='1',data='send',message={'chat':{'id':1,'type':'private'},
                'message_id':15,'from':{'id':123}})
        cb['from']={'id':1}
        update={'update_id':10,'callback_query':cb}
        self.assertEqual(telegram_bridge.owner_updates([update],'1','123')[0]['action'],'send')
        cb['from']['id']=4
        self.assertFalse(telegram_bridge.owner_updates([update],'1','123'))

    def test_draft_send_flow(self):
        self.do(1,'Добрый день!')
        with patch('relay.exchange',return_value={'id':123}) as bridge:
            relay.deliver(self.db)
            self.assertTrue(bridge.call_args.args[1]['confirm'])
        self.op.return_value='ok'
        event=dict(id=99,reply=123,action='send',date=time.time(),text='')
        def exchange(path,arg):
            return {'events':[event] if arg['offset']<=99 else [],'next':100}
        for _ in range(2):
            replies.poll(self.db,[],exchange,relay.enqueue,'device')
        self.assertEqual(self.op.call_count,2)
        self.assertEqual(self.db.execute('SELECT offset FROM cursor_tg').fetchone()[0],100)

    def test_existing_database(self):
        import tempfile
        import sqlite3
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'old.db'
            db=sqlite3.connect(path)
            db.executescript("CREATE TABLE jobs(body TEXT, ts REAL); INSERT INTO jobs VALUES ('old',10);")
            db.close()
            db=relay.connect(path)
            self.assertEqual(db.execute('SELECT * FROM jobs').fetchall(),[('old',10,None)])
            db.close()

