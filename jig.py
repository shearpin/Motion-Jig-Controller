import json
import math
from itertools import cycle
from pathlib import Path
import re
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from tkinter.scrolledtext import ScrolledText
from time import monotonic
import serial
from serial.tools import list_ports
from controller import AXIS, MOTOR, Link, GROUPS, describe, options, script


PROFILE_GROUPS = {'Motor': '1234', 'Axis': 'xyzabc'}


def row(parent, side='top'):
    frame = ttk.Frame(parent)
    frame.pack(side=side, fill='x', pady=5)
    return frame


def left(widget, expand=False):
    widget.pack(side='left', padx=3, expand=expand, fill='x' if expand else 'none')
    return widget


def button(parent, title, action):
    return left(ttk.Button(parent, text=title, command=action))


def label(parent, title):
    return left(ttk.Label(parent, text=title))


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('Motion Jig Controller')
        self.geometry('980x740')
        self.minsize(830,640)
        self.link = None
        self.snapshot = {}
        self.settings = {}
        self.profile_values = {kind: {} for kind in PROFILE_GROUPS}
        self.backup = ''
        body = ttk.Frame(self, padding=12)
        body.pack(fill='both', expand=True)
        bar = row(body)
        label(bar, 'TinyG    /    115200 baud    ')
        self.port = left(ttk.Combobox(bar, width=22))
        button(bar, 'Refresh', self.scan)
        self.connect = button(bar, 'Connect', self.toggle)
        self.status = label(bar, 'Disconnected')
        self.scan()
        self.info = label(row(body), 'Waiting for TinyG')
        foot = row(body,'bottom')
        bar = row(foot)
        left(tk.Button(bar, text='Feed hold  !', bg='#a33131', fg='white', command=lambda: self.io(lambda: self.link.hold())))
        button(bar, 'Enable motors', lambda: self.send_command('$me'))
        button(bar, 'Disable motors', lambda: self.send_command('$md'))
        button(bar, 'Clear buffer', lambda: self.io(lambda: self.link.flush()))
        button(bar, 'Status', self.request_status)
        self.monitor = ScrolledText(foot, height=5, state='disabled', bg='#162b39', fg='#e4f6fa')
        self.monitor.pack(fill='x')
        self.position = label(row(foot), '')
        self.live = {}
        self.show_position()
        tabs = ttk.Notebook(body)
        tabs.pack(fill='both', expand=True, pady=6)
        config = ttk.Frame(tabs, padding=10)
        motion = ttk.Frame(tabs, padding=10)
        tabs.add(config, text='   Configuration   ')
        tabs.add(motion, text='   Motion & scripts   ')
        bar = row(config)
        button(bar, 'Read all', self.read_all)
        button(bar, 'Save report', self.export)
        label(bar, '   Search')
        self.search = tk.StringVar()
        left(ttk.Entry(bar, textvariable=self.search), True)
        self.search.trace_add('write', self.render)
        edit = row(config,'bottom')
        self.detail = ttk.Label(edit, text='Select a setting or enter a key. Save a report before changing settings.', wraplength=770)
        self.detail.pack(anchor='w')
        bar = row(edit)
        label(bar, 'Key  $')
        self.key = tk.StringVar()
        left(ttk.Entry(bar, width=10, textvariable=self.key))
        self.key.trace_add('write', self.editor)
        button(bar, 'Read', lambda: self.setting(False))
        label(bar, '   New value')
        self.value = left(ttk.Combobox(bar, width=20), True)
        button(bar, 'Write & read back', lambda: self.setting(True))
        style = ttk.Style(self)
        style.element_create('Config.tab', 'from', 'clam', 'Notebook.tab')
        style.layout('Config.TNotebook.Tab', [('Config.tab', {'sticky': 'nswe', 'children':
            [('Notebook.padding', {'sticky': 'nswe', 'children': [('Notebook.label', {'sticky': ''})]})]})])
        style.configure('Config.TNotebook.Tab', padding=(14, 6), font='TkHeadingFont',
                        background='#d7e2eb', foreground='#18364b', bordercolor='#708797')
        style.map('Config.TNotebook.Tab', background=[('selected', '#225875'), ('active', '#c2d8e7')],
                  foreground=[('selected', 'white')])
        self.config_tabs = ttk.Notebook(config, style='Config.TNotebook')
        self.config_tabs.pack(fill='both', expand=True)
        self.tables = {}
        self.highlights = {}
        for kind in ('All', *PROFILE_GROUPS):
            panel = ttk.Frame(self.config_tabs)
            self.config_tabs.add(panel, text='All settings' if kind == 'All' else kind + ' configuration')
            if kind in PROFILE_GROUPS:
                bar = row(panel)
                button(bar, 'Save configuration', lambda k=kind: self.save_profile(k))
                button(bar, 'Load configuration', lambda k=kind: self.load_profile(k))
            if kind == 'All':
                columns = ('Key','Setting','Current','Units / options')
                widths = (80,260,125,300)
            else:
                groups = PROFILE_GROUPS[kind]
                columns = ('Key', 'Setting', *(f'M{g}' if kind == 'Motor' else g.upper() for g in groups))
                widths = (50, 175, *(90 for g in groups))
            table = ttk.Treeview(panel, columns=columns, show='headings', selectmode='browse' if kind == 'All' else 'none')
            for col, width in zip(columns, widths):
                table.heading(col, text=col)
                table.column(col, width=width)
            scroll = ttk.Scrollbar(panel, command=table.yview)
            scroll.pack(side='right', fill='y')
            table.pack(fill='both', expand=True)
            self.tables[kind] = table
            if kind == 'All':
                table.configure(yscrollcommand=scroll.set)
                table.bind('<<TreeviewSelect>>', self.select)
            else:
                self.highlights[kind] = tk.Label(table, bg='#225875', fg='white', anchor='w', padx=3)
                def scrolled(first, last, k=kind, s=scroll):
                    s.set(first, last)
                    self.highlight(k)
                table.configure(yscrollcommand=scrolled)
                table.bind('<Button-1>', lambda e, k=kind: self.select_cell(e, k))
                table.bind('<Configure>', lambda e, k=kind: self.after_idle(self.highlight, k))
                table.bind('<B1-Motion>', lambda e, k=kind: self.after_idle(self.highlight, k), add='+')
        self.table = self.tables['All']
        self.config_tabs.bind('<<NotebookTabChanged>>', self.change_config_tab)
        bar = row(motion)
        label(bar, 'Distance mode')
        for title, code in [('Relative (G91)', 'G91'), ('Absolute (G90)', 'G90')]:
            button(bar, title, lambda c=code: self.move(c))
        label(bar, 'Rapid moves (G0) use the active mode.')
        for axis in 'XYZ':
            bar = row(motion)
            ttk.Label(bar, text=axis, width=3).grid(row=0, column=0, rowspan=2)
            for r, sign in enumerate(('+', '-')):
                for col, amount in enumerate((1, 5, 15, 45, 90, 180, 270, 360), 1):
                    value = sign + str(amount)
                    ttk.Button(bar, text=value, width=5, command=lambda a=axis, v=value: self.quick_move(a, v)).grid(row=r, column=col, sticky='ew')
                    bar.columnconfigure(col, weight=1)
            ttk.Button(bar, text='0', width=5, command=lambda a=axis: self.quick_move(a, '0')).grid(row=0, column=9, rowspan=2, sticky='ns')
            entry = ttk.Entry(bar, width=9)
            entry.grid(row=0, column=10, rowspan=2, padx=5)
            ttk.Button(bar, text='Send', command=lambda a=axis, e=entry: self.quick_move(a, e.get())).grid(row=0, column=11, rowspan=2)
        bar = row(motion)
        label(bar, 'Set current position to zero (G92)')
        for axes in ('X', 'Y', 'Z', 'XYZ'):
            button(bar, 'All XYZ' if axes == 'XYZ' else axes,
                   lambda a=axes: self.move('G92 ' + ' '.join(axis+'0' for axis in a)))
        bar = row(motion)
        label(bar, 'TinyG command')
        self.command = left(ttk.Entry(bar), True)
        button(bar, 'Send', lambda: self.send_command(self.command.get()))
        self.command.bind('<Return>', lambda _: self.send_command(self.command.get()))
        bar = row(motion)
        button(bar, 'Open script', self.load)
        button(bar, 'Save script', lambda: self.save(self.text.get('1.0','end-1c'), '.nc'))
        button(bar, 'Run script', lambda: self.move(self.text.get('1.0','end')))
        label(bar, '   One command per line')
        self.text = ScrolledText(motion)
        self.text.pack(fill='both', expand=True)
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.after(25, self.tick)

    def scan(self):
        ports = [p.device for p in list_ports.comports()]
        self.port['values'] = ports
        if ports and not self.port.get():
            self.port.set(ports[0])

    def log(self, line):
        self.monitor.configure(state='normal')
        self.monitor.insert('end', line + '\n')
        if int(self.monitor.index('end').split('.')[0]) > 1500:
            self.monitor.delete('1.0','101.0')
        self.monitor.configure(state='disabled')
        self.monitor.see('end')

    def toggle(self):
        if self.link:
            return self.disconnect()
        try:
            port = serial.Serial(self.port.get().strip(), 115200, timeout=0, write_timeout=0.25)
        except (OSError, ValueError) as exc:
            return messagebox.showerror('Connection failed', str(exc))
        self.link = Link(port, self.log, self.receive, self.done)
        self.settings.clear()
        for values in self.profile_values.values():
            values.clear()
        self.backup = ''
        self.key.set('')
        self.render()
        self.port.configure(state='disabled')
        self.connect.configure(text='Disconnect')
        self.snapshot = {}
        self.live = {}
        self.show_position()
        self.status_fields = cycle(('dist', 'posx', 'posy', 'posz', 'unit'))
        self.next_status = 0
        self.info.configure(text='Waiting for TinyG')
        self.initializing = True
        self.log('Connected. Waiting for startup before JSON queries.')

    def disconnect(self):
        link, self.link = self.link, None
        link.port.close()
        self.port.configure(state='normal')
        self.connect.configure(text='Connect')
        self.status.configure(text='Disconnected')
        self.live.clear()
        self.show_position()
        self.log('Disconnected. Displayed values are cached.')

    def close(self):
        if self.link:
            self.disconnect()
        self.destroy()

    def io(self, action):
        if not self.link:
            return self.log('Connect a serial port first.')
        try:
            action()
        except OSError as exc:
            self.log(str(exc))
            self.disconnect()
        except ValueError as exc:
            self.log(str(exc))

    def tick(self):
        if self.link:
            self.io(self.link.poll)
        link = self.link
        if link:
            if self.initializing and not link.blocked and monotonic() >= link.ready:
                self.initializing = False
                self.read_all()
            elif not link.blocked and not link.current and not self.initializing and monotonic() >= self.next_status:
                self.next_status = monotonic() + 0.3
                self.io(lambda: link.read_position_field(next(self.status_fields)))
            self.status.configure(text='Blocked' if link.blocked else
                                  f'Awaiting reply • {len(link.pending)} left' if link.busy else
                                  'Starting' if monotonic() < link.ready else 'Connected')
        self.after(25, self.tick)

    def read_all(self):
        self.run([{k: None} for k in ['fb','fv','hv', *GROUPS]], full=True)

    def request_status(self):
        if self.link and self.link.blocked:
            self.io(lambda: self.link.send(b'{"sr":null}\n'))
        else:
            self.run([{'sr': None}])

    def run(self, requests, full=False, verify=None):
        def start():
            self.link.start(requests)
            self.full = full
            self.verify = verify or {}
            self.expected = requests[0] if len(requests) == 2 and 'gc' not in requests[0] else {}
            if full:
                self.snapshot = {}
                self.settings.clear()
                for values in self.profile_values.values():
                    values.clear()
                self.backup = ''
                self.render()
        self.io(start)

    def receive(self, key, value):
        if key == 'sr':
            self.live.update(value)
        else:
            if key in GROUPS and (not isinstance(value, dict) or not value):
                raise ValueError('Invalid configuration group ' + key)
            if isinstance(value, dict):
                fields = {(k if key == 'sys' else key+k): v for k,v in value.items()}
            else:
                fields = {key: value}
            if self.full:
                self.snapshot.update(fields)
            for token, val in fields.items():
                if not token:
                    continue
                choices = options(token)
                self.settings[token] = (describe(token), str(val), ' / '.join(choices))
                for kind, groups in PROFILE_GROUPS.items():
                    values = self.profile_values[kind]
                    if (len(key) == 1 and key in groups) or token in values:
                        values[token] = val
                if token in self.verify and self.verify[token] != val:
                    self.render()
                    raise ValueError(f'Readback differs for {token}: expected {self.verify[token]}, received {val}')
                if token in ('fb','fv','hv'):
                    self.live[token] = val
                if token == 'fb' and val != 440.21:
                    self.log('Firmware differs from target build 440.21')
                if token in self.expected:
                    if self.expected[token] != val:
                        self.log(f'Readback differs for {token}. Requested {self.expected[token]}, received {val}')
                    else:
                        self.log(f'Readback confirmed: ${token} = {val}')
            self.render()
        v = self.live
        self.info.configure(text=f"Firmware {v.get('fv','—')}   Build {v.get('fb','—')}   Hardware {v.get('hv','—')}    State {v.get('stat','—')}")
        self.show_position()

    def show_position(self):
        v = self.live
        coords = '     '.join(f"{axis.upper()}  {v.get('pos'+axis, '—')}" for axis in 'xyz')
        mode = {0: 'Absolute (G90)', 1: 'Relative (G91)'}.get(v.get('dist'), '—')
        unit = {0: 'in', 1: 'mm'}.get(v.get('unit'), '')
        self.position.configure(text=f'Reported position   {coords}   {unit}        Distance mode   {mode}')

    def done(self):
        if self.full:
            self.backup = json.dumps(self.snapshot, indent=2)
        if self.key.get():
            self.editor()
        self.log('Acknowledged. Check readback or wait for physical motion to finish.')

    def render(self, *_):
        for table in self.tables.values():
            table.delete(*table.get_children())
        search = self.search.get().lower()
        matches = set()
        for key, fields in self.settings.items():
            if search in ' '.join((key,*fields)).lower():
                matches.add(key)
                name, value, units = fields
                choices = options(key, units)
                current = next((c for c in choices if c.split()[0] == value), value)
                self.table.insert('', 'end', iid=key, values=('$'+key,name,current,units))
        for kind, groups in PROFILE_GROUPS.items():
            values = self.profile_values[kind]
            names = MOTOR if kind == 'Motor' else AXIS
            for suffix in dict.fromkeys(key[1:] for key in values if key in matches):
                cells = [values.get(g+suffix, '—') for g in groups]
                self.tables[kind].insert('', 'end', iid=suffix, values=(suffix, names.get(suffix, suffix), *cells))
            self.highlight(kind)

    def select_cell(self, event, kind):
        table = event.widget
        if table.identify_region(event.x, event.y) != 'cell':
            return
        column = int(table.identify_column(event.x)[1:]) - 3
        suffix = table.identify_row(event.y)
        groups = PROFILE_GROUPS[kind]
        key = groups[column] + suffix if 0 <= column < len(groups) else ''
        self.key.set(key if key in self.profile_values[kind] else '')
        return 'break'

    def highlight(self, kind):
        key = self.token()
        table = self.tables[kind]
        badge = self.highlights[kind]
        badge.place_forget()
        if key in self.profile_values[kind] and table.exists(key[1:]):
            col = PROFILE_GROUPS[kind].index(key[0]) + 2
            bounds = table.bbox(key[1:], table['columns'][col])
            if bounds:
                x, y, width, height = bounds
                badge.configure(text=str(self.profile_values[kind][key]))
                badge.place(x=x, y=y, width=width, height=height)

    def change_config_tab(self, _):
        self.key.set('')
        kind = self.config_tabs.tab(self.config_tabs.select(), 'text').split()[0]
        for key in self.tables[kind].selection():
            self.key.set(key)

    def select(self, event):
        for key in event.widget.selection():
            self.key.set(key)

    def token(self):
        return self.key.get().strip().lstrip('$').lower()

    def editor(self, *_):
        key = self.token()
        for kind in self.highlights:
            self.highlight(kind)
        name, value, units = self.settings.get(key, ('Unknown setting', '', ''))
        choices = options(key, units)
        self.detail.configure(text=f'{name}    •    Current  {value or "unknown"}    {units}')
        self.value.configure(values=choices)
        self.value.set(next((c for c in choices if c.split()[0] == value), value))

    def setting(self, write):
        key = self.token()
        if not re.fullmatch('[a-z0-9_]+', key):
            return self.log('Enter a setting key.')
        if key not in self.snapshot and key not in GROUPS:
            return self.log('Use a configuration key.')
        query = {key: None}
        if not write:
            return self.run([query])
        if key in GROUPS or key in ('fb','fv','hv','hp','id') or key.startswith(('g92','g28','g30')):
            return self.log('Select an editable configuration value.')
        value = self.value.get().strip()
        if value and value in self.value['values']:
            value = value.split()[0]
        try:
            number = float(value)
            if not math.isfinite(number):
                raise ValueError
        except ValueError:
            return self.log('Enter a finite numeric value.')
        change = {key: int(number) if number.is_integer() else number}
        self.run([change, query])

    def quick_move(self, axis, value):
        value = value.strip()
        if not re.fullmatch(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)', value) or not math.isfinite(float(value)):
            return self.log('Enter a finite decimal distance or position.')
        self.move(f'G0 {axis}{value.lstrip("+")}')

    def send_command(self, source):
        line = source.strip()
        if not line or not line.isascii() or not line.isprintable() or len(line) > 240:
            return self.log('Enter one ASCII command, up to 240 characters.')
        if line == '!':
            self.io(lambda: self.link.hold())
        elif line == '%':
            self.io(lambda: self.link.flush())
        elif line == '~':
            self.io(lambda: self.link.send(b'~'))
        else:
            self.run([line])

    def move(self, source):
        try:
            lines = script(source)
        except ValueError as exc:
            return self.log(str(exc))
        self.run([{"gc": line} for line in lines])

    def export(self):
        if self.backup:
            self.save(self.backup, '.json')
        else:
            self.log('Complete Read all before saving a report.')

    def save_profile(self, kind):
        if not self.backup or (self.link and (self.link.busy or self.link.blocked)):
            return self.log('Complete Read all before saving a configuration.')
        self.save(json.dumps({'kind': kind, 'settings': self.profile_values[kind]}, indent=2), '.json')

    def load_profile(self, kind):
        if not self.link or not self.backup or self.link.busy or self.link.blocked:
            return self.log('Connect and complete Read all before loading a configuration.')
        name = filedialog.askopenfilename(filetypes=[('Configuration JSON', '*.json'), ('All files', '*')])
        if not name:
            return
        try:
            profile = json.loads(Path(name).read_text(encoding='utf-8-sig'))
            if not isinstance(profile, dict) or profile.get('kind') != kind:
                raise ValueError(f'Select a {kind.lower()} configuration file.')
            values = profile.get('settings')
            if not isinstance(values, dict) or not values:
                raise ValueError('No configuration settings found.')
            for key, number in values.items():
                if key not in self.profile_values[kind] or type(number) not in (int, float) or not math.isfinite(number):
                    raise ValueError(f'Unsupported setting or value for {key}.')
        except (OSError, ValueError, OverflowError) as exc:
            return messagebox.showerror('Load failed', str(exc))
        requests = []
        for key, number in values.items():
            requests.extend([{key: number}, {key: None}])
        self.run(requests, verify=values)

    def save(self, data, ext):
        name = filedialog.asksaveasfilename(defaultextension=ext)
        if name:
            try:
                Path(name).write_text(data, encoding='utf-8')
            except OSError as exc:
                messagebox.showerror('Save failed', str(exc))

    def load(self):
        name = filedialog.askopenfilename()
        if name:
            try:
                data = Path(name).read_text(encoding='utf-8-sig')
            except (OSError, UnicodeError) as exc:
                return messagebox.showerror('Open failed', str(exc))
            self.text.delete('1.0','end')
            self.text.insert('1.0',data)


if __name__ == '__main__':
    App().mainloop()
