"""Regenerate tests/fixtures/ode-timeline.jsonl with Ode's own code, so the fixture is the real row format.

    PYTHONPATH=/path/to/ode-muse-body/server python tests/fixtures/make_ode_fixture.py

Ode's real `Device` (with a fake board transport: nothing is sent anywhere) and Ode's real `Phone` calibration
write the input timeline: three runs of the two calibration stops, then one whole calibration (stops and grid).
Only the pointer finder is replaced: it wiggles the pointer through `Phone` like the real one and reports where a
simulated linear pointer is. Every number is synthetic; no device, no screen.
"""
import asyncio
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

from hidagent.device import Device, InputTimelines
from hidagent.phone import NUDGE, Phone

SPAN = (460, 1000)            # simulated units across the screen
SIZE = {'device': 'ipad', 'orientation': 'portrait', 'width': 1640, 'height': 2360, 'calibration_key': 'ipad-portrait'}
EPISODES = 3


class Pointer:
    """A linear pointer: it reads each line Ode writes to the board and moves accordingly."""

    def __init__(self):
        self.position = [0.0, 0.0]

    def apply(self, line):
        name, *args = line.split()
        if name == 'home':
            self.position = [0.0, 0.0]
        elif name == 'move':
            for axis in (0, 1):
                self.position[axis] = min(1.0, max(0.0, self.position[axis] + int(args[axis]) / SPAN[axis]))


class Writer:
    def __init__(self, pointer):
        self.pointer = pointer

    def is_closing(self): return False
    def write(self, data): self.pointer.apply(data.decode().strip())
    async def drain(self): pass
    def close(self): pass


class Reader:
    async def readline(self): return b'ok\n'


async def calibrate(phone, pointer):
    async def find_pointer(known_span=False):
        seen = tuple(round(v, 5) for v in pointer.position)
        await phone._send_pointer_probe(f'move {NUDGE} 0')
        await phone._send(f'move -{NUDGE} 0')
        return seen
    phone._find_pointer = find_pointer
    phone.target_info = lambda: dict(SIZE)
    for _ in range(EPISODES):
        await phone._measure_stops()
    assert await phone.start_calibration()


def main(out: Path) -> None:
    with tempfile.TemporaryDirectory() as folder:
        traces = Path(folder) / 'traces'
        pointer = Pointer()
        device = Device()
        device._writer, device._reader = Writer(pointer), Reader()
        device.diagnostics = InputTimelines(traces)
        phone = Phone(device, Path(folder) / 'calibration.json', screen=SimpleNamespace(live=True))
        phone.span = {'w': SPAN[0], 'h': SPAN[1]}
        asyncio.run(calibrate(phone, pointer))
        out.write_text((traces / 'input-timelines.jsonl').read_text())
    print(f'wrote {out}')


if __name__ == '__main__':
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name('ode-timeline.jsonl'))
