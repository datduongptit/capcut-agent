"""Small ffmpeg/ffprobe helpers and the visual timeline plan."""
from __future__ import annotations

import glob
import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import os

# ffmpeg-full is keg-only in Homebrew, and Claude Desktop starts MCP servers with a short PATH:
# put the usual Homebrew locations first so ffmpeg/ffprobe are always found.
for _d in ("/usr/local/bin", "/opt/homebrew/bin", "/opt/homebrew/opt/ffmpeg-full/bin"):
    if os.path.isdir(_d) and _d not in os.environ.get("PATH", "").split(os.pathsep):
        os.environ["PATH"] = _d + os.pathsep + os.environ.get("PATH", "")

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".bmp"}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}


def need(binary: str) -> str:
    p = shutil.which(binary)
    if not p:
        raise RuntimeError(f"`{binary}` not found. Install it with: brew install ffmpeg-full")
    return p


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"Command failed: {' '.join(cmd[:6])} …\n{r.stderr[-2000:]}")
    return r


def duration(path: Path) -> float:
    r = run([need("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)])
    return float(json.loads(r.stdout)["format"]["duration"])


def kind(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext in VIDEO_EXT:
        return "video"
    raise ValueError(f"Unsupported visual file: {path.name}")


def expand(patterns: list[str], base: Path) -> list[Path]:
    out: list[Path] = []
    for p in patterns:
        pat = p if Path(p).is_absolute() else str(base / p)
        out += [Path(x) for x in sorted(glob.glob(pat))]
    return [p for p in out if p.suffix.lower() in IMAGE_EXT | VIDEO_EXT]


def has_audio(path: Path) -> bool:
    r = subprocess.run([need("ffprobe"), "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                        "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    return bool(r.stdout.strip())


def extract_audio(src: Path, out: Path, rate: int = 16000) -> Path:
    """Mono 16 kHz WAV of a clip's sound track (what Whisper wants)."""
    run([need("ffmpeg"), "-y", "-i", str(src), "-vn", "-ac", "1", "-ar", str(rate), str(out)])
    return out


def atempo_chain(speed: float) -> str:
    """ffmpeg's atempo only takes 0.5–2.0 per step; chain steps for anything slower or faster."""
    steps, s = [], speed
    while s < 0.5:
        steps.append("atempo=0.5"); s /= 0.5
    while s > 2.0:
        steps.append("atempo=2.0"); s /= 2.0
    steps.append(f"atempo={s:.5f}")
    return ",".join(steps)


def filter_available(name: str) -> bool:
    r = subprocess.run([need("ffmpeg"), "-hide_banner", "-filters"], capture_output=True, text=True)
    return any(line.split()[1:2] == [name] for line in r.stdout.splitlines() if len(line.split()) > 1)


def encoder_available(name: str) -> bool:
    r = subprocess.run([need("ffmpeg"), "-hide_banner", "-encoders"], capture_output=True, text=True)
    return f" {name} " in r.stdout


@dataclass
class Shot:
    path: Path
    kind: str          # image | video
    start: float       # position on the timeline (s)
    dur: float         # length on the timeline (s)
    src_start: float = 0.0   # where in the source video this shot starts (s)
    speed: float = 1.0       # playback speed; the shot uses dur * speed seconds of source
    volume: float | None = None   # the clip's own sound; None = the job's clip_volume

    @property
    def src_len(self) -> float:
        return self.dur * self.speed


def plan_shots(visuals: list[Path], total: float, min_shot: float = 2.0) -> list[Shot]:
    """Cover `total` seconds with the visuals in order, looping if needed.
    Images take an equal share; a video never plays past its own end."""
    if not visuals:
        raise ValueError("No visuals found. Put images or videos in the job's visuals folder.")
    lengths = {p: (duration(p) if kind(p) == "video" else None) for p in visuals}
    slot = max(min_shot, total / len(visuals))
    shots, t, i = [], 0.0, 0
    while t < total - 0.01:
        p = visuals[i % len(visuals)]
        natural = lengths[p]
        d = slot if natural is None else min(slot, natural)
        d = min(d, total - t)
        if d < 0.3 and shots and shots[-1].kind == "image":   # tiny tail: stretch the previous still
            shots[-1].dur += total - t
            break
        shots.append(Shot(p, kind(p), t, d))
        t += d
        i += 1
        if i > 10_000:
            raise RuntimeError("Could not plan shots (are all videos zero-length?)")
    return shots
