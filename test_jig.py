import json
from controller import GROUPS, Link, decode
from unittest.mock import Mock
import os
import unittest
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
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


@unittest.skipUnless(os.name == 'nt' or os.getenv('DISPLAY'), 'Tk display required')
class Controls(unittest.TestCase):
    def setUp(self):
        with patch.object(jig.App, 'scan'):
            self.app = jig.App()
        self.app.withdraw()
        self.addCleanup(self.app.close)
        self.port = Mock()
        self.port.write.side_effect = len
        self.port.in_waiting = 0
        self.port.read.return_value = b''
        with patch.object(jig.serial, 'Serial', return_value=self.port):
            self.app.toggle()
        self.app.link.ready = 0
        self.app.tick()
        while self.app.link.current:
            key = next(iter(self.app.link.current))
            self.reply({'2': {'mi': 8, 'tr': 60}, 'x': {'vm': 100}, 'sys': {'baud': 5}}.get(
                key, {'v': 1} if key in GROUPS else 1))

    def reply(self, value):
        key = next(iter(self.app.link.current))
        packet = {'r': {key: value}, 'f': [1, 0]}
        self.port.read.return_value = (json.dumps(packet) + '\n').encode()
        self.app.link.poll()

    def test_configuration_transfer(self):
        app = self.app
        with TemporaryDirectory(dir='.') as folder, patch.object(
                jig.messagebox, 'showerror', side_effect=lambda title, error: self.fail(error)):
            for kind, key in [('Axis', 'xvm'), ('Motor', '2mi')]:
                path = str(Path(folder) / (kind + '.json'))
                with patch.object(jig.filedialog, 'asksaveasfilename', return_value=path):
                    app.save_profile(kind)
                settings = json.loads(Path(path).read_text())['settings']
                self.assertIn(key, settings)
                self.assertNotIn('baud', settings)
                self.assertEqual(set(app.tables[kind].get_children()), {key[1:] for key in settings})
                with patch.object(jig.filedialog, 'askopenfilename', return_value=path), patch.object(
                        jig.messagebox, 'askokcancel', return_value=True):
                    app.load_profile(kind)
                for token, number in settings.items():
                    self.assertEqual(app.link.current, {token: number})
                    self.reply(number)
                    self.assertEqual(app.link.current, {token: None})
                    if token == '2mi':
                        self.reply(4)
                        self.assertTrue(app.link.blocked)
                        self.assertFalse(app.link.pending)
                        break
                    self.reply(number)

    def test_motion_buttons(self):
        app = self.app
        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)
        buttons = [w for w in descendants(app) if isinstance(w, jig.ttk.Button)]
        with patch.object(app, 'move') as move:
            zeros = [w for w in buttons if w['text'] == '0']
            self.assertEqual(len(zeros), 3)
            for axis, widget in zip('XYZ', zeros):
                widget.invoke()
                move.assert_called_with(f'G0 {axis}0')
            for mode in ('Relative (G91)', 'Absolute (G90)'):
                next(w for w in buttons if w['text'] == mode).invoke()
                move.assert_called_with(mode[-4:-1])
                for amount in (1, 5, 15, 45, 90, 180, 270, 360):
                    for sign in ('+', '-'):
                        matches = [w for w in buttons if w['text'] == sign + str(amount)]
                        self.assertEqual(len(matches), 3)
                        for axis, widget in zip('XYZ', matches):
                            widget.invoke()
                            self.assertEqual(int(widget.grid_info()['row']), int(sign == '-'))
                            move.assert_called_with(f'G0 {axis}{int(sign + str(amount))}')
            for axes in ('X', 'Y', 'Z', 'XYZ'):
                next(w for w in buttons if w['text'] == ('All XYZ' if axes == 'XYZ' else axes)).invoke()
                move.assert_called_with('G92 ' + ' '.join(a+'0' for a in axes))
            app.quick_move('Z', ' -3.75 ')
            move.assert_called_with('G0 Z-3.75')
            move.reset_mock()
            app.quick_move('X', '1 Y20')
            move.assert_not_called()

    def test_comparison_cell_write(self):
        app = self.app
        app.deiconify()
        app.next_status = float('inf')
        app.update()
        for index, kind, prefix, suffix, column, value in (
                (1, 'Motor', '2', 'mi', 'M2', 16), (1, 'Motor', '2', 'mi', 'M2', 32),
                (2, 'Axis', 'x', 'vm', 'X', 125)):
            app.config_tabs.select(index)
            app.update()
            table = app.tables[kind]
            table.see(suffix)
            app.update_idletasks()
            x, y, width, height = table.bbox(suffix, column)
            table.event_generate('<Button-1>', x=x+width//2, y=y+height//2)
            self.assertEqual(app.key.get(), prefix+suffix)
            self.assertEqual(app.highlights[kind].winfo_manager(), 'place')
            self.assertFalse(table.selection())
            if suffix == 'mi':
                app.value.set(next(c for c in app.value['values'] if c.startswith(str(value)+' ')))
            else:
                app.value.set(str(value))
            app.setting(True)
            self.assertEqual(app.link.current, {prefix+suffix: value})
            self.reply(value)
            self.reply(value)
            self.assertEqual(table.set(suffix, column), str(value))

    def test_console_and_status(self):
        app = self.app
        for command in ('$me', '$md', '$2tr', '?'):
            app.send_command(command)
            self.assertEqual(self.port.write.call_args_list[-2].args, ((command+'\n').encode(),))
            self.port.read.return_value = b'tinyg [mm] ok>\n{r:{dist:1},f:[1,0]}\n'
            app.link.poll()
            self.assertFalse(app.link.current)
            self.assertIn('Relative (G91)', app.position['text'])
        app.link.read_position_field('posx')
        app.send_command('G0 X5')
        self.reply(8.75)
        self.assertIn('X  8.75', app.position['text'])
        self.port.write.assert_called_with(b'G0 X5\n')
        app.send_command('%')
        self.port.write.assert_called_with(b'!%')
        self.assertFalse(app.link.current)
        self.assertFalse(app.link.pending)
        self.assertTrue(app.link.blocked)

    def test_zfr_write_with_separate_exception(self):
        app = self.app
        app.receive('z', {'fr': 800})
        app.key.set('zfr')
        app.value.set('10000')
        app.setting(True)
        self.port.write.assert_called_with(b'{"zfr":10000}\n')
        self.port.read.return_value = (b'{"zfr":10000}\n'
                                      b'{"er":{"fb":440.20,"st":9,"msg":"File not open"}}\n')
        app.link.poll()
        self.assertFalse(app.link.blocked)
        self.assertEqual(app.link.current, {'zfr': 10000})
        self.port.read.return_value = b'{"r":{"zfr":10000},"f":[1,0,14,8377]}\n'
        app.link.poll()
        self.port.write.assert_called_with(b'{"zfr":null}\n')
        self.reply(10000)
        self.assertEqual(app.profile_values['Axis']['zfr'], 10000)
        self.assertIn('Readback confirmed: $zfr = 10000', app.monitor.get('1.0', 'end'))
        self.assertFalse(app.link.blocked)
        self.assertFalse(app.link.busy)

    def test_status_button_while_connected_and_blocked(self):
        app = self.app
        bar = app.monitor.frame.master.winfo_children()[0]
        status = next(w for w in bar.winfo_children() if w.cget('text') == 'Status')
        for blocked in (False, True):
            app.link.blocked = blocked
            status.invoke()
            self.port.write.assert_called_with(b'{"sr":null}\n')
            self.port.read.return_value = b'{r:{sr:{posz:4,dist:1,stat:3}},f:[1,0]}\n'
            app.link.poll()
            self.assertEqual(app.live['posz'], 4)
            self.assertIn('Relative (G91)', app.position['text'])
            self.assertEqual(app.link.blocked, blocked)
            self.assertFalse(app.link.busy)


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

    def test_file_exception_during_motion(self):
        self.port.read.return_value = b'{er:{st:9,msg:"File not open"}}\n'
        self.link.poll()
        self.assertTrue(self.link.blocked)

    def test_relaxed(self):
        self.assertEqual(decode('{msg:"abc,foo:12",2:{tr:60}}')['msg'],'abc,foo:12')
