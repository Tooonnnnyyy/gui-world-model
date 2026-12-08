"""W1, pointer system identification: how a BLE HID board's mouse units become pointer motion on an iPad or iPhone.

[INPUT]: Ode's input timelines (`input-timelines.previous.jsonl`, then `input-timelines.jsonl`, under
         `$HIDAGENT_DATA/traces`, default `~/.hidagent/traces`): numbers-only `move`/`home`/`tune` arguments and
         `pointer_observed` events (schema: docs/DATA.md). The HID report rule mirrors `motion_steps.h` and `home`
         in Ode's board firmware (see NOTICE).
[OUTPUT]: `load_samples`, four models compared by leave-one-episode-out error (`report`), CSV files for
          `matlab/fit_pointer.m`, and `synthesize`, a timeline generator with a known truth for tests and demos.
[POS]: offline. It reads local diagnostics only: it sends no input and opens no device or network.
       Timelines hold device sizes and pointer positions, never screen content; keep them and its output untracked.

    python -m gui_world_model.pointer report [--traces DIR] [--json OUT] [--csv-dir DIR]
    python -m gui_world_model.pointer demo [--seed N] [--csv-dir DIR]
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import random
import sys
from dataclasses import dataclass, field
from pathlib import Path

STEP, STEP_MS = 10, 40          # firmware defaults until a `tune <step> <ms>`
HOME_REPORTS, HOME_DELTA = 50, 127
PROBE_MAX = 24                   # a move pair (+n 0, -n 0) up to this size is the pointer-finding wiggle
EDGE = 0.03                      # observations this close to an edge are left out: iOS stops the pointer there
STANDARD_SPEED = STEP * 0.040 / (STEP_MS / 1000)  # units per 40 ms at the default pace (10)
TAUS = (0.0, 0.02, 0.04, 0.08, 0.12, 0.16, 0.24, 0.32, 0.48, 0.64, 1.0, 1.6)  # seconds; 0 = static gain curve
REBOOT_GAP_S = 600.0             # a monotonic clock that jumps back this far is a new boot of the Mac
MODELS = ('span', 'linear', 'affine', 'dynamic')
GATE_UNITS = 100                 # an axis with at least this many units moved is checked against the others
GATE_RATIO = 2.5                 # a sample whose units-per-screen is off the profile median by more is left out
GATE_MIN_SAMPLES = 5


def lround(value: float) -> int:
    """C `lround`: halves away from zero, as the firmware rounds."""
    return int(math.copysign(math.floor(abs(value) + 0.5), value))


def motion_steps(dx: int, dy: int, step: int) -> list[tuple[int, int]]:
    """The HID reports of `move dx dy`, exactly as `MotionSteps` in the firmware cuts them."""
    count = math.ceil(math.hypot(dx, dy) / step)
    out, px, py = [], 0, 0
    for index in range(1, count + 1):
        nx, ny = lround(dx * index / count), lround(dy * index / count)
        out.append((nx - px, ny - py))
        px, py = nx, ny
    return out


@dataclass
class Report:
    """One mouse report, in wire units, with when it left the board (Mac monotonic seconds, estimated)."""
    t: float
    dx: int
    dy: int
    period: float
    home: bool = False


@dataclass
class Sample:
    """One pointer observation and the reports since its reference point (the home corner or the previous one)."""
    profile: str
    episode: int
    phase: str
    start: tuple[float, float]
    found: tuple[float, float]
    first: int                    # report slice [first, end) of the episode
    end: int
    size: tuple[int, int]         # frame pixels
    span: tuple | None            # the deployed calibration's units across the screen
    moves: list[tuple[int, int]] = field(default_factory=list)  # screen-direction command totals in the slice


@dataclass
class Episode:
    """From one `home` to the next, on one board link, while every pointer command is known to have arrived."""
    number: int
    reports: list[Report]
    wire_home: tuple[int, int]
    commands: list[tuple[int, int, int]] = field(default_factory=list)  # (dx, dy, first report index)
    axes: tuple[int, int] | None = None
    profile: str | None = None
    samples: list[Sample] = field(default_factory=list)
    used: int = 0                 # reports already assigned to a sample

    def corner(self) -> tuple[float, float]:
        """Where `home` leaves the pointer, in screen fractions: the firmware moves against each wire sign."""
        pairs = zip(self.wire_home, self.axes, strict=True)
        return tuple(float((-1 if sign >= 0 else 1) * axis > 0) for sign, axis in pairs)


def _rows(paths):
    for path in paths:
        if not path.exists():
            continue
        for line in path.read_text().splitlines():
            try:
                yield json.loads(line)
            except ValueError:
                continue


def _events_from(rows):
    """All timeline events, each tagged with its boot session, in time order."""
    session, last, out = 0, None, []
    for row in rows:
        times = [e['mono_s'] for e in row.get('events', []) if isinstance(e.get('mono_s'), (int, float))]
        if not times:
            continue
        if last is not None and min(times) < last - REBOOT_GAP_S:
            session += 1
            last = max(times)
        else:
            last = max(times) if last is None else max(last, max(times))
        out.extend((session, e) for e in row['events'] if isinstance(e.get('mono_s'), (int, float)))
        if row.get('dropped_events'):
            # The row lost events after its last kept one: moves may be missing from there on.
            kept = [e['mono_s'] for e in row['events'] if e.get('event') != 'finish' and 'mono_s' in e]
            out.append((session, {'event': 'timeline_gap', 'mono_s': max(kept or times) + 1e-6}))
    return sorted(out, key=lambda item: (item[0], item[1]['mono_s']))


def _items(events):
    """Commands (with outcome and write time) and pointer observations, in the order they happened."""
    pending, items = {}, []
    for session, event in events:
        kind = event.get('event')
        key = (session, event.get('command_id'))
        if kind == 'command_enqueue':
            pending[key] = {'kind': 'command', 'session': session, 'name': event.get('command'),
                            'args': event.get('args'), 'link': event.get('link_generation'),
                            't': event['mono_s'], 'outcome': None}
        elif kind == 'command_write_done' and key in pending:
            pending[key]['t'] = event['mono_s']
        elif kind == 'command_finish' and key in pending:
            command = pending.pop(key)
            command['outcome'] = event.get('outcome')
            items.append(command)
        elif kind == 'timeline_gap':
            items.append({'kind': 'gap', 'session': session, 't': event['mono_s']})
        elif kind == 'pointer_observed':
            items.append({'kind': 'observation', 'session': session, 't': event['mono_s'], **event})
    return sorted(items, key=lambda item: (item['session'], item['t']))


def _profile(observation) -> str:
    return '{}-{}-{}x{}'.format(observation.get('device'), observation.get('orientation'),
                                observation.get('width'), observation.get('height'))


def build_episodes(items) -> tuple[list[Episode], dict]:
    """Cut the command stream into episodes and attach their observations. Returns episodes and skip counts."""
    episodes, skipped = [], {'no_args': 0, 'uncertain': 0, 'link_change': 0, 'axes_change': 0, 'edge': 0,
                             'not_found': 0, 'rejected': 0, 'escape': 0, 'outside_episode': 0, 'timeline_gap': 0}
    episode, link, session, step, pace = None, None, None, STEP, STEP_MS

    def close():
        nonlocal episode
        if episode is not None and episode.samples:
            episodes.append(episode)
        episode = None

    for item in items:
        if item['session'] != session:
            close()
            session, link, step, pace = item['session'], None, STEP, STEP_MS
        if item['kind'] == 'command':
            if item['link'] != link:
                if episode is not None:
                    skipped['link_change'] += 1
                close()
                link, step, pace = item['link'], STEP, STEP_MS
            name, args, ok = item['name'], item['args'], item['outcome'] == 'ok'
            if name == 'tune':
                if ok and args and len(args) == 2:
                    step, pace = args
                continue
            if name == 'home':
                close()
                if not ok or (args is not None and len(args) != 2):
                    skipped['uncertain'] += 1
                    continue
                signs = tuple(args) if args else (1, 1)
                wire = tuple(HOME_DELTA if sign < 0 else -HOME_DELTA for sign in signs)
                period = pace / 1000
                reports = [Report(item['t'] + i * period, *wire, period, home=True) for i in range(HOME_REPORTS)]
                episode = Episode(len(episodes), reports, signs)
                episode.used = len(reports)
            elif name == 'move' and episode is not None:
                if not ok:
                    skipped['uncertain'] += 1
                    close()
                    continue
                if not args or len(args) != 2:
                    skipped['no_args'] += 1
                    close()
                    continue
                period = pace / 1000
                previous = episode.reports[-1].t if episode.reports else item['t'] - 1
                start = max(item['t'], previous + period)
                episode.commands.append((args[0], args[1], len(episode.reports)))
                for i, (dx, dy) in enumerate(motion_steps(args[0], args[1], step)):
                    episode.reports.append(Report(start + i * period, dx, dy, period))
            continue
        if item['kind'] == 'gap':
            if episode is not None:
                skipped['timeline_gap'] += 1
            close()
            continue
        _observe(episode, item, skipped)
    close()
    for number, kept in enumerate(episodes):
        kept.number = number
        for sample in kept.samples:
            sample.episode = number
    return episodes, skipped


def _observe(episode, observation, skipped) -> None:
    if episode is None:
        skipped['outside_episode'] += 1
        return
    axes = tuple(observation.get('axes') or (None, None))
    if None in axes:
        skipped['outside_episode'] += 1
        return
    if episode.axes is None:
        episode.axes, episode.profile = axes, _profile(observation)
    elif episode.axes != axes or episode.profile != _profile(observation):
        skipped['axes_change'] += 1
        return
    found = observation.get('found')
    if not found:
        skipped['not_found'] += 1
        return
    if observation.get('rejected'):
        skipped['rejected'] += 1  # Ode judged it something else that moved, not the pointer
        return
    if observation.get('escape_used'):
        skipped['escape'] += 1  # the escape probe moved the pointer by a route this tool does not rebuild
        return
    end = len(episode.reports)
    if len(episode.commands) >= 2:  # the wiggle that found the pointer: the position is from before it
        (ax, ay, a_first), (bx, by, _) = episode.commands[-2:]
        if ay == by == 0 and ax == -bx and 0 < abs(ax) <= PROBE_MAX and a_first >= episode.used:
            end = a_first
    if not all(EDGE < float(v) < 1 - EDGE for v in found):
        skipped['edge'] += 1
        return
    previous = episode.samples[-1].found if episode.samples else episode.corner()
    span = observation.get('span')
    moves = [(dx * episode.axes[0], dy * episode.axes[1]) for dx, dy, first in episode.commands
             if episode.used <= first < end]
    width, height = observation.get('width') or 0, observation.get('height') or 0
    episode.samples.append(Sample(episode.profile, episode.number, str(observation.get('phase')), previous,
                                  (float(found[0]), float(found[1])), episode.used, end, (width, height),
                                  tuple(span) if span and None not in span else None, moves))
    episode.used = end


def load_samples(traces: Path) -> tuple[list[Episode], dict]:
    paths = [traces / 'input-timelines.previous.jsonl', traces / 'input-timelines.jsonl']
    return build_episodes(_items(_events_from(_rows(paths))))


def speeds(episode: Episode, tau: float) -> list[float]:
    """First-order filtered report speed before each report's gain applies (units per 40 ms).

    Idle time decays the state, the report's own interval pulls it toward the report speed. tau 0 is a static
    gain curve; a larger tau is a slower warm-up after rest."""
    state, out, previous = 0.0, [], None
    for report in episode.reports:
        speed = math.hypot(report.dx, report.dy) * 0.040 / report.period
        idle = 0.0 if previous is None else max(0.0, report.t - previous - report.period)
        if tau <= 0:
            state = speed
        else:
            state *= math.exp(-idle / tau) if previous is not None else 0.0
            state = speed + (state - speed) * math.exp(-report.period / tau)
        out.append(state)
        previous = report.t
    return out


def features(episode: Episode, sample: Sample, speed: list[float] | None) -> dict:
    """Per screen axis: units moved (U), moves started (S, signed) and speed-weighted units (V)."""
    ax, ay = episode.axes
    out = {}
    for axis, sign, index in (('x', ax, 0), ('y', ay, 1)):
        units = weighted = 0.0
        for n in range(sample.first, sample.end):
            report = episode.reports[n]
            delta = (report.dx, report.dy)[index] * sign
            units += delta
            if speed is not None:
                weighted += delta * speed[n] / STANDARD_SPEED
        started = sum((move[index] > 0) - (move[index] < 0) for move in sample.moves)
        out[axis] = {'U': units, 'S': float(started), 'V': weighted}
    return out


def solve(rows: list[list[float]], targets: list[float]) -> list[float]:
    """Least squares by the normal equations, with a tiny ridge so an unused column stays at zero."""
    size = len(rows[0])
    matrix = [[sum(r[i] * r[j] for r in rows) + (1e-9 if i == j else 0.0) for j in range(size)] for i in range(size)]
    vector = [sum(r[i] * t for r, t in zip(rows, targets, strict=True)) for i in range(size)]
    for col in range(size):
        pivot = max(range(col, size), key=lambda r: abs(matrix[r][col]))
        matrix[col], matrix[pivot] = matrix[pivot], matrix[col]
        vector[col], vector[pivot] = vector[pivot], vector[col]
        for row in range(col + 1, size):
            factor = matrix[row][col] / matrix[col][col]
            matrix[row] = [a - factor * b for a, b in zip(matrix[row], matrix[col], strict=True)]
            vector[row] -= factor * vector[col]
    out = [0.0] * size
    for row in range(size - 1, -1, -1):
        out[row] = (vector[row] - sum(matrix[row][c] * out[c] for c in range(row + 1, size))) / matrix[row][row]
    return out


def _columns(model: str, feature: dict) -> list[float]:
    return {'linear': [feature['U']], 'affine': [feature['U'], -feature['S']],
            'dynamic': [feature['U'], feature['V']]}[model]


class Fit:
    """One model fitted on a set of (episode, sample) pairs. Parameters are per screen axis."""

    def __init__(self, model: str, pairs, cache):
        self.model, self.tau, self.params = model, None, {}
        if model == 'span':
            return
        taus = TAUS if model == 'dynamic' else (None,)
        best = None
        for tau in taus:
            params, error = {}, 0.0
            for axis, index in (('x', 0), ('y', 1)):
                rows = [_columns(model, cache(e, s, tau)[axis]) for e, s in pairs]
                targets = [s.found[index] - s.start[index] for _, s in pairs]
                params[axis] = solve(rows, targets)
                error += sum((sum(c * p for c, p in zip(r, params[axis], strict=True)) - t) ** 2
                             for r, t in zip(rows, targets, strict=True))
            if best is None or error < best[0]:
                best = (error, tau, params)
        _, self.tau, self.params = best

    def predict(self, episode: Episode, sample: Sample, cache) -> tuple[float, float] | None:
        feature = cache(episode, sample, self.tau)
        out = []
        for axis, index in (('x', 0), ('y', 1)):
            if self.model == 'span':
                if not sample.span or not sample.span[index]:
                    return None
                delta = feature[axis]['U'] / sample.span[index]
            else:
                columns = _columns(self.model, feature[axis])
                delta = sum(c * p for c, p in zip(columns, self.params[axis], strict=True))
            out.append(min(1.0, max(0.0, sample.start[index] + delta)))
        return out[0], out[1]


def _cache():
    speed_memo, feature_memo = {}, {}

    def get(episode, sample, tau):
        key = (id(episode), sample.first, sample.end, tau)
        if key not in feature_memo:
            speed = None
            if tau is not None:
                if (id(episode), tau) not in speed_memo:
                    speed_memo[(id(episode), tau)] = speeds(episode, tau)
                speed = speed_memo[(id(episode), tau)]
            feature_memo[key] = features(episode, sample, speed)
        return feature_memo[key]
    return get


def _percentile(values, q):
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    low, high = math.floor(position), math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def _describe(fit: Fit) -> dict:
    if fit.model == 'span':
        return {'parameters': 'none: units / calibrated span (the deployed mapping without its seen-point line)'}
    out = {'tau_s': fit.tau} if fit.model == 'dynamic' else {}
    for axis in ('x', 'y'):
        p = fit.params[axis]
        if fit.model == 'linear':
            out[axis] = {'units_across_screen': round(1 / p[0], 1) if p[0] else None}
        elif fit.model == 'affine':
            out[axis] = {'units_across_screen': round(1 / p[0], 1) if p[0] else None,
                         'units_lost_per_move_start': round(p[1] / p[0], 2) if p[0] else None}
        else:
            steady = p[0] + p[1]
            out[axis] = {'units_across_screen_at_speed': round(1 / steady, 1) if steady else None,
                         'gain_at_rest_vs_speed': round(p[0] / steady, 3) if steady else None}
    return out


def _units_across(episode: Episode, sample: Sample) -> list[tuple[float, float | None]]:
    """Per screen axis: units moved and the units per screen implied by the sample alone (None: it did not
    move that way, or moved against the command)."""
    out = []
    for index, axis in enumerate('xy'):
        units = features(episode, sample, None)[axis]['U']
        moved = sample.found[index] - sample.start[index]
        out.append((units, units / moved if units * moved > 0 and abs(moved) >= 0.01 else None))
    return out


def inconsistent(pairs: list[tuple[Episode, Sample]]) -> set[int]:
    """Samples whose own motion contradicts the rest of their profile: a detection of something that is not the
    pointer, which Ode's target check cannot reject where there is no target (the calibration stops).

    An axis that moved at least GATE_UNITS must move with the command, by at least 1% of the screen, at a
    units-per-screen within GATE_RATIO of the median of every sample's own estimate. This is data cleaning, like
    the edge rule: it reads each sample's own ratio and never a fitted model, and a held-out sample's ratio
    counts toward the median it is checked against."""
    if len(pairs) < GATE_MIN_SAMPLES:
        return set()
    own = [_units_across(e, s) for e, s in pairs]
    medians = []
    for index in range(2):
        ratios = [r[index][1] for r in own if abs(r[index][0]) >= GATE_UNITS and r[index][1] is not None]
        medians.append(_percentile(ratios, .5) if ratios else None)
    bad = set()
    for (_, sample), axes in zip(pairs, own, strict=True):
        for (units, ratio), median in zip(axes, medians, strict=True):
            if abs(units) < GATE_UNITS or median is None:
                continue
            if ratio is None or not 1 / GATE_RATIO <= ratio / median <= GATE_RATIO:
                bad.add(id(sample))
    return bad


def report(episodes: list[Episode], skipped: dict | None = None) -> dict:
    """Leave-one-episode-out pixel errors of every model, per device profile, plus the fit on all episodes."""
    cache, out = _cache(), {'skipped': skipped or {}, 'profiles': {}}
    by_profile = {}
    for episode in episodes:
        by_profile.setdefault(episode.profile, []).append(episode)
    for profile, group in sorted(by_profile.items()):
        pairs = [(e, s) for e in group for s in e.samples]
        bad = inconsistent(pairs)
        pairs = [(e, s) for e, s in pairs if id(s) not in bad]
        entry = {'episodes': len(group), 'samples': len(pairs), 'inconsistent': len(bad),
                 'phases': {p: sum(s.phase == p for _, s in pairs) for p in sorted({s.phase for _, s in pairs})}}
        if len(group) < 3:
            entry['note'] = 'fewer than 3 episodes: no held-out error'
        else:
            entry['held_out'] = {}
            for model in MODELS:
                errors, aim = [], []
                for held in group:
                    fit = Fit(model, [(e, s) for e, s in pairs if e is not held], cache)
                    for sample in held.samples:
                        if id(sample) in bad:
                            continue
                        guess = fit.predict(held, sample, cache)
                        if guess is None:
                            continue
                        w, h = sample.size
                        pixels = math.hypot((guess[0] - sample.found[0]) * w, (guess[1] - sample.found[1]) * h)
                        errors.append(pixels)
                        if sample.phase == 'aim':
                            aim.append(pixels)
                entry['held_out'][model] = {
                    'n': len(errors),
                    'median_px': None if not errors else round(_percentile(errors, .5), 2),
                    'p90_px': None if not errors else round(_percentile(errors, .9), 2),
                    'aim_median_px': None if not aim else round(_percentile(aim, .5), 2)}
        entry['fit_on_all'] = {model: _describe(Fit(model, pairs, cache)) for model in MODELS}
        out['profiles'][profile] = entry
    return out


def write_csv(episodes: list[Episode], folder: Path) -> None:
    """samples.csv and reports.csv for matlab/fit_pointer.m. Report indexes are 0-based and half-open [first, end).
    Samples `inconsistent` leaves out of `report` are left out here too, so both fit the same samples."""
    folder.mkdir(parents=True, exist_ok=True)
    bad = set()
    for profile in {e.profile for e in episodes}:
        bad |= inconsistent([(e, s) for e in episodes if e.profile == profile for s in e.samples])
    with (folder / 'samples.csv').open('w', newline='') as stream:
        out = csv.writer(stream)
        out.writerow(['profile', 'episode', 'phase', 'start_x', 'start_y', 'found_x', 'found_y', 'first', 'end',
                      'axis_x', 'axis_y', 'starts_x', 'starts_y', 'width', 'height', 'span_w', 'span_h'])
        for episode in episodes:
            for sample in episode.samples:
                if id(sample) in bad:
                    continue
                starts = features(episode, sample, None)
                out.writerow([episode.profile, episode.number, sample.phase, *sample.start, *sample.found,
                              sample.first, sample.end, *episode.axes, starts['x']['S'], starts['y']['S'],
                              *sample.size, *(sample.span or ('', ''))])
    with (folder / 'reports.csv').open('w', newline='') as stream:
        out = csv.writer(stream)
        out.writerow(['profile', 'episode', 'index', 't_s', 'dx', 'dy', 'period_s', 'home'])
        for episode in episodes:
            origin = episode.reports[0].t
            for index, r in enumerate(episode.reports):
                out.writerow([episode.profile, episode.number, index, round(r.t - origin, 4), r.dx, r.dy,
                              r.period, int(r.home)])


# ---------------------------------------------------------------- synthetic timelines with a known truth

@dataclass
class Truth:
    """An iOS-like pointer for tests and demos. It is an assumption, not a measurement of iOS."""
    span: tuple[float, float] = (460.0, 1000.0)   # units across the screen at steady standard speed
    rest_gain: float = 0.55                        # a report from rest moves this share of a steady one
    tau: float = 0.16                              # seconds
    noise: float = 0.002                           # pointer detection error, screen fractions (one sigma)

    def gain(self, speed: float, axis: int) -> float:
        share = self.rest_gain + (1 - self.rest_gain) * speed / STANDARD_SPEED
        return share / self.span[axis]


class _Writer:
    """Rows in the shape InputTimelines writes: one row per command, like an agent task, and per observation."""

    def __init__(self):
        self.rows, self.command_id = [], 0

    def command(self, t, name, args=None, link=1, duration=0.0):
        self.command_id += 1
        meta = {'command_id': self.command_id, 'command': name, 'source': 'foreground', 'link_generation': link}
        arguments = {} if args is None else {'args': list(args)}  # Ode puts them on command_enqueue only
        self.rows.append({'path': 'device/foreground', 'events': [
            {'event': 'command_enqueue', 'mono_s': t, **meta, **arguments},
            {'event': 'command_write_done', 'mono_s': t + 0.002, **meta},
            {'event': 'command_finish', 'mono_s': t + 0.004 + duration, **meta, 'outcome': 'ok'},
            {'event': 'finish', 'mono_s': t + 0.005 + duration, 'status': 'ok'}]})

    def observe(self, t, **fields):
        self.rows.append({'path': 'phone/pointer', 'events': [
            {'event': 'pointer_observed', 'mono_s': t, **fields},
            {'event': 'finish', 'mono_s': t, 'status': 'ok'}]})


def synthesize(seed: int = 7, episodes: int = 12, aims: int = 6, truth: Truth | None = None,
               size=(1640, 2360), axes=(1, 1)) -> list[dict]:
    """A timeline of calibration and aim episodes on a simulated pointer. Returns rows, oldest first."""
    rng, truth, out = random.Random(seed), truth or Truth(), _Writer()
    t, state, position, last = 100.0, 0.0, [0.0, 0.0], None

    def run(dx, dy, pace=STEP_MS):
        """Send one move: the simulated pointer moves report by report; returns the command duration."""
        nonlocal t, state, last
        period = pace / 1000
        steps = motion_steps(dx * axes[0], dy * axes[1], STEP)
        start = max(t + 0.002, (last or 0) + period)
        idle = 0.0 if last is None else max(0.0, start - last - period)
        state *= math.exp(-idle / truth.tau)
        for i, (wx, wy) in enumerate(steps):
            speed = math.hypot(wx, wy) * 0.040 / period
            state = speed + (state - speed) * math.exp(-period / truth.tau)
            for index, wire in ((0, wx), (1, wy)):
                position[index] = min(1.0, max(0.0, position[index] + wire * axes[index] * truth.gain(state, index)))
            last = start + i * period
        out.command(t, 'move', (dx * axes[0], dy * axes[1]), duration=len(steps) * period)
        t += 0.004 + len(steps) * period

    def find(phase, **fields):
        nonlocal t
        seen = [v + rng.gauss(0, truth.noise) for v in position]
        t += rng.uniform(0.25, 0.9)   # the mirror settles
        run(12, 0)
        t += rng.uniform(0.2, 0.6)    # the change shows
        run(-12, 0)
        observed = seen if all(EDGE < v < 1 - EDGE for v in seen) else None
        out.observe(t, phase=phase, found=observed, device='ipad', orientation='portrait', width=size[0],
                    height=size[1], span=list(truth.span), axes=list(axes), anchor=0, pace_ms=STEP_MS,
                    link_generation=1, **fields)
        t += rng.uniform(0.05, 0.3)
        return observed

    for _ in range(episodes):
        out.command(t, 'home', None if axes == (1, 1) else (axes[0], axes[1]), duration=HOME_REPORTS * STEP_MS / 1000)
        last = t + 0.002 + (HOME_REPORTS - 1) * STEP_MS / 1000   # the firmware's last home report
        t = last + STEP_MS / 1000 + 0.01
        position[:], state = [0.0, 0.0], HOME_DELTA * math.sqrt(2)
        for units in (150, 350):
            t += rng.uniform(0.02, 0.4)
            done = (150 if units == 350 else 0)
            run(units - done, units - done)
            find('calibration', units=units, direction=1)
        for _ in range(aims):
            target = (rng.uniform(0.1, 0.9), rng.uniform(0.1, 0.9))
            current = list(position)
            for attempt in range(2):
                dx = round((target[0] - current[0]) * truth.span[0])
                dy = round((target[1] - current[1]) * truth.span[1])
                t += rng.choice((0.03, 0.06, 0.3, 0.8))
                if abs(dx) > 200 and rng.random() < 0.5:   # sometimes in chunks, close together
                    run(dx // 2, dy // 2)
                    t += 0.03
                    run(dx - dx // 2, dy - dy // 2)
                else:
                    run(dx, dy)
                current = find('aim', target=list(target), attempt=attempt) or current
    return out.rows


def write_rows(rows: list[dict], traces: Path) -> None:
    traces.mkdir(parents=True, exist_ok=True)
    with (traces / 'input-timelines.jsonl').open('w') as stream:
        for row in rows:
            stream.write(json.dumps(row, separators=(',', ':')) + '\n')


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n', 1)[0])
    sub = parser.add_subparsers(dest='command', required=True)
    real = sub.add_parser('report', help='fit the recorded timelines')
    default = Path(os.environ.get('HIDAGENT_DATA', Path.home() / '.hidagent')) / 'traces'
    real.add_argument('--traces', type=Path, default=default)
    real.add_argument('--json', type=Path, help='also write the report here')
    real.add_argument('--csv-dir', type=Path, help='write samples.csv and reports.csv for fit_pointer.m')
    demo = sub.add_parser('demo', help='the same report on a synthetic pointer with a known truth')
    demo.add_argument('--seed', type=int, default=7)
    demo.add_argument('--csv-dir', type=Path, help='write its samples.csv and reports.csv for fit_pointer.m')
    demo.add_argument('--json', type=Path, help='also write the report here')
    args = parser.parse_args(argv)
    if args.command == 'demo':
        truth = Truth()
        episodes, skipped = build_episodes(_items(_events_from(synthesize(args.seed, truth=truth))))
        result = {'truth': {'span': truth.span, 'rest_gain': truth.rest_gain, 'tau_s': truth.tau,
                            'noise': truth.noise, 'note': 'assumed, not measured on iOS'},
                  **report(episodes, skipped)}
    else:
        episodes, skipped = load_samples(args.traces)
        result = report(episodes, skipped)
    if args.csv_dir:
        write_csv(episodes, args.csv_dir)
    text = json.dumps(result, indent=2)
    print(text)
    if args.json:
        args.json.write_text(text + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
