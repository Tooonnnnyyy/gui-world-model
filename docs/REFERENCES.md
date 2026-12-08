# References

Read on 2026-12-07 from the project pages, the GitHub API (through a mirror), the Hugging Face API and arXiv. Licenses
are as GitHub or Hugging Face report them; check the license file again before you depend on one. Nothing here has
been run in this repository unless the roadmap says so.

## W1. Pointer transfer functions and system identification

| Link | Why it matters | License |
|---|---|---|
| https://github.com/INRIA/libpointing | method and replicas of the Windows, OS X and Xorg pointer transfer functions (Casiez and Roussel, UIST 2011) | GPL-2.0-or-later |
| https://wayland.freedesktop.org/libinput/doc/latest/pointer-acceleration.html | a documented open acceleration family (adaptive, flat, custom) | MIT (libinput) |
| https://github.com/wilsonrljr/sysidentpy | NARX/NARMAX identification: input memory for the warm-up | BSD-3-Clause |
| https://github.com/dynamicslab/pysindy | sparse identification of a gain law | MIT |
| https://github.com/cornellius-gp/gpytorch | Gaussian processes for the gain curve and active probing | MIT |
| https://github.com/pnnl/neuromancer | neural state-space models and differentiable MPC | BSD-style |
| MATLAB System Identification Toolbox: `nlhw`, `idNeuralStateSpace`, `nlssest` | Hammerstein-Wiener is "acceleration curve + smoothing filter" | student license |
| https://support.apple.com/105004 | Apple's user docs for a pointer on iPad; no public curve or absolute mode was found | - |

## W2. World models

| Link | Why it matters | License |
|---|---|---|
| https://github.com/gaoyuezhou/dino_wm | world model on frozen patch features plus MPC: the recipe to copy | MIT |
| https://github.com/facebookresearch/vjepa2 | video encoder and an action-conditioned latent world model (2-AC) | MIT |
| arXiv 2610.11942 (LGWM) | decoder-free GUI world model that predicts the next screen's representation; no code found | - |
| https://github.com/yuntian-group/neural-os | a GUI simulated frame by frame from mouse and keys: closest prior work, needs large GPUs | not specified |
| https://github.com/trillion-labs/gWorld | next mobile screen as renderable HTML (8B, 32B) | Apache-2.0 |
| https://github.com/danijar/dreamerv3 | the canonical latent world model with planning in imagination | MIT |
| https://github.com/nicklashansen/tdmpc2 | latent dynamics with MPPI planning (also W4) | MIT |
| HF xwk123/Mobile-GUI-Worldmodel-SFT; HF smolagents/android-control | (screen, action, next screen) transitions | other; not tagged |

## W3. Screen parsing and on-device vision

| Link | Why it matters | License |
|---|---|---|
| https://github.com/microsoft/OmniParser (HF microsoft/OmniParser-v2.0) | the teacher; `icon_detect_v3` is MIT, the older `icon_detect` is AGPL-3.0 | per folder |
| https://github.com/roboflow/rf-detr | permissive real-time detector (Nano to Large) | Apache-2.0 |
| https://github.com/MultimediaTechLab/YOLO | MIT YOLOv9, the teacher's own lineage | MIT |
| https://github.com/apple/coremltools | export to the Neural Engine | BSD-3-Clause |
| https://github.com/Blaizzy/mlx-vlm | run and LoRA-tune vision-language models on Apple Silicon | MIT |
| HF showlab/ShowUI-2B; HF osunlp/UGround-V1-2B; HF ByteDance-Seed/UI-TARS-2B-SFT | small grounding models | MIT; Apache-2.0; Apache-2.0 |
| HF rootsautomation/ScreenSpot; HF likaixin/ScreenSpot-Pro | grounding benchmarks, small targets | Apache-2.0; MIT |
| https://github.com/ultralytics/ultralytics | fastest path to Core ML, but AGPL-3.0 | AGPL-3.0 |

## W5. Microcontroller inference

| Link | Why it matters | License |
|---|---|---|
| https://github.com/emlearn/emlearn | trees, kNN and small MLPs compiled to C: fits about 400 KB of SRAM | MIT |
| https://github.com/espressif/esp-tflite-micro | TFLite Micro for Espressif chips; the C3 gets generic kernels only | Apache-2.0 |

## Talks to start with

- "How Agents Train Inside World Models, Dreamer to Genie 3" (Frontier Research Club): https://www.youtube.com/watch?v=6G8AJi4Bl-w
- "V-JEPA 2 w/ Nicolas Ballas" (alphaXiv): https://www.youtube.com/watch?v=o8Cexk56oBk
- "Introduction to System Identification" (MATLAB): https://www.youtube.com/watch?v=u7hJ1aF-JrU
- "WWDC25: Get started with MLX for Apple silicon" (Apple Developer): https://www.youtube.com/watch?v=UbzOBg8fsxo
