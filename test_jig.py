import json
from controller import GROUPS, Link, decode
from unittest.mock import Mock
import os
import unittest
from unittest.mock import patch
import jig
from controller import options, script


class Parsing(unittest.TestCase):
    def test_options(self):
        self.assertIn('4 Quarter', options('2mi'))
        self.assertEqual(options('custom','[0=off,1=on]'), ['0 off','1 on'])
        self.assertFalse(options('1tr'))

    def test_script(self):
        self.assertEqual(script('; comment\nG21\nG91 ; relative'), ['G21','G91'])
        with self.assertRaises(ValueError):
            script('G21\n!')


@unittest.skipUnless(hasattr(os,'openpty') and os.getenv('DISPLAY'), 'Linux desktop test')
class Desktop(unittest.TestCase):
    def test_port(self):
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        os.set_blocking(master, False)
        app = jig.App()
        self.addCleanup(app.close)
        app.update()
        app.port.set(os.ttyname(slave))
        app.toggle()
        link = app.link
        link.ready = 0

        def expect(data):
            self.assertEqual(os.read(master,1024), data)

        def reply(data):
            os.write(master,data)
            import time
            time.sleep(.01)
            link.poll()

        app.tick()
        for key in ['fb','fv','hv', *GROUPS]:
            expect(('{"'+key+'":null}\n').encode())
            value = {'fb':440.21, 'fv':0.97, 'hv':8, 'sys':{'jv':3},
                     '2':{'mi':8,'tr':60.0}}.get(key, {'x':0})
            reply((json.dumps({'r':{key:value},'f':[1,0,10,123]})+'\n').encode())
        self.assertEqual(json.loads(app.backup)['2tr'],60)
        app.table.selection_set('2mi')
        app.update()
        self.assertEqual(app.value.get(),'8 Eighth')
        app.value.current(2)
        with patch.object(jig.messagebox,'askokcancel', return_value=True):
            app.setting(True)
        expect(b'{"2mi":4}\n')
        reply(b'{r:{2mi:4,f:[1,0,10,1]}}\n')
        expect(b'{"2mi":null}\n')
        reply(b'{"r":{"2mi":4},"f":[1,0,10,1]}\n')
        self.assertEqual(app.value.get(),'4 Quarter')
        with patch.object(jig.messagebox,'askokcancel', return_value=True):
            app.move('G21\nG91\nG1 Y1 F10')
        expect(b'{"gc":"G21"}\n')
        reply(b'{sr:{posy:45,stat:5}}\n{qr:12}\n{"r":{},')
        self.assertEqual(app.live['posy'],45)
        with self.assertRaises(BlockingIOError):
            os.read(master,100)
        reply(b'"f":[1,0,10,0]}\n')
        expect(b'{"gc":"G91"}\n')
        reply(b'{"r":{},"f":[1,20,10,0]}\n')
        self.assertTrue(link.blocked)
        link.hold()
        expect(b'!')


class Protocol(unittest.TestCase):
    def setUp(self):
        self.port = Mock()
        self.port.write.side_effect = len
        self.port.in_waiting = 0
        self.link = Link(self.port, Mock(), Mock(), Mock())
        self.link.ready = 0
        self.link.start([{'gc':'G21'},{'gc':'G91'}])

    def test_timeout(self):
        self.port.read.return_value = b''
        self.link.deadline = 0
        self.link.poll()
        self.assertTrue(self.link.blocked)

    def test_alarm_after_ack(self):
        self.port.read.return_value = b'{r:{},f:[1,0,9,10]}\n{sr:{stat:2}}\n'
        self.link.poll()
        self.assertTrue(self.link.blocked)
        self.port.write.assert_called_once()

    def test_bad_footer(self):
        self.port.read.return_value = b'{"r":{}}\n'
        self.link.poll()
        self.assertTrue(self.link.blocked)

    def test_relaxed(self):
        self.assertEqual(decode('{msg:"abc,foo:12",2:{tr:60}}')['msg'],'abc,foo:12')
