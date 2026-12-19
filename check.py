"""Offline check of the handoff's proposed TinyG motor settings."""
from fractions import Fraction
from pathlib import Path

drive, driven = 10, 60
travel = Fraction(360 * drive, driven)
proposal = Path(__file__).with_name("README.md").read_text().split("```text")[1].split("```")[0]
settings = dict(line.split("=") for line in proposal.strip().splitlines())

for motor, axis, angle, factor in [(1, 2, "1.8", 8), (2, 1, "0.9", 4), (3, 2, "1.8", 8)]:
    expected = dict(ma=axis, sa=angle, mi=factor, tr=travel, po=0, pm=2)
    for key, value in expected.items():
        name = f"${motor}{key}"
        if Fraction(settings[name]) != Fraction(value):
            raise ValueError(f"{name} expected {value}")
    pulses = 360 / Fraction(angle) * factor
    if pulses * driven / drive != 9600:
        raise ValueError(f"M{motor} resolution mismatch")

if settings["$4pm"] != "0":
    raise ValueError("Check M4 power mode")

print("Command (deg) | Shaft turns | Microsteps per motor | Ideal output (deg)")
for command in (45, 90, 180, 360):
    turns = command / travel
    print(f"{command:13} | {float(turns):11g} | {str(turns * pulses):>20} | {turns * travel}")
