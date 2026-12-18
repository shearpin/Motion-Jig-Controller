# Motion Jig Controller

Local project for the TinyG-controlled Y/Z rotary motion jig. This initial repository records the controller handoff; it does not yet contain controller software or an executable machine profile.

## Proposed motor scaling (not yet verified on the jig)

| TinyG motor | Axis | Step angle | Microsteps per full step | Proposed travel per motor revolution |
| --- | --- | --- | --- | --- |
| M1 | Z | 1.8 degrees | 8 | 60 |
| M2 | Y | 0.9 degrees | 4 | 60 |
| M3 | Z | 1.8 degrees | 8 | 60 |

M2 was reported as a JUGETEK 42JT47-1684A. The exact Z motor models and driven gear tooth count remain to be confirmed. The proposed travel value assumes 10 drive teeth and 60 driven teeth: one motor revolution then produces 60 degrees at the output. With that scaling, one Y or Z unit represents one output degree even though TinyG displays millimeters. The reported configuration had travel set to 90; M4 was disabled.

## Before normal motion

- Save the existing controller settings and confirm the gear tooth counts, motor assignments, and polarity.
- Verify the output with a small, slow incremental move before running normal motion or homing.
- Recheck feed, homing speed, and backoff settings. Changing travel from 90 to 60 commands 1.5 times the previous physical speed or distance at unchanged numeric values. Y-min was reported as homing only, not a normal-motion limit.
- Check Z motors together, measure backlash and repeatability, and document the verified setup before changing the control software.

Historical material remains in the sibling TinyG and motion_control folders. Neither was imported into this repository.
