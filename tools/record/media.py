"""Turn takes into the READMEs' media: page | board side by side, a GIF, a still.

    uv run media.py                  all takes in takes/
    uv run media.py hello --no-copy  just out/, don't touch apps/*/docs/media

For each take:
1. Sync. The camera's frames carry wall-clock timestamps. The page video's start is
   found from the sync flash rec.py puts on the page (all magenta for 0.3 s): its first
   frame, against the logged time of the flash.
2. Compose: page on the left, the camera (straightened, cropped to the disc) on the right,
   30 fps, H.264. quakes: 1440x1080 page + 1080 square. hello: 1200x720 page + 720 square.
3. A short GIF (shown inline on GitHub, linking to the MP4) and a JPEG still.
4. Copy to apps/<app>/docs/media/.

The camera crop (CAM) fits the board's position in the current camera set-up; after
moving the camera, check a frame (out/<take>.jpg) and adjust it.
"""

import argparse
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np

HERE = Path(__file__).parent
REPO = HERE.parents[1]
TAKES, OUT = HERE / "takes", HERE / "out"

# the board leans ~2.65 degrees in the camera picture; the disc's magnets in 1000 px
CAM = "rotate=2.65*PI/180:fillcolor=black,crop=1000:1000:450:40,scale={s}:{s}:flags=lanczos"
CAM_CENTRE = "200:200:845:445"  # the centre magnet in the raw 1920x1080 picture
PAGE_LEAD = 0.2  # page video t=0 relative to the "page" mark, if a take has no flash

# take -> (app, file name, page filter, camera size, GIF from/length in s, still at s)
SPECS = {
    "q_light": ("quakes", "quakes-light", "scale=-2:1080:flags=lanczos", 1080, None, 12),
    "q_dark": ("quakes", "quakes-dark", "scale=-2:1080:flags=lanczos", 1080, (4, 9), 12),
    "hello": ("hello", "hello", "crop=1200:720:0:0", 720, (11, 8), 18),
    "hello_csv": ("hello", "hello-csv", "crop=1200:720:0:0", 720, (3, 8), 12),
}


def probe(path, entries):
    return subprocess.run(["ffprobe", "-v", "error", "-show_entries", entries, "-of", "csv=p=0", str(path)],
                          capture_output=True, text=True).stdout.strip()


def frames(path, start, dur, crop=None, w=160):
    """Grey frames as an array (n, h, w)."""
    if crop:
        cw, ch = map(int, crop.split(":")[:2])
    else:
        cw, ch = map(int, probe(path, "stream=width,height").split(",")[:2])
    h = round(ch * w / cw / 2) * 2
    vf = (f"crop={crop}," if crop else "") + f"scale={w}:{h},format=gray"
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-i", str(path), "-t", f"{dur:.3f}",
                          "-vf", vf, "-fps_mode", "passthrough", "-f", "rawvideo", "-"], capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w).astype(np.int16)


def onset(fr, thresh):
    """Index of the first frame that differs from the first by more than thresh, or -1."""
    d = np.abs(fr - fr[0]).mean(axis=(1, 2))
    return int(np.argmax(d > thresh)) if (d > thresh).any() else -1


def sync(take):
    d = TAKES / take
    ev = {e["name"]: e for e in json.loads((d / "log.json").read_text())["events"] if e["name"] != "click"}
    t_cal = ev["cal"]["t"]
    cam0 = float(probe(d / "cam.mkv", "format=start_time"))
    # the board's reaction: the fluid starts moving in the centre magnet
    cs = t_cal - cam0 - 0.5
    j = onset(frames(d / "cam.mkv", cs, 3.0, crop=CAM_CENTRE), 4.0)
    fluid = cam0 + cs + j / 30 - t_cal if j >= 0 else None
    page0 = ev["page"]["t"] + PAGE_LEAD
    if "flash" in ev:  # the page turned magenta: find that frame
        t_f = ev["flash"]["t"]
        s = max(0.0, t_f - ev["page"]["t"] - 1.0)
        i = onset(frames(d / "page.webm", s, 2.5, w=64), 40)
        if i >= 0:
            page0 = t_f - (s + i / 30)
    elif "box" not in ev["cal"]:  # older hello takes: nothing else moves, use the pulse
        s = max(0.0, t_cal - ev["page"]["t"] - 1.0)
        i = onset(frames(d / "page.webm", s, 2.5, w=320), 0.5)
        if i >= 0:
            page0 = t_cal - (s + i / 30)
    print(f"  {take}: page video starts {page0 - ev['page']['t']:+.3f} s from the mark;"
          f" fluid moves {fluid:.2f} s after the click" if fluid is not None else "  fluid: no movement found")
    return ev, page0, cam0


def compose(take, out):
    app, name, page_vf, size, _, _ = SPECS[take]
    d = TAKES / take
    ev, page0, cam0 = sync(take)
    t0, t1 = ev["start"]["t"] - 0.5, ev["end"]["t"]
    cam = CAM.format(s=size)
    subprocess.run([
        "ffmpeg", "-v", "error", "-y",
        "-ss", f"{t0 - page0:.3f}", "-t", f"{t1 - t0:.3f}", "-i", str(d / "page.webm"),
        "-ss", f"{t0 - cam0:.3f}", "-t", f"{t1 - t0:.3f}", "-i", str(d / "cam.mkv"),
        "-filter_complex",
        f"[0:v]setpts=PTS-STARTPTS,fps=30,{page_vf}[p];[1:v]setpts=PTS-STARTPTS,fps=30,{cam}[c];"
        "[p][c]hstack=inputs=2,format=yuv420p",
        "-c:v", "libx264", "-preset", "slow", "-crf", "26", "-movflags", "+faststart", "-an", str(out),
    ], check=True)


def gif(mp4, out, start, length):
    # camera noise compresses badly: denoise, 10 fps, 960 px, 128 colours, no dithering
    subprocess.run([
        "ffmpeg", "-v", "error", "-y", "-ss", str(start), "-t", str(length), "-i", str(mp4), "-vf",
        "fps=10,hqdn3d=3:3:6:6,scale=960:-2:flags=lanczos,split[a][b];[a]palettegen=stats_mode=diff:max_colors=128[p];"
        "[b][p]paletteuse=dither=none:diff_mode=rectangle",
        "-loop", "0", str(out),
    ], check=True)


def still(mp4, out, at):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(at), "-i", str(mp4), "-frames:v", "1", "-q:v", "3", str(out)], check=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("takes", nargs="*", default=[t for t in SPECS if (TAKES / t / "log.json").exists()])
    ap.add_argument("--no-copy", action="store_true", help="leave apps/*/docs/media alone")
    a = ap.parse_args()
    OUT.mkdir(exist_ok=True)
    for take in a.takes:
        app, name, _, _, gif_at, still_at = SPECS[take]
        files = [OUT / f"{name}.mp4", OUT / f"{name}.jpg"]
        compose(take, files[0])
        still(files[0], files[1], still_at)
        if gif_at:
            files.append(OUT / f"{name}.gif")
            gif(files[0], files[2], *gif_at)
        for f in files:
            print(f"  {f.relative_to(HERE)}  {f.stat().st_size / 1e6:.1f} MB")
        if not a.no_copy:
            dest = REPO / "apps" / app / "docs" / "media"
            dest.mkdir(parents=True, exist_ok=True)
            for f in files:
                shutil.copy2(f, dest / f.name)
            print(f"  -> {dest.relative_to(REPO)}")


if __name__ == "__main__":
    main()
