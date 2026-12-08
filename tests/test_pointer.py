"""W1 pointer model: rebuilding HID reports, episodes and fits from input timelines. Offline, synthetic data."""
import csv
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from gui_world_model import pointer as pm

FIXTURE = Path(__file__).with_name('fixtures') / 'ode-timeline.jsonl'
MATLAB = Path(__file__).resolve().parents[1] / 'matlab'


@pytest.mark.parametrize('dx,dy,step,expected', [
    (25, 0, 10, [(8, 0), (9, 0), (8, 0)]),
    (30, 40, 10, [(6, 8)] * 5),
    (-5, 0, 2, [(-2, 0), (-1, 0), (-2, 0)]),  # halves round away from zero, like C lround
    (0, 0, 10, []),
])
def test_reports_follow_the_firmware_motion_steps(dx, dy, step, expected):
    assert pm.motion_steps(dx, dy, step) == expected


def test_reports_always_add_up_to_the_command():
    for dx, dy in [(457, -13), (-1, 999), (123, 77), (-350, -350)]:
        steps = pm.motion_steps(dx, dy, 10)
        assert (sum(s[0] for s in steps), sum(s[1] for s in steps)) == (dx, dy)
        assert all(abs(x) <= 10 and abs(y) <= 10 for x, y in steps)


def fitted(rows):
    episodes, skipped = pm.build_episodes(pm._items(pm._events_from(rows)))
    return episodes, skipped, pm.report(episodes, skipped)


@pytest.mark.parametrize('axes', [(1, 1), (-1, -1)])
def test_the_dynamic_model_recovers_a_known_warm_up(axes):
    truth = pm.Truth()
    episodes, skipped, result = fitted(pm.synthesize(seed=3, truth=truth, axes=axes))
    (profile,) = result['profiles'].values()
    assert profile['episodes'] == 12 and not any(skipped.values())
    dynamic = profile['fit_on_all']['dynamic']
    assert dynamic['tau_s'] == truth.tau
    for axis, span in zip('xy', truth.span, strict=True):
        assert abs(dynamic[axis]['units_across_screen_at_speed'] - span) / span < 0.01
        assert abs(dynamic[axis]['gain_at_rest_vs_speed'] - truth.rest_gain) < 0.03
    held = profile['held_out']
    assert held['dynamic']['median_px'] < 0.5 * held['linear']['median_px']
    assert held['dynamic']['median_px'] < 0.5 * held['span']['median_px']
    assert held['affine']['median_px'] <= held['linear']['median_px']


def test_a_timeline_written_by_ode_parses_into_episodes(tmp_path):
    """The fixture is Ode's real Device and Phone calibration output (tests/fixtures/make_ode_fixture.py)."""
    shutil.copy(FIXTURE, tmp_path / 'input-timelines.jsonl')
    episodes, skipped = pm.load_samples(tmp_path)
    assert not any(skipped.values())
    assert [len(e.samples) for e in episodes] == [2, 2, 2, 2] + [1] * 9  # three stop runs, then stops and grid
    grid = [e.samples[0] for e in episodes[4:]]
    assert all(sample.start == (0.0, 0.0) for sample in grid)  # each grid point starts from home
    assert sorted({sample.found[0] for sample in grid}) == [0.15, 0.5, 0.85]
    first, second = episodes[0].samples
    assert first.start == (0.0, 0.0) and first.found == (0.32609, 0.15)
    assert first.first == pm.HOME_REPORTS  # home reports set the speed state, not the position
    assert first.end - first.first == len(pm.motion_steps(150, 150, 10))  # the wiggle is left out
    assert second.start == first.found and second.first == first.end  # the next slice carries the wiggle
    units = pm.features(episodes[0], second, None)
    assert (units['x']['U'], units['y']['U']) == (200, 200)
    linear = pm.report(episodes)['profiles']['ipad-portrait-1640x2360']['fit_on_all']['linear']
    assert (linear['x']['units_across_screen'], linear['y']['units_across_screen']) == (460.0, 1000.0)


def rows_with(*commands, observe=True):
    writer = pm._Writer()
    t = 10.0
    for name, args, outcome in commands:
        writer.command(t, name, args)
        writer.rows[-1]['events'][2]['outcome'] = outcome
        t += 1
    if observe:
        writer.observe(t, phase='aim', found=[0.5, 0.5], device='ipad', orientation='portrait', width=10,
                       height=10, span=[100, 100], axes=[1, 1], anchor=0)
    return writer.rows


@pytest.mark.parametrize('commands,reason', [
    ([('home', None, 'ok'), ('move', (40, 40), 'failed')], 'uncertain'),
    ([('home', None, 'failed'), ('move', (40, 40), 'ok')], 'uncertain'),
    ([('home', None, 'ok'), ('move', None, 'ok')], 'no_args'),  # a timeline from before arguments were recorded
])
def test_an_unknown_move_ends_the_episode(commands, reason):
    episodes, skipped, _ = fitted(rows_with(*commands))
    assert episodes == [] and skipped[reason] == 1 and skipped['outside_episode'] == 1


def test_a_sighting_ode_rejected_is_left_out():
    rows = rows_with(('home', None, 'ok'), ('move', (40, 40), 'ok'))
    rows[-1]['events'][0]['rejected'] = True
    episodes, skipped = pm.build_episodes(pm._items(pm._events_from(rows)))
    assert episodes == [] and skipped['rejected'] == 1


def test_a_row_that_dropped_events_ends_the_episode():
    rows = rows_with(('home', None, 'ok'), ('move', (40, 40), 'ok'))
    rows[1]['dropped_events'] = 3
    episodes, skipped = pm.build_episodes(pm._items(pm._events_from(rows)))
    assert episodes == [] and skipped['timeline_gap'] == 1


def test_a_new_board_link_ends_the_episode():
    rows = rows_with(('home', None, 'ok'))
    later = rows_with(('move', (40, 40), 'ok'))
    for event in later[0]['events']:
        event['link_generation'], event['mono_s'] = 2, event['mono_s'] + 5
    later[1]['events'][0]['mono_s'] += 5
    episodes, skipped, _ = fitted(rows[:1] + later)
    assert episodes == [] and skipped['outside_episode'] == 1


def test_csv_export_and_cli(tmp_path, capsys):
    pm.write_rows(pm.synthesize(seed=5, episodes=3, aims=2), tmp_path / 'traces')
    assert pm.main(['report', '--traces', str(tmp_path / 'traces'), '--csv-dir', str(tmp_path / 'csv'),
                    '--json', str(tmp_path / 'report.json')]) == 0
    result = json.loads((tmp_path / 'report.json').read_text())
    (profile,) = result['profiles'].values()
    with (tmp_path / 'csv/samples.csv').open() as stream:
        samples = list(csv.DictReader(stream))
    with (tmp_path / 'csv/reports.csv').open() as stream:
        reports = list(csv.DictReader(stream))
    assert len(samples) == profile['samples'] == 3 * (2 + 2 * 2)
    assert int(samples[0]['first']) == pm.HOME_REPORTS and reports[0]['home'] == '1'
    assert json.loads(capsys.readouterr().out) == result
    assert pm.main(['demo', '--seed', '1']) == 0


@pytest.mark.skipif(shutil.which('octave') is None, reason='GNU Octave is not installed')
def test_the_matlab_script_matches_python(tmp_path):
    """matlab/fit_pointer.m, run in Octave, gives the same held-out errors as the Python report."""
    pm.write_csv(pm.build_episodes(pm._items(pm._events_from(pm.synthesize(seed=7))))[0], tmp_path)
    expected = pm.main(['demo', '--seed', '7', '--json', str(tmp_path / 'report.json')])
    assert expected == 0
    held = next(iter(json.loads((tmp_path / 'report.json').read_text())['profiles'].values()))['held_out']
    script = f"r = fit_pointer('{tmp_path}'); printf('%.2f ', r(1).median_px, r(1).p90_px);"
    out = subprocess.run(['octave', '--no-gui', '--quiet', '--eval', script], cwd=MATLAB, capture_output=True,
                         text=True, timeout=600, check=True).stdout
    numbers = [float(v) for v in out.strip().splitlines()[-1].split()]
    models = ('span', 'linear', 'affine', 'dynamic')
    assert numbers == [held[m]['median_px'] for m in models] + [held[m]['p90_px'] for m in models]


def test_a_detection_that_contradicts_the_profile_is_left_out():
    """A sighting that sits still, moves against the command or moves at a far-off gain is not the pointer."""
    episodes = pm.build_episodes(pm._items(pm._events_from(pm.synthesize(seed=7))))[0]
    pairs = [(e, s) for e in episodes for s in e.samples]
    assert pm.inconsistent(pairs) == set()
    moving = [s for _, s in pairs if abs(pm._units_across(*next(p for p in pairs if p[1] is s))[0][0]) >= 200]
    stuck, backwards, far = moving[:3]
    stuck.found = stuck.start
    backwards.found = (2 * backwards.start[0] - backwards.found[0], backwards.found[1])
    far.found = (far.start[0] + (far.found[0] - far.start[0]) * 5, far.found[1])
    assert pm.inconsistent(pairs) == {id(stuck), id(backwards), id(far)}
    entry = next(iter(pm.report(episodes)['profiles'].values()))
    assert entry['inconsistent'] == 3 and entry['samples'] == len(pairs) - 3
