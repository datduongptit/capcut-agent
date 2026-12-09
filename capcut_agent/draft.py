"""Build a CapCut draft (timeline) with pyCapCut and write it where CapCut on macOS will read it.

Why two write modes
-------------------
CapCut has no public API, so the agent writes the project files CapCut reads from disk.
Newer CapCut builds are picky about projects they did not create themselves:
- macOS builds read `draft_info.json` (and, from ~9.x, `Timelines/<id>/draft_info.json`), not only
  `draft_content.json` (which is all pyCapCut writes);
- 10.x builds are reported to reject tool-written drafts that do not look like their own.

So the default is **slot mode**: you create an empty project in CapCut once (a "slot"), quit CapCut,
and the agent fills that project, keeping CapCut's own ids, version stamps and file layout.
**new mode** creates a fresh project folder; it is simpler but may be refused by recent CapCut builds.
"""
from __future__ import annotations

import json
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

import pycapcut as cc

from .media import Shot
from .subtitles import CAPCUT_LINE_W, Cue, line_chars, wrap

SEC = 1_000_000
MARKER = ".capcut_agent"
SEED_KEYS = ("id", "platform", "last_modified_platform", "version", "new_version")


@dataclass
class TextLook:
    size: float = 11.0           # CapCut text size units (≈ 8 is CapCut's default)
    bold: bool = True
    color: tuple = (1.0, 1.0, 1.0)
    border_width: float = 45.0
    pos_y: float = -0.55         # vertical position: 0 = centre, -1 = bottom edge (half-canvas units)
    max_line_width: float = CAPCUT_LINE_W


def _us(t: float) -> int:
    return int(round(t * SEC))


FITS = ("cover", "contain", "blur")   # fill the frame (crop) · whole picture + black bars · + blurred copy behind


def _fit_scale(mat: cc.VideoMaterial, width: int, height: int, fit: str) -> float:
    if fit != "cover" or not getattr(mat, "width", 0) or not getattr(mat, "height", 0):
        return 1.0
    sx, sy = width / mat.width, height / mat.height
    return max(sx, sy) / min(sx, sy)  # CapCut's 1.0 = "fit inside"; this fills the canvas


def build_script(width: int, height: int, fps: int, shots: list[Shot], voice: Path, voice_dur: float,
                 cues: list[Cue], look: TextLook = TextLook(), bgm: Path | None = None,
                 bgm_volume: float = 0.12, bgm_dur: float | None = None, fit: str = "cover",
                 clip_volume: float = 1.0) -> cc.ScriptFile:
    script = cc.ScriptFile(width, height, fps)
    script.add_track(cc.TrackType.video, "visuals")
    script.add_track(cc.TrackType.audio, "voice")
    if bgm:
        script.add_track(cc.TrackType.audio, "bgm")
    script.add_track(cc.TrackType.text, "subtitles")

    # visuals: integer microseconds from cumulative times, so segments never overlap
    mats: dict[Path, cc.VideoMaterial] = {}
    for s in shots:
        mat = mats.setdefault(s.path, cc.VideoMaterial(str(s.path)))
        a, b = _us(s.start), _us(s.start + s.dur)
        k = _fit_scale(mat, width, height, fit)
        clip = cc.ClipSettings(scale_x=k, scale_y=k)
        vol = clip_volume if s.volume is None else s.volume
        if s.kind == "video":
            # ffprobe and CapCut's media reader can disagree by a few ms on a clip's length:
            # keep the source range inside what CapCut will measure
            src_len = min(int(round((b - a) * s.speed)), mat.duration)
            src_at = max(0, min(_us(s.src_start), mat.duration - src_len))
            if abs(s.speed - 1) > 1e-3:
                seg = cc.VideoSegment(mat, cc.trange(a, b - a), source_timerange=cc.trange(src_at, src_len),
                                      speed=s.speed, volume=vol, clip_settings=clip)
            else:
                seg = cc.VideoSegment(mat, cc.trange(a, b - a), source_timerange=cc.trange(src_at, src_len),
                                      volume=vol, clip_settings=clip)
        else:
            seg = cc.VideoSegment(mat, cc.trange(a, b - a), clip_settings=clip)
        if fit == "blur":
            seg.add_background_filling("blur", 0.0625)
        script.add_segment(seg, "visuals")

    vmat = cc.AudioMaterial(str(voice))
    total = min(_us(voice_dur), vmat.duration)
    script.add_segment(cc.AudioSegment(vmat, cc.trange(0, total)), "voice")

    if bgm and bgm_dur:
        bmat, t, blen = cc.AudioMaterial(str(bgm)), 0, _us(bgm_dur)
        while t < total:                       # loop the music under the whole video
            d = min(blen, total - t)
            script.add_segment(cc.AudioSegment(bmat, cc.trange(t, d), source_timerange=cc.trange(0, d),
                                               volume=bgm_volume), "bgm")
            t += d

    style = cc.TextStyle(size=look.size, bold=look.bold, color=look.color, align=1,
                         auto_wrapping=True, max_line_width=look.max_line_width)
    border = cc.TextBorder(width=look.border_width, color=(0.0, 0.0, 0.0))
    pos = cc.ClipSettings(transform_y=look.pos_y)
    per_line = line_chars(width, height, look.size, look.max_line_width)
    last_end = 0
    for c in cues:
        a = max(_us(c.start), last_end)
        b = min(_us(c.end), total)
        if b - a < 50_000:
            continue
        text = "\n".join(wrap(c.text, per_line))       # break long sentences at a natural point
        script.add_segment(cc.TextSegment(text, cc.trange(a, b - a), style=style, border=border,
                                          clip_settings=pos), "subtitles")
        last_end = b
    return script


# ---------- reading CapCut's project folder ----------

def primary_files(folder: Path) -> list[Path]:
    files = [folder / "draft_content.json", folder / "draft_info.json"]
    files += sorted(folder.glob("Timelines/*/draft_info.json")) + sorted(folder.glob("Timelines/*/draft_content.json"))
    return [f for f in files if f.exists()]


def read_plain(f: Path) -> dict | None:
    raw = f.read_bytes()
    if not raw.lstrip().startswith(b"{"):
        return None  # encrypted / binary (CapCut template downloads, JianYing 6+)
    return json.loads(raw.decode("utf-8"))


def list_projects(drafts_dir: Path) -> list[dict]:
    out = []
    if not drafts_dir.exists():
        return out
    for d in sorted(drafts_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not d.is_dir() or d.name.startswith("."):
            continue
        files = primary_files(d)
        readable = all(read_plain(f) is not None for f in files) if files else None
        out.append({"name": d.name, "display_name": display_name(d), "path": str(d), "files": [str(f.relative_to(d)) for f in files],
                    "plaintext": readable, "made_by_agent": (d / MARKER).exists(),
                    "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(d.stat().st_mtime))})
    return out


MEDIA_DIR = "agent_media"


def display_name(folder: Path) -> str | None:
    f = folder / "draft_meta_info.json"
    if f.exists():
        try:
            meta = read_plain(f)
            return meta.get("draft_name") if meta else None
        except Exception:
            return None
    return None


def find_project(drafts_dir: Path, name: str) -> Path | None:
    """A project by folder name, or by the name shown in CapCut (renaming in CapCut keeps the folder name)."""
    folder = drafts_dir / name
    if folder.is_dir():
        return folder
    if drafts_dir.exists():
        for d in drafts_dir.iterdir():
            if d.is_dir() and display_name(d) == name:
                return d
    return None


def check_slot(drafts_dir: Path, slot: str) -> Path:
    folder = find_project(drafts_dir, slot)
    if folder is None:
        raise FileNotFoundError(
            f"Không có project CapCut tên '{slot}'. Trong CapCut: Create project → kéo 1 clip vào rồi xoá → "
            f"đổi tên thành '{slot}' → thoát CapCut (⌘Q), rồi chạy lại. (Thư mục project: {drafts_dir})")
    files = primary_files(folder)
    if not files:
        raise RuntimeError(f"Project '{slot}' chưa có file timeline. Mở nó trong CapCut, kéo 1 clip vào rồi xoá, "
                           "sau đó thoát CapCut (⌘Q).")
    if any(read_plain(f) is None for f in files):
        raise RuntimeError(f"Project '{slot}' bị CapCut mã hoá (locked), không ghi vào được. "
                           "Tạo một project trống mới trong CapCut và dùng nó làm slot.")
    return folder


def new_folder(drafts_dir: Path, name: str) -> Path:
    folder = drafts_dir / name
    if folder.exists() and not (folder / MARKER).exists():
        raise FileExistsError(f"Đã có project CapCut tên '{name}' không do công cụ tạo ra. Chọn tên khác.")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def stage_media(folder: Path, paths: list[Path]) -> dict[Path, Path]:
    """Copy every file the timeline uses into the project folder.
    macOS blocks apps from ~/Documents, ~/Desktop and ~/Downloads unless they were granted access, so CapCut
    shows "File not accessible" for media referenced there. CapCut can always read its own project folder."""
    d = folder / MEDIA_DIR
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    out: dict[Path, Path] = {}
    for i, p in enumerate(dict.fromkeys(paths)):
        dst = d / f"{i:02}_{p.name}"
        shutil.copy2(p, dst)
        out[p] = dst
    return out


# ---------- writing ----------

def _content(script: cc.ScriptFile, seed: dict | None, app_version: str | None) -> dict:
    content = json.loads(script.dumps())
    if seed:
        for k in SEED_KEYS:
            if k in seed:
                content[k] = seed[k]
    else:  # pyCapCut's template says Windows/6.7.0; tell CapCut it came from this Mac
        for k in ("platform", "last_modified_platform"):
            if isinstance(content.get(k), dict):
                content[k]["os"] = "mac"
                if app_version:
                    content[k]["app_version"] = app_version
    return content


def _dump(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def write_slot(script: cc.ScriptFile, drafts_dir: Path, slot: str, backups: Path) -> dict:
    folder = check_slot(drafts_dir, slot)
    files = primary_files(folder)
    seeds = [read_plain(f) for f in files]
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = backups / f"{slot}-{stamp}"
    shutil.copytree(folder, backup, ignore=shutil.ignore_patterns(MEDIA_DIR))
    content = _content(script, seeds[0], None)
    for f in files:
        _dump(f, content)
    meta_f = folder / "draft_meta_info.json"
    if meta_f.exists() and (meta := read_plain(meta_f)) is not None:
        meta["tm_duration"] = content.get("duration", 0)
        meta["tm_draft_modified"] = int(time.time() * SEC)
        _dump(meta_f, meta)
    (folder / MARKER).write_text(stamp)
    return {"mode": "slot", "project": display_name(folder) or slot, "folder": str(folder), "written": [str(f) for f in files],
            "backup": str(backup)}


def write_new(script: cc.ScriptFile, drafts_dir: Path, name: str, app_version: str | None) -> dict:
    folder = drafts_dir / name  # checked and created by new_folder() before media were staged
    folder.mkdir(parents=True, exist_ok=True)
    content = _content(script, None, app_version)
    now = int(time.time() * SEC)
    meta = json.loads(Path(cc.assets.get_asset_path("DRAFT_META_TEMPLATE")).read_text(encoding="utf-8"))
    meta.update({"draft_name": name, "draft_fold_path": str(folder), "draft_root_path": str(drafts_dir),
                 "draft_id": content.get("id", ""), "tm_duration": content.get("duration", 0),
                 "tm_draft_create": now, "tm_draft_modified": now})
    _dump(folder / "draft_meta_info.json", meta)
    for fname in ("draft_content.json", "draft_info.json"):  # Windows reads the first, macOS the second
        _dump(folder / fname, content)
    (folder / MARKER).write_text(time.strftime("%Y%m%d-%H%M%S"))
    return {"mode": "new", "project": name, "folder": str(folder),
            "written": [str(folder / "draft_content.json"), str(folder / "draft_info.json")]}
