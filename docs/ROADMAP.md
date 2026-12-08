# Roadmap

Each step is 2-4 weeks for one person on an Apple Silicon Mac, an iPad, an iPhone, two XIAO ESP32-C3 boards and
student MATLAB, with free Colab for training bursts. The steps come from a survey of prior work on 2026-12-07
([REFERENCES.md](REFERENCES.md)). "Reviewer" means what an industry or research reviewer will look for.

## W1. Identify the iPadOS pointer (system identification)

- [x] Rebuild HID reports from Ode's timelines; four models; leave-one-episode-out errors; synthetic truth recovered
- [x] The same fit in MATLAB, checked against Python with GNU Octave in CI
- [ ] First real session: 10+ calibration episodes on the iPad in portrait; report held-out errors
- [ ] Cross-day repeatability: a second session on another day, fit on one and test on the other
- [ ] Add model families: a static gain curve with several speeds (pace experiments), Hammerstein-Wiener (`nlhw`),
      NARX (SysIdentPy), and a Gaussian process with active choice of the next probe speed
- [ ] Separate the edge stops and the snapping to buttons from the free-space model

Reviewer:
- held-out sessions;
- an uncertainty plot;
- an ablation of each modelled effect;
- an error budget (detection noise, AirPlay latency, model error);
- an open synthetic dataset and a one-command reproduction.

## W2. Action-conditioned GUI world model as a verifier

- [ ] Log (frame before, action, frame after) in Ode, with the same privacy gate as its cloud frames
- [ ] Frozen encoder (DINOv3-S/16, MobileCLIP2 or V-JEPA 2 ViT-L features) and a small predictor (10-50M
      parameters, MLX or MPS) for the next-screen embedding, plus a change-mask head
- [ ] Verifier: flag a missed tap, a wrong screen or a no-op from the prediction error; one-step action ranking

Reviewer:
- AUROC for detecting a wrong transition, against a pixel-difference baseline and a vision-model judge;
- cost per check;
- apps never seen in training;
- negative results stated plainly.

## W3. Distill a screen parser into a small on-device detector

- [ ] Pseudo-label a few thousand iPad and iPhone frames with OmniParser v2 (`icon_detect_v3`, MIT)
- [ ] Correct a 300-frame gold set by hand
- [ ] Train a permissive student (RF-DETR Nano or the MIT YOLO), export it with coremltools, and measure it on the
      Mac and the iPhone

Reviewer:
- a clean license chain (no AGPL if it will be published);
- the student-teacher gap;
- a latency/accuracy Pareto chart;
- label noise;
- failures per app.

## W4. Model-based aiming

- [ ] Simulator from W1 (plus the snapping field from W3 boxes)
- [ ] Compare in simulation, then on the iPad: the open-loop inverse, MPPI over the model, and a small learned policy

Reviewer: the gap between simulation and the real device, success within N moves, and taps per target against
Ode today.

## W5. The inverse model on the ESP32-C3

- [ ] A lookup table or tiny MLP (emlearn or TFLite Micro) that turns "Δ pixels" into a report schedule on the board
- [ ] Flash and RAM use, time per inference, BLE report-timing jitter

Reviewer: int8 against float accuracy, deterministic timing tests, and a plain statement of what the C3 cannot do
(no camera interface, no SIMD).

## Rules for every step

- No device access from this repository: data comes from attended Ode sessions.
- Real data stays out of git; results name their session and episode count; synthetic results say so.
- Each step ends with a short write-up: question, method, held-out result, what failed, next step.
