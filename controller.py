"""TinyG JSON protocol, polled from Tk's event loop."""
import json
import re
from collections import deque
from time import monotonic

OPTIONS = {
    'ma': ['0 X','1 Y','2 Z','3 A','4 B','5 C'],
    'mi': ['1 Full','2 Half','4 Quarter','8 Eighth','16 Sixteenth (external)','32 Thirty-second (external)'],
    'po': ['0 Normal','1 Reversed'],
    'pm': ['0 Disabled','1 Always on','2 In cycle','3 When moving'],
    'am': ['0 Disabled','1 Standard','2 Inhibited'],
    'sn': ['0 Disabled','1 Homing','2 Limit','3 Homing and limit'],
}


def options(key, details=''):
    # Prefer the choices advertised by this firmware.
    pairs = re.findall(r'(\d+)\s*[:=]\s*([^,;\]|\d]+)', details)
    if len(pairs) >= 2:
        return [f'{n} {label.strip()}' for n, label in pairs]
    if re.fullmatch('[1-4](ma|mi|po|pm)', key):
        return OPTIONS[key[1:]]
    if re.fullmatch('[xyzabc](sn|sx)', key):
        return OPTIONS['sn']
    if re.fullmatch('[xyzabc]am', key):
        return OPTIONS['am'] + (['3 Radius'] if key[0] in 'abc' else [])
    if key in ("ee","ec","ej","sl"): return ["0 Off","1 On"]
    if key == "js": return ["0 Relaxed","1 Strict"]
    if key == "jv": return ["0 Silent","1 Footer","2 Messages","3 Configs","4 Line numbers","5 Verbose"]
    if key == "sv": return ["0 Off","1 Filtered","2 Verbose"]
    return []


def script(text):
    lines = []
    for i, raw in enumerate(text.split('\n'), 1):
        line = raw.partition(';')[0].strip()
        if not line or re.fullmatch(r'(\([^()]*\)\s*)+', line):
            continue
        if (not line.isascii() or not line.isprintable() or len(line) > 240
                or any(c in line for c in '!~%{}$')):
            raise ValueError(f'Check line {i}. Use plain ASCII G-code only.')
        lines.append(line)
    if not lines:
        raise ValueError('Enter a command first.')
    return lines


class Link:
    def __init__(self, port, log, receive, done):
        self.port, self.log, self.receive, self.done = port, log, receive, done
        self.buffer = b''
        self.pending = deque()
        self.current = None
        self.blocked = False
        self.telemetry = False
        self.ready = monotonic() + 2

    def send(self, data, quiet=False):
        if self.port.write(data) != len(data):
            raise OSError('Incomplete serial write')
        if not quiet:
            self.log('> ' + data.decode().strip())

    @property
    def busy(self):
        return bool(self.pending or (self.current and not self.telemetry))

    def start(self, requests):
        if self.blocked or self.busy or monotonic() < self.ready:
            raise ValueError('Starting, busy or blocked. Check the monitor.')
        self.pending.extend(requests)
        if not self.current:
            self.advance()

    def read_position_field(self, key):
        self.telemetry = True
        self.start([{key: None}])

    def advance(self):
        self.current = self.pending.popleft()
        if isinstance(self.current, str):
            self.send((self.current + '\n').encode('ascii'))
            if self.current[0].upper() in '$?H':
                # Text commands switch the board to text mode. A distinct query
                # restores JSON and delimits even silent or multiline replies.
                self.send(b'{"dist":null}\n')
        else:
            self.send((json.dumps(self.current, separators=(',', ':'), allow_nan=False) + '\n').encode(), quiet=self.telemetry)
        self.deadline = monotonic() + 10

    def stop(self, reason):
        self.pending.clear()
        self.current = None
        self.telemetry = False
        self.blocked = True
        self.log(reason + ' • Sending stopped. Check controller before reconnecting.')

    def hold(self):
        self.stop('Hold requested')
        self.send(b'!')

    def flush(self):
        self.stop('Buffer clear requested')
        self.send(b'!%')

    def message(self, packet):
        if not isinstance(packet, dict):
            raise ValueError('Expected a JSON object')
        error = packet.get('er')
        if (set(packet) == {'er'} and isinstance(error, dict)
                and error.get('st') == 9 and error.get('msg') == 'File not open'
                and isinstance(self.current, dict) and self.pending):
            key = next(iter(self.current))
            if self.current[key] is not None and self.pending[0] == {key: None}:
                self.log(f'TinyG reported File not open for {key}. Waiting for acknowledgement and readback. Persistence is unconfirmed.')
                return False
        if 'er' in packet or 'err' in packet:
            raise ValueError('Controller exception')
        status = packet.get('sr')
        if isinstance(status, dict):
            self.receive('sr', status)
            if status.get('stat') in (2, 11, 12, 13):
                raise ValueError('Controller alarm or shutdown')
        if 'r' not in packet:
            return False
        body = packet['r']
        if not isinstance(body, dict):
            raise ValueError('Invalid response')
        footer = packet.get('f', body.get('f'))
        if not isinstance(footer, list) or len(footer) < 2 or type(footer[1]) is not int:
            raise ValueError('Invalid response footer')
        if footer[1] or 'err' in body or 'er' in body:
            raise ValueError(f'TinyG status {footer[1]}')
        if not self.current:
            return False
        if isinstance(self.current, str):
            if self.current[0].upper() in '$?H':
                if 'dist' not in body:
                    return False
                self.receive('sr', {'dist': body['dist']})
            return True
        key = next(iter(self.current))
        if key == 'sr':
            status = body.get('sr')
            if not isinstance(status, dict):
                raise ValueError('Missing status report')
            self.receive('sr', status)
            if status.get('stat') in (2, 11, 12, 13):
                raise ValueError('Controller alarm or shutdown')
        elif key == 'gc':
            if any(k not in ('gc','n','msg','f','line') for k in body):
                raise ValueError('Unexpected motion response')
        elif key not in body or body[key] is None:
            raise ValueError(f'Missing {key} response. Check JSON verbosity ($jv=3 or higher)')
        elif self.current[key] is None:
            if self.telemetry:
                self.receive('sr', {key: body[key]})
            else:
                self.receive(key, body[key])
        return True

    def poll(self):
        self.buffer += self.port.read(min(self.port.in_waiting, 16384))
        if len(self.buffer) > 65536:
            raise OSError('Oversized serial message')
        ack = False
        while b'\n' in self.buffer:
            raw, _, self.buffer = self.buffer.partition(b'\n')
            line = raw.decode('ascii','replace').strip()
            if not line:
                continue
            if not self.telemetry:
                self.log('< ' + line)
            if not line.startswith('{') and (not self.current or isinstance(self.current, str)):
                continue
            try:
                if self.blocked:
                    packet = decode(line) if line.startswith('{') else None
                    status = packet.get('sr') if isinstance(packet, dict) else None
                    if isinstance(packet, dict) and isinstance(packet.get('r'), dict):
                        body = packet['r']
                        footer = packet.get('f', body.get('f'))
                        if isinstance(footer, list) and len(footer) >= 2 and footer[1] == 0:
                            status = body.get('sr', status)
                    if isinstance(status, dict):
                        self.receive('sr', status)
                    continue
                if self.message(decode(line)):
                    if ack:
                        raise ValueError('Unexpected extra acknowledgement')
                    ack = True
            except ValueError as error:
                self.stop(str(error))
        if self.current and ack:
            telemetry = self.telemetry
            self.telemetry = False
            if self.pending:
                self.advance()
            else:
                self.current = None
                if not telemetry:
                    self.done()
        elif self.current and monotonic() > self.deadline:
            self.stop('No JSON acknowledgement. Check serial settings and $jv')


def decode(line):
    try:
        return json.loads(line)
    except json.JSONDecodeError:
        # TinyG js=0 omits key quotes. Leave string contents intact.
        pattern = r'"(?:\\.|[^"\\])*"|([,{]\s*)(\w+)(?=\s*:)'
        return json.loads(re.sub(pattern, lambda m: m[1] + '"' + m[2] + '"' if m[1] else m[0], line))


GROUPS = ['sys', *'1234xyzabc', 'p1', 'g54','g55','g56','g57','g58','g59','g92','g28','g30']
NAMES = dict(fb='Firmware build', fv='Firmware version', hv='Hardware version',
             hp='Hardware platform', id='Device ID', ja='Junction acceleration',
             ct='Chordal tolerance', sl='Soft limits', st='Switch type', mt='Motor idle timeout',
             ej='JSON mode', jv='JSON verbosity', js='JSON style', tv='Text verbosity',
             qv='Queue reports', sv='Status reports', si='Report interval (ms)',
             ee='Echo', ec='CR expansion', ex='Flow control', baud='Baud rate', net='Network',
             gpl='Default plane', gun='Default units', gco='Default coordinate system',
             gpa='Default path control', gdi='Default distance mode')
MOTOR = dict(ma='Axis mapping', sa='Step angle (°)', tr='Travel per revolution',
             mi='Microsteps', po='Polarity', pm='Power mode', pl='Power level')
AXIS = dict(am='Axis mode', vm='Maximum velocity', fr='Maximum feed', tn='Minimum travel',
            tm='Maximum travel', jm='Maximum jerk', jh='Homing jerk', jd='Junction deviation',
            sn='Minimum switch', sx='Maximum switch', sv='Search velocity', lv='Latch velocity',
            lb='Latch backoff', zb='Zero backoff', ra='Radius')


def describe(key):
    if key in NAMES:
        return NAMES[key]
    if key[0] in '1234':
        return f'Motor {key[0]} · {MOTOR.get(key[1:], key)}'
    if key[0] in 'xyzabc':
        return f'{key[0].upper()} · {AXIS.get(key[1:], key)}'
    if key.startswith('p1'):
        return 'PWM 1 · ' + key[2:]
    return key.upper()
