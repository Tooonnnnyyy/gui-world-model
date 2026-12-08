# Agent instructions (Claude Code, Codex, any agent)

This repository is offline research on data that [Ode](https://github.com/Tooonnnnyyy/ode-muse-body) records. Read
[README.md](README.md) for what it does, [docs/DATA.md](docs/DATA.md) for the timeline contract and
[docs/ROADMAP.md](docs/ROADMAP.md) for the plan.

## Rules

- **No device access from here.** Nothing in this repository sends input to an iPad, iPhone or board, or opens a
  serial port. Data collection happens in Ode, attended by the owner, under Ode's own rules.
- **No private data in git.** Real timelines, frames, screenshots, fitted outputs and calibration files stay
  untracked. Tests use synthetic data or fixtures written by Ode's code from a simulated device.
- **Claims follow evidence.** Say "synthetic" for synthetic results. A result on real data names the session it came
  from and how many episodes it used. Never present an assumed iOS behaviour as measured.
- **Credit.** Keep [NOTICE](NOTICE). Public demos, videos and posts credit ESP32 iPhone Agent by Henry Yuan.
- **The Ode contract.** If Ode changes its timeline rows, regenerate `tests/fixtures/ode-timeline.jsonl` with
  `tests/fixtures/make_ode_fixture.py` and update docs/DATA.md in the same change.
- **Licenses of models and data.** Before using a model or dataset, check its license. Prefer MIT, Apache-2.0 or BSD.
  An AGPL or non-commercial component needs the owner's decision first.

## Checks

```sh
ruff check .
python -m pytest -q        # the MATLAB parity test runs when GNU Octave is installed
```

Code, commits and documents are in English. Talk to the owner in Simplified Chinese.
