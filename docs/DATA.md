# Data: Ode's input timeline as a pointer dataset

## Where it comes from

Ode writes one JSON row per HTTP request, per board command outside a request, and per pointer observation outside a
request. The rows go to `$HIDAGENT_DATA/traces/input-timelines.jsonl` (default `~/.hidagent/traces`). When the file
reaches 16 MiB, Ode moves it to `input-timelines.previous.jsonl` and starts a new one. Each row has an `events` list.
Every event carries `mono_s`, the Mac's monotonic clock in seconds.

## Events this repository reads

| Event | Fields used | Meaning |
|---|---|---|
| `command_enqueue` | `command_id`, `command`, `args`, `link_generation` | a board command; `args` exists only on this event and only for numbers-only commands (`move`, `home`, `scroll`, `tune`, `typing`), never for typed text |
| `command_write_done` | `command_id` | the line left the Mac: the first HID report starts about now |
| `command_finish` | `command_id`, `outcome` | `ok`, or a failure whose delivery may be unknown |
| `pointer_observed` | `phase`, `found`, `target`, `rejected`, `axes`, `span`, `device`, `orientation`, `width`, `height`, `anchor`, `pace_ms`, `escape_used` | where the pointer was seen, as screen fractions, or `found: null`. `phase` is `calibration` (the two stops), `calibration_grid` (nine points, each after a `home`) or `aim`. `rejected` is true when Ode itself discarded the sighting as something else that moved |

`move` and `home` arguments are wire units: Ode has already multiplied them by `axes` (±1 per axis), so screen
direction = wire × axes. The board splits a `move dx dy` into reports of at most `step` units (default 10), one every
`ms` (default 40, set with `tune <step> <ms>`). `home` sends 50 reports of ±127 against each wire sign, which pins the
pointer in a corner.

## How episodes are cut

- An episode starts at a `home` that finished `ok`.
- It ends at the next `home`, or at a board link change (`link_generation`).
- It also ends at any `move` that did not finish `ok`, whose delivery may be unknown.
- It also ends at a `move` with no `args` (a timeline from before Ode recorded them).
- It also ends at a row that dropped events (`dropped_events > 0`): moves may be missing.
- Within an episode, every report is rebuilt and timestamped from `command_write_done` and the pace.
- A `pointer_observed` event is the position *before* the wiggle that found it: the last two moves `+n 0`, `-n 0`
  with `|n| ≤ 24`. Its sample covers the reports since the previous sample (or since `home`) up to that wiggle.
- Left out of the fit:
  - observations with `found: null`;
  - observations Ode marked `rejected`;
  - observations within 3% of an edge (iOS stops the pointer there);
  - observations found by the escape probe;
  - observations whose `axes` or device shape differ from the episode's.
- A monotonic clock that jumps back by more than 10 minutes is a new boot of the Mac. Episodes never cross it.

`python -m gui_world_model.pointer report` prints how many observations each rule skipped.

## Collecting real data (attended, in Ode)

1. Start Ode as usual: the iPad on AirPlay and Bluetooth, the owner present.
2. Run **Calibrate** three to five times. Each run gives one episode with two stops, then nine one-move episodes
   (the grid), each from a known corner.
3. Run a few ordinary tasks that tap. Each tap adds aiming observations.
4. Run `python -m gui_world_model.pointer report --csv-dir runs/csv` here. Keep `runs/` out of git.

Ten episodes on one device and orientation give a first held-out comparison. Pace experiments (`HID_POINTER_MS`)
are separate sessions: report them separately.
