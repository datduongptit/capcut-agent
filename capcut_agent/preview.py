"""Render the same timeline to MP4 with ffmpeg, without CapCut.

This is the safety net of "full" mode: you always get a finished video, even if CapCut
refuses the draft or the export keystroke fails. Captions are burned in from the ASS file."""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from . import media
from .media import Shot


def _vcodec(width: int, height: int) -> list[str]:
    if media.encoder_available("h264_videotoolbox"):      # Apple Silicon hardware encoder
        # 10 Mbit/s at 1080×1920, scaled with the pixel count (4K ≈ 40, 720p ≈ 4.5)
        mbps = min(45.0, max(4.0, 10.0 * width * height / (1080 * 1920)))
        return ["-c:v", "h264_videotoolbox", "-b:v", f"{mbps:.1f}M", "-allow_sw", "1"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"]


def frame_filter(width: int, height: int, fit: str = "cover") -> str:
    """Picture → this frame. cover: fill and crop · contain: whole picture, black bars ·
    blur: whole picture over a blurred, enlarged copy of itself (no black bars)."""
    if fit == "cover":
        return f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"
    fg = f"scale={width}:{height}:force_original_aspect_ratio=decrease"
    if fit != "blur":
        return f"{fg},pad={width}:{height}:(ow-iw)/2:(oh-ih)/2"
    bw, bh = max(2, width // 8 // 2 * 2), max(2, height // 8 // 2 * 2)   # blur a small copy: fast at 4K
    return (f"split=2[bg][fg];[bg]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},"
            f"boxblur=8:2,scale={width}:{height},setsar=1[bgb];[fg]{fg},setsar=1[fgs];"
            f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2")


def render(shots: list[Shot], voice: Path, voice_dur: float, ass: Path | None, out: Path,
           width: int, height: int, fps: int, bgm: Path | None = None, bgm_volume: float = 0.12,
           fit: str = "cover", clip_volume: float = 0.0) -> Path:
    ff = media.need("ffmpeg")
    vf = f"{frame_filter(width, height, fit)},setsar=1,fps={fps},format=yuv420p"
    vol = [clip_volume if s.volume is None else s.volume for s in shots]
    tmp = Path(tempfile.mkdtemp(prefix="capcut_agent_"))
    try:
        parts, aparts = [], []
        for i, s in enumerate(shots):
            p = tmp / f"{i:04}.mp4"
            if s.kind == "image":
                src = ["-loop", "1", "-t", f"{s.dur:.3f}", "-i", str(s.path)]
                vfi = vf
            else:
                src = ["-ss", f"{s.src_start:.3f}", "-t", f"{s.src_len + 0.05:.3f}", "-i", str(s.path)]
                vfi = f"setpts=(PTS-STARTPTS)/{s.speed:.5f},{vf}" if abs(s.speed - 1) > 1e-3 else vf
            media.run([ff, "-y", *src, "-vf", vfi, "-an", "-c:v", "libx264", "-preset", "ultrafast",
                       "-crf", "18", "-t", f"{s.dur:.3f}", str(p)])
            parts.append(p)
            if any(v > 0 for v in vol):           # the clip's own sound, cut and slowed like its picture
                a = tmp / f"{i:04}.wav"
                if s.kind == "video" and vol[i] > 0 and media.has_audio(s.path):
                    af = f"asetpts=PTS-STARTPTS,{media.atempo_chain(s.speed)},volume={vol[i]},apad"
                    media.run([ff, "-y", "-ss", f"{s.src_start:.3f}", "-t", f"{s.src_len + 0.05:.3f}",
                               "-i", str(s.path), "-vn", "-af", af, "-ar", "48000", "-ac", "2",
                               "-t", f"{s.dur:.3f}", str(a)])
                else:
                    media.run([ff, "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                               "-t", f"{s.dur:.3f}", str(a)])
                aparts.append(a)
        lst = tmp / "list.txt"
        lst.write_text("".join(f"file '{p}'\n" for p in parts), encoding="utf-8")
        video = tmp / "video.mp4"
        media.run([ff, "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(video)])

        cmd = [ff, "-y", "-i", str(video), "-i", str(voice)]
        fc, mix = [], ["[1:a]"]
        n = 2
        if bgm:
            cmd += ["-stream_loop", "-1", "-i", str(bgm)]
            fc.append(f"[{n}:a]volume={bgm_volume}[m]")
            mix.append("[m]"); n += 1
        if aparts:
            alst = tmp / "alist.txt"
            alst.write_text("".join(f"file '{a}'\n" for a in aparts), encoding="utf-8")
            clipa = tmp / "clip_audio.wav"
            media.run([ff, "-y", "-f", "concat", "-safe", "0", "-i", str(alst), "-c", "copy", str(clipa)])
            cmd += ["-i", str(clipa)]
            mix.append(f"[{n}:a]"); n += 1
        if len(mix) > 1:
            fc.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=first:normalize=0[a]")
        else:
            fc.append("[1:a]anull[a]")
        if ass and media.filter_available("subtitles"):
            esc = str(ass).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
            fonts = Path("/System/Library/Fonts")  # macOS: Hiragino Sans (Japanese) lives here
            fdir = f":fontsdir='{fonts}'" if fonts.exists() else ""
            fc.append(f"[0:v]subtitles='{esc}'{fdir}[v]")
            vmap = "[v]"
        else:
            vmap = "0:v"
        cmd += ["-filter_complex", ";".join(fc), "-map", vmap, "-map", "[a]", *_vcodec(width, height),
                "-c:a", "aac", "-b:a", "192k", "-t", f"{voice_dur:.3f}", "-movflags", "+faststart", str(out)]
        media.run(cmd)
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
