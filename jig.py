import json
import math
from pathlib import Path
import re
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from tkinter.scrolledtext import ScrolledText
from time import monotonic
import serial
from serial.tools import list_ports
from controller import Link, GROUPS, describe, options, script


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
        self.info = label(row(body), 'Firmware and reported positions will appear here')
        foot = row(body,'bottom')
        bar = row(foot)
        left(tk.Button(bar, text='Feed hold  !', bg='#a33131', fg='white', command=lambda: self.io(lambda: self.link.hold())))
        label(bar, 'Hold cancels unsent lines. Buffered moves may remain. Disconnecting does not stop motion.')
        self.monitor = ScrolledText(foot, height=7, state='disabled', bg='#162b39', fg='#e4f6fa')
        self.monitor.pack(fill='x')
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
        self.table = ttk.Treeview(config, columns=('Key','Setting','Current','Units / options'), show='headings', selectmode='browse')
        for col, width in zip(self.table['columns'], (80,260,125,300)):
            self.table.heading(col, text=col)
            self.table.column(col, width=width)
        scroll = ttk.Scrollbar(config, command=self.table.yview)
        scroll.pack(side='right', fill='y')
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(fill='both', expand=True)
        self.table.bind('<<TreeviewSelect>>', self.select)
        label(row(motion), 'Check G21 and G90/G91. With verified gearing, Y/Z use degrees and G94 feed uses °/min.')
        bar = row(motion)
        label(bar, 'G-code')
        self.command = left(ttk.Entry(bar), True)
        button(bar, 'Send', lambda: self.move(self.command.get()))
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
        self.backup = ''
        self.key.set('')
        self.render()
        self.port.configure(state='disabled')
        self.connect.configure(text='Disconnect')
        self.snapshot = {}
        self.live = {}
        self.info.configure(text='Waiting for TinyG')
        self.initializing = True
        self.log('Connected. Waiting for startup before JSON queries.')

    def disconnect(self):
        link, self.link = self.link, None
        link.port.close()
        self.port.configure(state='normal')
        self.connect.configure(text='Connect')
        self.status.configure(text='Disconnected')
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
            self.status.configure(text='Blocked' if link.blocked else
                                  f'Awaiting reply • {len(link.pending)} left' if link.current else
                                  'Starting' if monotonic() < link.ready else 'Connected')
        self.after(25, self.tick)

    def read_all(self):
        self.run([{k: None} for k in ['fb','fv','hv', *GROUPS]], full=True)

    def run(self, requests, full=False):
        def start():
            self.link.start(requests)
            self.full = full
            self.expected = requests[0] if len(requests) == 2 and 'gc' not in requests[0] else {}
            if full:
                self.snapshot = {}
                self.settings.clear()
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
                if token in ('fb','fv','hv'):
                    self.live[token] = val
                if token == 'fb' and val != 440.21:
                    self.log('Firmware differs from target build 440.21')
                if token in self.expected and self.expected[token] != val:
                    self.log(f'Readback differs for {token}. Requested {self.expected[token]}, received {val}')
            self.render()
        v = self.live
        unit = {0:'in', 1:'° calibrated'}.get(v.get('unit'), 'controller units')
        self.info.configure(text=f"Firmware {v.get('fv','—')}   Build {v.get('fb','—')}   Hardware {v.get('hv','—')}     |     Reported Y {v.get('posy','—')}   Z {v.get('posz','—')}   {unit}    State {v.get('stat','—')}")

    def done(self):
        if self.full:
            self.backup = json.dumps(self.snapshot, indent=2)
        if self.key.get():
            self.editor()
        self.log('Acknowledged. Check readback or wait for physical motion to finish.')

    def render(self, *_):
        self.table.delete(*self.table.get_children())
        for key, fields in self.settings.items():
            if self.search.get().lower() in ' '.join((key,*fields)).lower():
                name, value, units = fields
                choices = options(key, units)
                current = next((c for c in choices if c.split()[0] == value), value)
                self.table.insert('', 'end', iid=key, values=('$'+key,name,current,units))

    def select(self, _):
        for key in self.table.selection():
            self.key.set(key)

    def token(self):
        return self.key.get().strip().lstrip('$').lower()

    def editor(self, *_):
        key = self.token()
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
        if messagebox.askokcancel('Write configuration', f'Send {change} to {self.port.get()}?\nChanges may persist or interrupt communication.'):
            self.run([change, query])

    def move(self, source):
        try:
            lines = script(source)
        except ValueError as exc:
            return self.log(str(exc))
        if messagebox.askokcancel('Confirm motion', f'Send {len(lines)} line(s) to {self.port.get()}?\nFirst line: {lines[0]}\nVerify clearance, units, feed and positioning mode.'):
            self.run([{"gc": line} for line in lines])

    def export(self):
        if self.backup:
            self.save(self.backup, '.json')
        else:
            self.log('Complete Read all before saving a report.')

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
