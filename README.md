# Motion Jig Controller

Motion Control Fixture • Synthetos TinyG

TinyG treats X, Y, and Z as linear axes. In metric mode the intended scale is one controller unit (displayed as mm) per degree of geared output.
TinyG accepts G-code commands
Common commands:
G90 - absolute movement mode
G91 - relative movement mode
G92 - zero axes
G0 - jog/fast move

## Hardware

- X uses M3, NEMA 17 with 1.8° steps and 200 steps/rev. 15 tooth drive pulley and 60 tooth driven pulley.
- Y uses M2, a JUGETEK 42JT47-1684A NEMA 17 with a 0.9° step, 400 steps/rev, 1.68 A rated phase current, 1.65 Ω phase resistance, 2.8 mH phase inductance and 0.431 N·m (61.1 oz·in) holding torque. Body length is about 47 mm. The 5 mm shaft has one flat. 10 tooth drive pulley and 60 tooth driven pulley.
- Z uses M1, NEMA 17 with 1.8° steps and 200 steps/rev. 10 tooth drive pulley and 60 tooth driven pulley.
- M4 is reported disabled.

## Calibration

For drive teeth D, driven teeth G, native step angle θ in degrees and microstep factor M, use these magnitudes.

- Travel per motor revolution TR = 360 × D / G
- Microsteps per output revolution = (360 / θ) × M × G / D
- Shaft revolutions = commanded displacement / configured TR
- Ideal output degrees = shaft revolutions × physical travel per motor revolution

For current hardware:
 - M3 $tr=90 (360 * 60 tooth / 15 tooth)
 - M2 $tr=60 (360 * 60 tooth / 10 tooth)
 - M1 $tr=60 (360 * 60 tooth / 10 tooth)

At 6:1 the old Y setting `$2tr=90` predicts one shaft turn and 60° output for a 90° command, matching the reported observation. With TR 60 the same command requests 1.5 shaft turns. This assumes the configured motor step angle and microstepping match the hardware.

| Axis | Microsteps/full step | Microsteps/shaft rev | Output °/full step |
|---|---:|---:|---:|
| Y | 4 | 1600 | 0.15 |
| Z per motor | 8 | 1600 | 0.30 |

Each motor gives 9600 nominal microsteps/output rev, 26.6667 per output degree or 0.0375° per microstep. Backlash, load and microstep nonlinearity affect accuracy. Run `python3 check.py` offline to check the proposal and print expected motion.

## Desktop interface

Use Python 3.10 or newer with Tk installed. A currently supported Python release such as 3.12 is recommended. Python.org Windows and macOS installers generally include Tk. On Debian or Ubuntu install python3-tk if needed. Check with  `python -m tkinter`. Use `python3` in place of `python` where needed.

From the extracted project directory run

```sh
python -m pip install -r requirements.txt
python jig.py
```

The fixture runs TinyG 0.97 build 440.21. The app targets that build at 115200 baud, 8N1. Close other serial clients before connecting. Opening a port may reset some boards.

- **Connect** waits two seconds, sends `{"fb":null}` to select JSON and reads firmware, hardware, system, motor, axis, PWM and coordinate groups. No configuration writes occur on connection. Use **Read all** to refresh. Build differences appear in the monitor.
- **Save report** exports the last completed group scan as a flat JSON snapshot. Refresh after edits. This is a reference file without automatic restore. Keep the original separately.
- To transfer settings, open **Motor configuration** or **Axis configuration** after a complete read and choose **Save configuration**. Connect the destination TinyG, let its initial read finish, and choose **Load configuration** on the matching tab. The app checks that the destination reported each key, then writes and reads back each value before continuing. If the transfer stops, completed writes remain on the controller.
- Search by description or key, select a row and choose a dropdown option or enter a number. **Write & read back** sends a change immediately and queries the controller again. The editor accepts keys from the group scan. Verify dropdown labels on your hardware. The controller enforces ranges. Changing baud, JSON mode or verbosity can interrupt communication.
- The bottom row shows reported X, Y, Z, controller units and the active distance mode. It updates from TinyG status reports and read-only queries while the link is idle. With verified gearing in G21, each reported Y/Z unit represents one output degree.
- The app accepts strict and relaxed TinyG JSON. It uses the footer status code for acknowledgements. If silent, disconnect and query `$jv` in a terminal. Use `$jv=3` for configuration responses if needed. Sending `?` or `$fb` in a terminal selects text mode again.
- **Motion & scripts** wraps plain ASCII G-code in JSON and sends it, one line per acknowledgement. Semicolons start comments. Scripts inherit controller state. Check the entire file, units, distance mode, offsets, feed and clearances before running. Acknowledgement means acceptance. Wait for movement to finish before further operations.
- X, Y and Z presets and custom values send a rapid move (G0) in the current distance mode. **Relative (G91)** and **Absolute (G90)** change that mode immediately. The **G92** buttons assign zero to the current position of one axis or all three together.
- **TinyG command** accepts a single text command, G-code line or TinyG JSON object. Press Enter or **Send** to transmit it. The monitor shows replies. **Enable motors** and **Disable motors** send `$me` and `$md`.
- **Feed hold** sends `!` and drops unsent lines. **Clear buffer** drops unsent lines and sends hold and queue flush (`!%`). Both leave the app's command queue blocked. Verify the machine state before reconnecting. Errors and timeouts also block queued commands.

Run `python -m unittest -v` for parser tests and, on Linux with a display, the virtual serial GUI test. Hardware commissioning remains pending.
