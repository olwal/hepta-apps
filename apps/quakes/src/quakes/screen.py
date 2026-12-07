"""On-screen hepta: the seven magnets as ferrofluid blobs, driven by live earthquakes.

    uv run quakes-screen                          # replay the past day in 60 s, then live
    uv run quakes-screen --min-mag 4.5 --replay week --replay-seconds 180

Keys: 0-6 fire a test pulse at that position, Esc/Q quits.

The blobs show exactly the frames the board would get (hepta_common.Player), with a
little lag added to look like fluid rather than a meter.
"""

import argparse
import math
import queue
import threading
import time

import pygame
import pygame.gfxdraw

from hepta_common import Player, Pulse, format_frame, format_header

from quakes import source, usgs
from quakes.cli import add_feed_args, ago
from quakes.mapping import GROUPS, LABELS, position_for_plate
from quakes.plates import all_plates

W, H = 1280, 760
FPS = 60

PAPER = (236, 232, 224)
INK = (30, 30, 34)
FAINT = (150, 146, 138)
COPPER = (184, 115, 51)
FLUID = (16, 16, 20)
GROUP_COLORS = (
    (66, 110, 170),  # EU
    (200, 90, 60),  # NA
    (205, 150, 40),  # SA
    (110, 140, 165),  # AN
    (80, 150, 100),  # AU
    (150, 95, 150),  # AF
    (40, 140, 150),  # PA
)

HEX_C = (400, 395)
HEX_R = 215
COIL_R = 66
BLOB_R = 26
SPIKES = 17
SPIKE_LEN = 44

MAP = pygame.Rect(820, 40, 420, 210)
MAP_CENTRE_LON = 150  # Pacific-centred, like the hexagon; the seam falls in the Atlantic
RECENT_MAX = 300
REPLAY_MIN_S = 0.5  # playback: least time a quake shows ...
REPLAY_HOLD_S = 8.0  # ... and the longest it stays on waiting for the next (board thermal cap is 10 s)
DOT_FADE_S = 6 * 3600  # live dots fade over 6 h; replayed ones keep their age-in-replay look


def mix(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def magnet_xy(pos: int) -> tuple[float, float]:
    """Flat-top hexagon, positions 0-5 clockwise from the top-left, 6 the centre."""
    if pos == 6:
        return HEX_C
    a = math.radians(240 + 60 * pos)  # screen y points down, so increasing angle is clockwise
    return HEX_C[0] + HEX_R * math.cos(a), HEX_C[1] + HEX_R * math.sin(a)


def lonlat_xy(lon: float, lat: float) -> tuple[float, float]:
    x = (lon - MAP_CENTRE_LON + 180) % 360  # 0..360, wrapped
    return MAP.x + x / 360 * MAP.w, MAP.y + (90 - lat) / 180 * MAP.h


def render_map() -> pygame.Surface:
    """Plates filled with their group's colour, drawn once.

    Polygons are drawn unwrapped twice, 360 degrees apart, and the surface clips them:
    that splits plates on the seam without having to cut polygons.
    """
    surf = pygame.Surface(MAP.size)
    surf.fill(mix(PAPER, (255, 255, 255), 0.4))
    sx, sy = MAP.w / 360, MAP.h / 180
    for outline in (False, True):  # all fills first, so no fill covers a neighbour's edge
        for plate in all_plates():
            color = GROUP_COLORS[position_for_plate(plate.code)]
            for shift in (0, 360):
                pts = [((lo - MAP_CENTRE_LON + 180 + shift) * sx, (90 - la) * sy) for lo, la in plate.rings[0]]
                if outline:
                    ring = plate.rings[0]
                    for i in range(len(ring)):
                        (lo1, _), (lo2, _) = ring[i - 1], ring[i]
                        if abs(lo1) >= 179.99 and abs(lo2) >= 179.99:
                            continue  # the dataset's cut along the antimeridian, not a real boundary
                        pygame.draw.aaline(surf, mix(PAPER, color, 0.65), pts[i - 1], pts[i])
                else:
                    pygame.draw.polygon(surf, mix(PAPER, color, 0.25), pts)
    return surf


class Blob:
    """One magnet's fluid: follows its level with a short lag, rises faster than it falls."""

    def __init__(self, pos: int):
        self.pos = pos
        self.level = 0.0  # 0..1, smoothed

    def update(self, target: float, dt: float) -> None:
        tau = 0.10 if target > self.level else 0.30
        self.level += (target - self.level) * (1 - math.exp(-dt / tau))

    def draw(self, surf: pygame.Surface, t: float, fonts) -> None:
        x, y = magnet_xy(self.pos)
        color = GROUP_COLORS[self.pos]
        lv = self.level

        # coil
        pygame.draw.circle(surf, mix(PAPER, color, 0.10 + 0.25 * lv), (x, y), COIL_R)
        pygame.draw.aacircle(surf, mix(COPPER, (255, 200, 140), lv * 0.6), (x, y), COIL_R, 5)

        # fluid: a disc that grows spikes; below ~30 % the real fluid barely moves, so
        # spikes only start above that, and the base only swells a little
        spike = max(0.0, (lv - 0.25) / 0.75)
        base = BLOB_R * (1 + 0.15 * lv)
        n = 180
        pts = []
        for i in range(n):
            a = 2 * math.pi * i / n
            phase = (SPIKES * a / (2 * math.pi) + 0.05 * math.sin(t * 0.7)) % 1.0
            ridge = max(0.0, 1 - abs(phase - 0.5) * 3.2) ** 1.4  # pointed cones, flat between
            wobble = 1 + 0.08 * math.sin(t * 9 + a * 5) * spike
            r = base + SPIKE_LEN * spike * ridge * wobble
            pts.append((x + r * math.cos(a), y + r * math.sin(a)))
        pygame.draw.polygon(surf, FLUID, pts)
        pygame.gfxdraw.aapolygon(surf, pts, FLUID)
        pygame.draw.aacircle(surf, (90, 90, 100), (x - base * 0.35, y - base * 0.4), max(2, base * 0.18))

        # labels
        label, name, _ = GROUPS[self.pos]
        ty = y + COIL_R + 8
        txt = fonts["small"].render(f"{self.pos}  {name}", True, mix(FAINT, color, 0.7))
        surf.blit(txt, txt.get_rect(midtop=(x, ty)))
        if lv > 0.03:
            pct = fonts["mono"].render(f"{round(lv * 100)}%", True, INK)
            surf.blit(pct, pct.get_rect(midtop=(x, ty + 18)))


class Ripple:
    def __init__(self, pos: int, strength: float, t0: float):
        self.pos, self.strength, self.t0 = pos, strength, t0

    def draw(self, surf: pygame.Surface, t: float) -> bool:
        age = t - self.t0
        if age > 1.2:
            return False
        x, y = magnet_xy(self.pos)
        k = age / 1.2
        r = COIL_R + (1 - (1 - k) ** 3) * 70 * (0.4 + self.strength)  # ease out
        fade = (1 - k) ** 1.5
        pygame.draw.aacircle(surf, mix(PAPER, GROUP_COLORS[self.pos], fade), (x, y), r, 2)
        return True


def run_source(args, events: queue.Queue) -> None:
    try:
        for item in source.stream(args.min_mag, args.replay, args.replay_seconds, args.poll,
                                  status=lambda s: events.put(("status", s))):
            events.put(("item", item))
    except Exception as e:  # noqa: BLE001 -- show anything on screen rather than die silently
        events.put(("status", f"source stopped: {e}"))


def text(surf, font, s, xy, color=INK, anchor="topleft"):
    img = font.render(s, True, color)
    surf.blit(img, img.get_rect(**{anchor: xy}))
    return img.get_height()


def ellipsize(font, s: str, width: int) -> str:
    if font.size(s)[0] <= width:
        return s
    while s and font.size(s + "…")[0] > width:
        s = s[:-1]
    return s + "…"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="quakes-screen", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_feed_args(ap)
    # dev aid: save the window to a PNG after N seconds and exit
    ap.add_argument("--screenshot", nargs=2, metavar=("SECONDS", "FILE"), help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    pygame.init()
    screen = pygame.display.set_mode((W, H), pygame.SCALED | pygame.RESIZABLE)
    pygame.display.set_caption("hepta · quakes")
    clock = pygame.time.Clock()
    fonts = {
        "big": pygame.font.SysFont("segoeui,helvetica,arial", 44, bold=True),
        "mid": pygame.font.SysFont("segoeui,helvetica,arial", 20),
        "small": pygame.font.SysFont("segoeui,helvetica,arial", 15),
        "mono": pygame.font.SysFont("consolas,menlo,dejavusansmono,monospace", 16),
    }
    world = render_map()

    events: queue.Queue = queue.Queue()
    threading.Thread(target=run_source, args=(args, events), daemon=True).start()

    player = Player()
    blobs = [Blob(p) for p in range(7)]
    ripples: list[Ripple] = []
    recent: list[source.Item] = []
    status = "fetching USGS feed…"
    floor = usgs.FEED_FLOOR[args.min_mag]
    playing = None
    t_prev = t_start = time.monotonic()

    running = True
    while running:
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT or (ev.type == pygame.KEYDOWN and ev.key in (pygame.K_ESCAPE, pygame.K_q)):
                running = False
            elif ev.type == pygame.KEYDOWN and pygame.K_0 <= ev.key <= pygame.K_6:
                player.add(Pulse(ev.key - pygame.K_0, 80, 1.5, tag="test"))

        while not events.empty():
            kind, payload = events.get_nowait()
            if kind == "status":
                status = payload
            else:
                a = payload.assignment
                if payload.replayed:  # playback: each quake stays until the next one
                    player.add(Pulse(a.position, a.level, REPLAY_MIN_S, tag=payload, hold_s=REPLAY_HOLD_S))
                else:
                    player.add(Pulse(a.position, a.level, a.duration_s, tag=payload))
                recent.append(payload)
                del recent[:-RECENT_MAX]

        now = time.monotonic()
        dt, t_prev = now - t_prev, now
        frame = player.frame(now)

        cur = player.current
        if cur is not None and cur is not playing:
            ripples.append(Ripple(cur.position, cur.level / 100, now))
        playing = cur

        # ---- draw
        screen.fill(PAPER)
        # faint hexagon outline joining the ring
        ring = [magnet_xy(p) for p in range(6)]
        pygame.draw.lines(screen, mix(PAPER, FAINT, 0.35), True, ring, 1)
        for p in range(6):
            pygame.draw.line(screen, mix(PAPER, FAINT, 0.2), HEX_C, ring[p], 1)
        ripples = [r for r in ripples if r.draw(screen, now)]
        for b, lv in zip(blobs, frame):
            b.update(lv / 100, dt)
            b.draw(screen, now, fonts)

        text(screen, fonts["mid"], "hepta · live earthquakes", (40, 30))
        text(screen, fonts["small"], f"USGS M{args.min_mag}+  ·  M{floor:g} → 30 %, M7+ → 100 %  ·  keys 0-6 test, Esc quits",
             (40, 58), FAINT)

        # map with recent quakes
        screen.blit(world, MAP)
        pygame.draw.rect(screen, mix(PAPER, FAINT, 0.5), MAP, 1)
        wall = time.time()
        for it in recent:
            q = it.quake
            age = max(0.0, wall - q.time.timestamp())
            fade = 0.45 if it.replayed else max(0.3, 1 - age / DOT_FADE_S)
            x, y = lonlat_xy(q.lon, q.lat)
            r = max(1.5, (q.mag - floor + 1) * 1.6)
            pygame.draw.aacircle(screen, mix(PAPER, INK, fade), (x, y), r)
        if cur is not None and isinstance(cur.tag, source.Item):
            q = cur.tag.quake
            x, y = lonlat_xy(q.lon, q.lat)
            pulse_r = 6 + 6 * (0.5 + 0.5 * math.sin(now * 8))
            pygame.draw.aacircle(screen, GROUP_COLORS[cur.position], (x, y), pulse_r, 2)

        # current quake card
        y = MAP.bottom + 22
        if cur is not None and isinstance(cur.tag, source.Item):
            q, a = cur.tag.quake, cur.tag.assignment
            color = GROUP_COLORS[a.position]
            text(screen, fonts["big"], f"M{q.mag:.1f}", (MAP.x, y), color)
            text(screen, fonts["mid"], ellipsize(fonts["mid"], q.place, MAP.w - 110), (MAP.x + 110, y + 4))
            text(screen, fonts["small"],
                 f"{q.time:%Y-%m-%d %H:%M}Z · {ago(q.time)} · {q.depth_km:.0f} km deep"
                 + ("  · TSUNAMI" if q.tsunami else ""), (MAP.x + 110, y + 32), FAINT)
            y += 60
            text(screen, fonts["small"], f"{a.plate_name} plate ({a.plate_code}) → position {a.position}, "
                 f"{GROUPS[a.position][1]}  ·  {a.level} % for {cur.duration_s:.1f} s", (MAP.x, y), INK)
        elif cur is not None:
            text(screen, fonts["mid"], f"test pulse → position {cur.position}", (MAP.x, y + 10))
        else:
            text(screen, fonts["mid"], "waiting for the next quake…", (MAP.x, y + 10), FAINT)

        # the frame the board would get
        y = MAP.bottom + 112
        text(screen, fonts["mono"], format_header(LABELS), (MAP.x, y), FAINT)
        text(screen, fonts["mono"], format_frame(frame), (MAP.x, y + 20), INK)
        if player.queue:
            text(screen, fonts["small"], f"+{len(player.queue)} queued", (MAP.right, y + 20), FAINT, "topright")

        # log
        y = MAP.bottom + 170
        text(screen, fonts["small"], "recent", (MAP.x, y), FAINT)
        y += 22
        for it in reversed(recent[-14:]):
            q, a = it.quake, it.assignment
            pygame.draw.circle(screen, GROUP_COLORS[a.position], (MAP.x + 6, y + 9), 5)
            line = f"{q.time:%d %H:%M}  M{q.mag:<4.1f} {LABELS[a.position]}  {q.place}"
            text(screen, fonts["mono"], ellipsize(fonts["mono"], line, MAP.w - 20), (MAP.x + 18, y),
                 FAINT if it.replayed else INK)
            y += 20

        text(screen, fonts["small"], status, (40, H - 30), FAINT)
        pygame.display.flip()
        if args.screenshot and now - t_start >= float(args.screenshot[0]):
            pygame.image.save(screen, args.screenshot[1])
            running = False
        clock.tick(FPS)

    pygame.quit()


if __name__ == "__main__":
    main()
