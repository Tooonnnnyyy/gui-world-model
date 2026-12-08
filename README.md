# gui-world-model

Learning a real iPad from an AI agent's own logs.

[Ode](https://github.com/Tooonnnnyyy/ode-muse-body) is an AI agent that operates an iPad or iPhone. It sees the screen
over AirPlay and moves a Bluetooth mouse emulated by a XIAO ESP32-C3. Every step leaves a record: which mouse reports
went out, and where the pointer appeared next. This repository turns those records into models of the device:

| Step | Question | Method | Status |
|---|---|---|---|
| **W1** | How do mouse units become pointer motion? | System identification with leave-one-episode-out validation, in Python and MATLAB | Offline done; waiting for real data |
| W2 | What will the screen look like after this action? | Action-conditioned latent world model, used as a verifier | Planned |
| W3 | Where can I click, without a cloud model? | Distill a large screen parser into a small Core ML detector | Planned |
| W4 | How do I hit a target in the fewest moves? | Model-based aiming controller on the W1 model | Planned |
| W5 | Can the board aim on its own? | The inverse W1 model on the ESP32-C3 | Planned |

Plan, acceptance criteria and what a reviewer looks for: [docs/ROADMAP.md](docs/ROADMAP.md). Prior work:
[docs/REFERENCES.md](docs/REFERENCES.md).

## Why the pointer is a modelling problem

iPadOS gives a Bluetooth mouse no absolute positioning, and its pointer has acceleration, smoothing, edge stops and
snapping to buttons. We found no public model of its transfer function. Ode copes with it by calibrating a straight
line and correcting each tap from the picture, so a tap takes several seconds of pointer motion.

The rig is a closed loop that most pointer studies do not have: exact HID reports go in, and screen frames come out.
W1 uses it to fit models that explain where the pointer lands.

## W1: pointer system identification

`gui_world_model/pointer.py` rebuilds every HID report from Ode's input timeline, with the firmware's own splitting
rule, and fits four models of the motion between two pointer observations:

| Model | Per axis | Idea |
|---|---|---|
| `span` | Δ = U / span | Ode's deployed calibration line (no fit) |
| `linear` | Δ = k·U | one gain |
| `affine` | Δ = k·U − b·S | a fixed loss each time the pointer starts moving |
| `dynamic` | Δ = g₀·U + g₁·V(τ) | the gain rises with a first-order filtered report speed: a warm-up after rest |

U is the units sent, S the moves started, and V(τ) the units weighted by the filtered speed. For a fixed τ the dynamic
model is linear in (g₀, g₁). The fit therefore solves least squares on a grid of τ and keeps the best (variable
projection), and the MATLAB script refines τ continuously with `fminsearch`.

### Results on a synthetic pointer with a known truth

`python -m gui_world_model.pointer demo` simulates 12 episodes: calibration plus aiming, with chunked moves, 3-5 px
detection noise and a warm-up of τ = 0.16 s. The truth is an assumption, not a measurement of iOS.

| Model | Held-out median error | p90 |
|---|---|---|
| span | 36.75 px | 63.17 px |
| linear | 20.36 px | 43.57 px |
| affine | 18.68 px | 43.40 px |
| dynamic | 6.21 px | 13.42 px |

The dynamic model recovers the truth: 460.2 and 1000.0 units across the screen (true 460 and 1000), a rest gain of
0.55 and 0.54 (true 0.55), and τ = 0.16 s, refined to 0.163 s. Its error is at the detection-noise floor. The MATLAB
script gives the same numbers to the hundredth of a pixel (checked in CI with GNU Octave).

**On real data: not yet.** The timelines have recorded move arguments and pointer observations only since Ode's
change for this project. The first real result needs an attended session on the iPad (see docs/DATA.md).

### Run it

```sh
python -m gui_world_model.pointer demo                       # synthetic, no device
python -m gui_world_model.pointer report --csv-dir runs/csv  # Ode's timelines in ~/.hidagent/traces
```

Then, in MATLAB or Octave, from `matlab/`: `fit_pointer('../runs/csv')`.

No dependencies beyond the Python standard library. Tests: `python -m pytest -q`. The MATLAB parity test runs when
`octave` is installed.

## Data and privacy

Timelines hold numbers only: commands, device sizes and pointer positions, never screen content or typed text. They
still describe the owner's devices and habits, so real timelines and every output stay out of git (`.gitignore`).
The fixture in `tests/fixtures` was written by Ode's own code from a simulated pointer.

## Credits

Ode builds on [ESP32 iPhone Agent](https://github.com/onehumanbeing/esp32-iphone-agent) by Henry Yuan (MIT). The HID
report rule in `pointer.py` mirrors Ode's board firmware. See [NOTICE](NOTICE). Public demos, videos and posts of
this work credit ESP32 iPhone Agent too.
