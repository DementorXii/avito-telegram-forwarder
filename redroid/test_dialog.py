import unittest
from unittest.mock import Mock, patch
import tempfile
import os
import time
import json
import dialog
import relay
import replies


class ConversationTest(unittest.TestCase):
    def setUp(self):
        self.db = relay.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.execute("UPDATE flags SET value=1 WHERE name='auto'")
        self.send = Mock(return_value='ok')
        self.db.execute("INSERT INTO chats VALUES('init','',0)")

    def row(self,text,unread=True,live=True):
        row = relay.ChatRow(('chat',text,unread,'Карточка\n'+text))
        row.meta = ('Имя','Видеокарта Radeon',text)
        row.outgoing = text.startswith('Вы:')
        relay.scan_chats(self.db,[row],live=live)
        return [row]

    def tick(self,rows,result=('reply','Сколько штук вам нужно?')):
        self.db.execute('UPDATE scheduled SET ts=ts-11')
        with patch('dialog.generate',return_value=result):
            dialog.run_one(self.db,rows,relay.enqueue,self.send,'test')
            if dialog.active:
                dialog.active[1].result(timeout=2)
                dialog.run_one(self.db,rows,relay.enqueue,self.send,'test')

    def test_training_record(self):
        self.tick(self.row('Новая?'),('reply','Да, новая.'))
        q,status,draft,answer,review=self.db.execute('select question,status,draft,answer,review from ai_log').fetchone()
        self.assertEqual((q,status,draft,review),('Новая?','sent','Да, новая.','pending'))
        self.assertEqual(answer,self.send.call_args.args[3])
        self.tick(self.row('Уступите?'))
        self.row('Вы: Нет, спасибо',False)
        status,context,owner=self.db.execute('select status,context,owner_reply from ai_log order by id desc limit 1').fetchone()
        self.assertEqual((status,owner),('handoff','Нет, спасибо'))
        self.assertIn('Новая?',context)

    def test_log_redaction_and_expiry(self):
        self.row('test@example.org +0 (000) 000-00-00 https://example.org')
        q=self.db.execute('select question from ai_log').fetchone()[0]
        self.assertNotIn('example',q)
        self.assertNotIn('000',q)
        self.db.execute('update ai_log set ts=0')
        self.tick([])
        self.assertFalse(self.db.execute('select * from ai_log').fetchall())

    def test_log_cancel(self):
        self.row('Вот вопрос')
        self.row('Уже прочитано',False)
        self.assertEqual(self.db.execute('select status from ai_log').fetchone()[0],'cancelled')
        self.row('Ещё вопрос')
        dialog.init(self.db)
        self.assertEqual(self.db.execute('select status from ai_log order by id desc limit 1').fetchone()[0],'interrupted')

    def test_log_uncertain(self):
        self.send.side_effect=TimeoutError()
        self.tick(self.row('Новая?'))
        self.assertEqual(self.db.execute('select status from ai_log').fetchone()[0],'uncertain')

    def test_block_before_click(self):
        self.send.side_effect=replies.Refused('Не совпала реплика.')
        self.tick(self.row('Новая?'))
        self.assertEqual(self.db.execute('select status,reason from ai_log').fetchone(),
                         ('blocked','Не совпала реплика.'))

    def test_late_confirmation(self):
        with patch('replies.time.sleep'),patch('replies.inspect_chat',side_effect=[
                replies.Refused('Загрузка'),('Старое','old'),('Да,\nновая.','new')]) as inspect:
            replies.confirm_sent(Mock(),('name','item'),'Да, новая.','old')
            self.assertEqual(inspect.call_count,3)

    def test_repeated_text_not_confirmed(self):
        with patch('replies.time.sleep'),patch('replies.inspect_chat',return_value=('Да','old')):
            with self.assertRaises(replies.Unconfirmed):
                replies.confirm_sent(Mock(),('name','item'),'Да','old')

    def test_format_only(self):
        self.assertTrue(replies.same_text('Да,\u200b  новая.','Да, новая.'))
        self.assertFalse(replies.same_text('Да, новая.','Да, новая?'))
        self.assertFalse(replies.same_text('Да, новая.','Да, новая. Скидка?'))

    def test_android_submit_once(self):
        import sys
        pkg='package="com.avito.android"'
        def node(name,text='',inner='',extra=''):
            return f'<node {pkg} resource-id="{name}" text="{text}" {extra}>{inner}</node>'
        root=node('messenger_channels_screen_root',inner=node('chat_list_element',inner=
            node('chat_title','Имя')+node('item_name','GPU')+node('last_message','Она новая?')+
            node('chat_list_item_unread_badge','1'),extra='bounds="[0,100][700,200]"'))
        key,sig,*_=next(replies.targets(replies.ET.fromstring(root)))
        def screen(msg,draft=''):
            header=node('channel_header',inner=node('name','Имя')+node('item_title','GPU'))
            field=node('message_input',inner=node('field',draft,extra='class="android.widget.EditText"'))
            if draft:
                field+=node('submit_button',extra='enabled="true"')
            style='class="android.widget.TextView" bounds="[136,520][300,550]"'
            listing=node('message_list_compose_view',inner=node('text',msg,extra=style)+
                node('time','10:15',extra=style),extra='bounds="[0,100][720,1000]"')
            return node('channel_screen_root',inner=header+field+listing)
        for confirmed in [True,False]:
            device=Mock()
            device.return_value.count=1
            device.return_value.exists=False
            device.shell.return_value.output='10:15'
            before=screen('Она  новая?')
            device.dump_hierarchy.side_effect=[root,before,before,screen('Она  новая?','Да'),before]+[
                screen('Да') if confirmed else before]*4
            with patch.dict(sys.modules,{'uiautomator2':Mock(connect=Mock(return_value=device))}),patch('replies.time.sleep'):
                if confirmed:
                    self.assertTrue(replies.operate('test',key,sig,'Да',automatic=True))
                else:
                    with self.assertRaises(replies.Unconfirmed):
                        replies.operate('test',key,sig,'Да',automatic=True)
                device.return_value.click.assert_called_once()

    def test_ai(self):
        self.tick(self.row('Какая погода?'),('reply','Я больше по видеокартам. Что вас интересует?'))
        self.assertIn('больше по видеокартам',self.send.call_args.args[3])
        self.tick(self.row('А можно чуть гуманнее?'),('trade',''))
        self.assertIn('Торг',dialog.manual(self.db,'chat')[0])
        self.send.assert_called_once()

    def test_reject(self):
        for msg in ('Дам скидку','Есть в наличии','Гарантия 2 года','Напишите https://example.com',''):
            self.assertTrue(dialog.validate('reply',msg,'GPU',[])[1])
        self.assertTrue(dialog.validate('purchase','','GPU',[])[1])
        self.assertTrue(dialog.validate('reply','Новый.','GPU',[('auto','Новый.')])[1])

    def test_leads(self):
        for msg in ('Где забрать?', 'Беру', 'По рукам', 'За 45?', '40к устроит?', 'Уступите?', 'Когда подъехать?'):
            self.assertTrue(dialog.lead(msg),msg)

    def test_stale(self):
        rows=self.row('Добрый день')
        self.db.execute('UPDATE scheduled SET ts=ts-11')
        with patch('dialog.generate',return_value=('reply','Добрый день!')):
            dialog.run_one(self.db,rows,relay.enqueue,self.send,'test')
            dialog.active[1].result(timeout=2)
            self.tick(self.row('Беру'))
            self.send.assert_not_called()
            self.assertIsNone(dialog.active)

    def test_auto_once(self):
        rows=self.row('Новая?')
        dialog.run_one(self.db,rows,relay.enqueue,self.send,'test')
        self.send.assert_not_called()
        self.tick(rows)
        self.tick(self.row('Новая?'))
        self.send.assert_called_once()
        self.assertTrue(self.send.call_args.kwargs['automatic'])
        self.assertEqual([role for role,_ in dialog.history(self.db,'chat')],['buyer','auto'])

    def test_context(self):
        self.tick(self.row('В наличии?'))
        self.tick(self.row('2'))
        self.assertIn('количество',dialog.manual(self.db,'chat')[0])
        self.send.assert_called_once()

    def test_alert(self):
        self.row('Привет')
        self.tick(self.row('За 45к заберу сегодня'))
        self.send.assert_not_called()
        reason=dialog.manual(self.db,'chat')[0]
        self.assertIn('Торг',reason)
        self.assertIn('купить',reason)
        self.assertIn('🔥',self.db.execute('SELECT body FROM jobs ORDER BY rowid DESC').fetchone()[0])
        self.tick(self.row('Новая?'))
        self.send.assert_not_called()

    def test_owner(self):
        self.row('Новая?')
        self.tick(self.row('Вы: Да',False))
        self.assertIsNotNone(dialog.manual(self.db,'chat'))
        self.send.assert_not_called()

    def test_unknown_result(self):
        self.send.side_effect=TimeoutError()
        rows=self.row('Новая?')
        self.tick(rows)
        self.tick(rows)
        self.send.assert_called_once()
        self.assertTrue(dialog.manual(self.db,'chat'))

    def test_pause(self):
        rows=self.row('Новая?')
        replies.process(self.db,dict(text='/pause',action='',date=time.time()),[],relay.enqueue,'test')
        self.tick(rows)
        self.assertFalse(dialog.enabled(self.db))
        self.send.assert_not_called()

    def test_timeout(self):
        rows=self.row('Проверите?')
        self.db.execute('UPDATE scheduled SET ts=ts-110')
        self.tick(rows)
        self.send.assert_not_called()
        self.assertTrue(dialog.manual(self.db,'chat'))

    def test_followup(self):
        self.assertFalse(dialog.lead('Здравствуйте! Я помощник продавца. Товар новый.'))
        for i in range(5):
            self.tick(self.row('Вопрос '+str(i)),('reply','Ответ '+chr(1072+i)))
        self.assertEqual(self.send.call_count,5)

    def test_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path=os.path.join(folder,'events.db')
            db=relay.connect(path)
            with db:
                dialog.pause(db,'chat','Торг')
                for i in range(16):
                    dialog.remember(db,'chat','buyer',str(i))
                db.execute("INSERT INTO scheduled VALUES('next','sig','text',0)")
            db.close()
            db=relay.connect(path)
            self.assertEqual(len(dialog.history(db,'chat')),12)
            self.assertFalse(dialog.history(db,'other'))
            self.assertEqual(dialog.manual(db,'chat')[0],'Торг')
            self.assertFalse(db.execute('SELECT * FROM scheduled').fetchall())
            db.close()
        self.tick(self.row('Привет',live=False))
        self.send.assert_not_called()

    def test_incoming_side_and_time(self):
        raw='<node resource-id="message_list_compose_view" package="com.avito.android" bounds="[0,144][720,1048]"><node class="android.widget.TextView" text="Привет" bounds="[136,942][300,983]"/><node class="android.widget.TextView" text="23:59"/></node>'
        tree=replies.ET.fromstring(raw)
        replies.fresh_incoming(tree,'Привет','00:00')
        with self.assertRaises(replies.Refused):
            replies.fresh_incoming(tree,'Привет','00:30')
        with self.assertRaises(replies.Refused):
            replies.fresh_incoming(replies.ET.fromstring(raw.replace('136','450')),'Привет','00:00')

    def test_ai_context(self):
        with self.db:
            dialog.remember(self.db,'chat','buyer','В Москву')
            dialog.remember(self.db,'chat','auto','Понял')
            dialog.remember(self.db,'other','buyer','Чужое')
            self.db.execute('INSERT INTO cards VALUES(1,?,?)',(json.dumps(['chat','sig','body']),time.time()))
        with patch('replies.operate',return_value=('Имя','GPU','А срок?','А срок?','stamp')),patch('replies.suggest',return_value='Уточню') as ai:
            replies.process(self.db,dict(text='/ai',action='',date=time.time(),reply=1),[],relay.enqueue,'test')
            replies.pending['chat'][0].result(timeout=2)
            replies.collect(self.db,relay.enqueue)
            ai.assert_called_once_with('GPU','А срок?',[('Покупатель','В Москву'),('Продавец','Понял')])

