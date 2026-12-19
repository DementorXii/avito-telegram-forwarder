import unittest
from unittest.mock import patch
import relay


class TestRelay(unittest.TestCase):
    def test_recovery(self):
        with patch('relay.foreground', return_value='com.android.launcher3'), patch('relay.shell') as shell:
            relay.read_chats(True)
            self.assertIn('com.avito.android',shell.call_args.args)
        with patch('relay.foreground', return_value='com.android.permissioncontroller'), patch('relay.shell') as shell:
            relay.read_chats(True)
            shell.assert_not_called()

    def test_tab(self):
        tree = ('<hierarchy><node resource-id="com.avito.android:id/bottom_navigation">'
                '<node resource-id="com.avito.android:id/bn_title" text="Сообщения" '
                'selected="false" bounds="[447,1146][561,1174]"/></node></hierarchy>')
        self.assertEqual(relay.messages_tab(tree), (504,1160))
        self.assertIsNone(relay.messages_tab(tree.replace('false','true')))
        self.assertIsNone(relay.messages_tab(tree.replace('bottom_navigation','chat_list_element')))
        self.assertIsNone(relay.messages_tab(tree.replace('Сообщения','Объявления')))

    def test_chats(self):
        db = relay.connect(':memory:')
        self.addCleanup(db.close)
        def node(name, value=''):
            return f'<node package="com.avito.android" resource-id="com.avito.android:id/{name}" text="{value}"/>'
        def screen(text, unread=True):
            msg = node('last_message', text) if text else ''
            badge = node('chat_list_item_unread_badge') if unread else ''
            raw = ('<hierarchy>' + node('messenger_channels_screen_root') +
                   '<node package="com.avito.android" resource-id="chat_list_element">' +
                   node('chat_title', 'Тест') + node('item_name', 'GPU') +
                   msg + badge + '</node></hierarchy>UI hierchary dumped')
            return relay.scan_chats(db, relay.parse_chats(raw))
        self.assertIsNone(relay.parse_chats('<hierarchy></hierarchy>'))
        self.assertTrue(screen('Первое'))
        self.assertFalse(screen(''))
        screen('Первое')
        screen('Цена?')
        screen('Цена?')
        screen('Вы: Ответ')
        screen('Тест',False)
        screen('Тест')
        jobs = db.execute('SELECT body FROM jobs').fetchall()
        self.assertEqual(len(jobs),4)
        self.assertIn('Цена?',jobs[1][0])
        self.assertIn('без отметки',jobs[2][0])
        self.assertIn('Тест',jobs[3][0])
        screen('Тест',False)
        self.assertEqual(db.execute('select count(*) from jobs').fetchone()[0],4)
        self.assertEqual(db.execute('select count(*) from scheduled').fetchone()[0],0)

    def test_filter(self):
        self.assertEqual(relay.keys('0|other|0\n0|com.avito.android|1\n0|com.avito.android.fake|2'),
                         ['0|com.avito.android|1'])

    def test_preview(self):
        self.assertEqual(relay.preview('        android.title=String (TEST-test)\n        android.text=String (relay-payload)\n'),
                         'TEST-test\nrelay-payload')
        self.assertEqual(relay.preview('  android.title=String(Имя)\n  android.text=String(Привет)\n'),
                         'Имя\nПривет')
        self.assertIn('недоступен', relay.preview(''))

    def test_queue(self):
        db = relay.connect(':memory:')
        self.addCleanup(db.close)
        def count():
            return db.execute('SELECT count(*) FROM jobs').fetchone()[0]
        def event(s):
            relay.scan(db,[('one','NotificationRecord\nandroid.text=String('+s+')')])
        event('первое')
        self.assertEqual(count(),0)
        event('второе')
        event('второе')
        self.assertEqual(count(),1)
        with patch('relay.Bridge') as client:
            client.return_value.getresponse.return_value.status=503
            with self.assertRaises(OSError):
                relay.deliver(db)
            self.assertEqual(count(),1)
            client.return_value.getresponse.return_value.status=200
            relay.deliver(db)
            self.assertEqual(count(),0)

