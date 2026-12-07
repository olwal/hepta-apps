"""Turn discrete pulses into a continuous stream of frames.

Data apps produce events ("light position 2 at 65 % for 1.5 s"); the board (and any
screen preview) wants a frame many times a second. The Player sits in between:

- one pulse plays at a time, matching the board's one-coil-at-a-time rule;
- each pulse has a short rise, a hold, and a fade (`envelope`);
- pulses that arrive while another plays wait in a queue, and a long queue
  plays faster, so a burst of events never falls minutes behind;
- a pulse with `hold_s` stays on after its `duration_s` until the next pulse
  arrives (it then switches at once) or until `hold_s` has passed (then it fades).
  Playback uses this so each event stays visible until the next one.

`frame(now)` is pure given the queue state, so a renderer and a network sender can
call it at whatever rate they like with the same monotonic clock.
"""

from collections import deque
from dataclasses import dataclass, field
from typing import Any

from hepta_common.frame import NUM_POSITIONS, Frame

ATTACK_S = 0.08
RELEASE_S = 0.35
MIN_DURATION_S = 0.3


@dataclass
class Pulse:
    position: int
    level: int  # peak, percent
    duration_s: float  # rise + hold + fade; with hold_s, the least time it shows
    tag: Any = None  # whatever the app wants back (e.g. the quake), see Player.current
    start: float | None = field(default=None, compare=False)
    hold_s: float | None = None  # stay on until the next pulse, at most this long

    @property
    def length_s(self) -> float:
        """How long it plays if nothing replaces it."""
        return self.duration_s if self.hold_s is None else max(self.hold_s, self.duration_s)


def envelope(t: float, duration: float) -> float:
    """0..1 at time t into a pulse lasting `duration`: linear rise, hold, linear fade."""
    if t < 0 or t >= duration:
        return 0.0
    attack = min(ATTACK_S, duration / 4)
    release = min(RELEASE_S, duration / 3)
    if t < attack:
        return t / attack
    if t > duration - release:
        return (duration - t) / release
    return 1.0


class Player:
    def __init__(self, speedup_per_queued: float = 0.5):
        self.queue: deque[Pulse] = deque()
        self.current: Pulse | None = None
        self.speedup = speedup_per_queued

    def add(self, pulse: Pulse) -> None:
        self.queue.append(pulse)

    def _advance(self, now: float) -> None:
        cur = self.current
        if cur is not None and cur.start is not None:
            t = now - cur.start
            if t >= cur.length_s or (self.queue and t >= cur.duration_s):
                self.current = cur = None
        if cur is None and self.queue:
            cur = self.queue.popleft()
            # Shorten a pulse when others are waiting behind it.
            cur.duration_s = max(MIN_DURATION_S, cur.duration_s / (1 + self.speedup * len(self.queue)))
            cur.start = now
            self.current = cur

    def frame(self, now: float) -> Frame:
        """Levels in percent (ints) at monotonic time `now`."""
        self._advance(now)
        levels = [0] * NUM_POSITIONS
        cur = self.current
        if cur is not None and cur.start is not None:
            levels[cur.position] = round(cur.level * envelope(now - cur.start, cur.length_s))
        return tuple(levels)  # type: ignore[return-value]
