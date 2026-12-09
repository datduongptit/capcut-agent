"""One job = one video. A job is a folder with job.json, the script, the voice and the visuals.

Modes
- full:    voice → captions → CapCut draft → MP4 preview → reopen CapCut (→ optional auto-export)
- draft:   voice → captions → CapCut draft
- preview: voice → captions → MP4 only (CapCut untouched)

The CapCut project uses `canvas`; the MP4 is rendered once per size in `outputs` (default: the canvas).
"""
from __future__ import annotations

import dataclasses
import json
import platform
import shutil
import time
from pathlib import Path

from . import capcut_app, draft, media, preview, subtitles, voice
from .config import Settings
from .transcribe import transcribe

DEFAULT_JOB = {
    "canvas": {"width": 1080, "height": 1920, "fps": 30},
    "script_file": "script.txt",
    "voice": {"source": "file", "path": "voice.wav"},
    "visuals": ["visuals/*"],
    "bgm": None,
    "subtitles": {"size": 11, "pos_y": -0.55},
    "fit": "cover",
    "capcut": {"write": "slot", "slot": "AGENT_SLOT"},
    "export": {"preview_mp4": True},
}


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


SIZE_LIMITS = (240, 4096)      # shortest / longest side of an MP4 we render


def output_sizes(job: dict) -> list[tuple[int, int]]:
    """MP4 sizes to render (width, height), in order, without duplicates. Default: the CapCut canvas."""
    c = job["canvas"]
    sizes: list[tuple[int, int]] = []
    for o in job.get("outputs") or [c]:
        w, h = int(o["width"]), int(o["height"])
        if min(w, h) < SIZE_LIMITS[0] or max(w, h) > SIZE_LIMITS[1] or w % 2 or h % 2:
            raise ValueError(f"Kích thước xuất không hợp lệ: {w}×{h} (cạnh chẵn, từ {SIZE_LIMITS[0]} đến {SIZE_LIMITS[1]})")
        if (w, h) not in sizes:
            sizes.append((w, h))
    return sizes


def mp4_name(job: dict, w: int, h: int) -> str:
    return f"{job['name']}_{w}x{h}.mp4"


def load_job(job_dir: Path) -> dict:
    f = job_dir / "job.json"
    if not f.exists():
        raise FileNotFoundError(f"{f} not found")
    job = _merge(DEFAULT_JOB, json.loads(f.read_text(encoding="utf-8")))
    job.setdefault("name", job_dir.name)
    return job


def doctor(s: Settings) -> dict:
    """Check everything the pipeline needs and say what to fix."""
    checks = {}
    checks["macOS + Apple Silicon"] = platform.system() == "Darwin" and platform.machine() == "arm64"
    checks["ffmpeg"] = bool(shutil.which("ffmpeg")) and bool(shutil.which("ffprobe"))
    checks["ffmpeg subtitles filter (libass)"] = checks["ffmpeg"] and media.filter_available("subtitles")
    try:
        import pycapcut  # noqa: F401
        checks["pycapcut"] = True
    except Exception:
        checks["pycapcut"] = False
    try:
        import mlx_whisper  # noqa: F401
        checks["mlx-whisper"] = True
    except Exception:
        checks["mlx-whisper"] = False
    ver = capcut_app.version(s.capcut_app)
    checks["CapCut installed"] = ver is not None
    checks["CapCut drafts folder"] = s.drafts_dir.exists()
    checks["VOICEVOX engine (optional)"] = voice.voicevox_ok(s.voicevox_url)
    notes = []
    if ver:
        major = int(ver.split(".")[0])
        if major >= 10:
            notes.append(f"CapCut {ver}: recent builds may reject drafts they did not create. "
                         "Use slot mode (default). If CapCut says the project is damaged, the MP4 preview "
                         "is still produced; see the guide's troubleshooting section.")
    if not checks["ffmpeg subtitles filter (libass)"]:
        notes.append("Install ffmpeg-full (brew install ffmpeg-full) so the preview can burn in captions.")
    return {"checks": checks, "capcut_version": ver, "drafts_dir": str(s.drafts_dir), "notes": notes}


def run_job(job_dir: Path, s: Settings, mode: str = "full", log=print) -> dict:
    t0 = time.time()
    job = load_job(job_dir)
    if job.get("scenes"):
        from .scenes import run_scenes
        return run_scenes(job, job_dir, s, mode, log)
    W, H, FPS = job["canvas"]["width"], job["canvas"]["height"], job["canvas"]["fps"]
    out = job_dir / "output"
    out.mkdir(exist_ok=True)
    report: dict = {"job": job["name"], "mode": mode}

    # 1. voice (always external: a file you supply, or the VOICEVOX engine)
    script_path = job_dir / job["script_file"]
    script_lines = [l.strip() for l in script_path.read_text(encoding="utf-8").splitlines() if l.strip()] \
        if script_path.exists() else []
    v = job["voice"]
    timings = None
    if v["source"] == "voicevox":
        if not script_lines:
            raise ValueError("VOICEVOX needs the narration text in script.txt (one sentence per line).")
        log("① Generating Japanese voice with VOICEVOX…")
        voice_wav, voice_dur, timings = voice.from_voicevox(script_lines, out, s.voicevox_url,
                                                            v.get("speaker", 3), v.get("speed", 1.1))
    else:
        src = job_dir / v["path"]
        if not src.exists():
            raise FileNotFoundError(f"Voice file not found: {src}")
        log("① Normalising your voice file…")
        voice_wav, voice_dur = voice.from_file(src, out, v.get("denoise", "off"), s.models_dir)
    report["voice"] = {"file": str(voice_wav), "seconds": round(voice_dur, 2)}

    # 2. captions (ja)
    st = job["subtitles"]
    edited = out / "captions.edited.srt"
    if edited.exists():
        log("② Using your corrected captions (captions.edited.srt)…")
        cues = subtitles.parse_srt(edited.read_text(encoding="utf-8"))
        report["captions_source"] = "captions.edited.srt"
    elif timings:
        log("② Captions from the script's exact timing…")
        cues = subtitles.lines_to_cues(timings, subtitles.cue_max_len(W, H, st.get("size", 11)))
        report["captions_source"] = "voicevox timing"
    else:
        log("② Transcribing Japanese audio (first run downloads the Whisper model, ~1.6 GB)…")
        prompt = "".join(script_lines)[:200] or None
        asr = transcribe(voice_wav, "ja", s.whisper_model_mlx, s.whisper_model_fw, prompt)
        cues = subtitles.words_to_cues(asr["words"], subtitles.cue_max_len(W, H, st.get("size", 11)))
        (out / "transcript.txt").write_text(asr["text"], encoding="utf-8")
        report["captions_source"] = asr["backend"]

    # 3. visuals
    visuals = media.expand(job["visuals"], job_dir)
    shots = media.plan_shots(visuals, voice_dur)
    report["shots"] = len(shots)
    return _finish(job, job_dir, s, mode, shots, voice_wav, voice_dur, cues, report, log, t0, out)


def _finish(job: dict, job_dir: Path, s: Settings, mode: str, shots: list, voice_wav: Path, voice_dur: float,
            cues: list, report: dict, log, t0: float, out: Path, clip_volume: float | None = None) -> dict:
    """Shared last steps: captions files, CapCut project, one MP4 per output size, reopen CapCut, report.json."""
    W, H, FPS = job["canvas"]["width"], job["canvas"]["height"], job["canvas"]["fps"]
    st = job["subtitles"]
    sizes = output_sizes(job)
    srt = subtitles.write_srt(cues, out / "captions.srt")
    report["captions"] = {"count": len(cues), "srt": str(srt)}
    bgm = bgm_dur = None
    if job.get("bgm"):
        bgm = job_dir / job["bgm"]["path"]
        bgm_dur = media.duration(bgm)

    # 4. CapCut draft
    if mode in ("full", "draft") and job["capcut"]["write"] != "none":
        log("Ghi timeline vào CapCut…")
        on_mac = platform.system() == "Darwin"
        if on_mac and not capcut_app.quit_app():
            raise RuntimeError("CapCut did not quit. Quit it with ⌘Q (answer any dialog), then run again.")
        cap = job["capcut"]
        folder = (draft.check_slot(s.drafts_dir, cap["slot"]) if cap["write"] == "slot"
                  else draft.new_folder(s.drafts_dir, job["name"]))
        staged = draft.stage_media(folder, [sh.path for sh in shots] + [voice_wav] + ([bgm] if bgm else []))
        cshots = [dataclasses.replace(sh, path=staged[sh.path]) for sh in shots]
        look = draft.TextLook(size=st.get("size", 11), pos_y=st.get("pos_y", -0.55))
        script = draft.build_script(W, H, FPS, cshots, staged[voice_wav], voice_dur, cues, look,
                                    staged[bgm] if bgm else None,
                                    job.get("bgm", {}).get("volume", 0.12) if bgm else 0.12, bgm_dur, job["fit"],
                                    1.0 if clip_volume is None else clip_volume)
        if cap["write"] == "slot":
            report["capcut"] = draft.write_slot(script, s.drafts_dir, cap["slot"], s.workspace / "backups")
        else:
            report["capcut"] = draft.write_new(script, s.drafts_dir, job["name"], capcut_app.version(s.capcut_app))
        report["capcut"]["media_copied_to"] = str(folder / draft.MEDIA_DIR)
        log(f"   → đã ghi vào project '{report['capcut']['project']}' (media được chép vào trong project)")

    # 5. MP4, once per output size (safety net, no CapCut needed)
    if mode in ("full", "preview") and job["export"].get("preview_mp4", True):
        report["outputs"] = []
        for k, (w, h) in enumerate(sizes, 1):
            log(f"Xuất file MP4 {w}×{h} ({k}/{len(sizes)}) bằng ffmpeg…")
            ass = subtitles.write_ass(cues, out / f"captions_{w}x{h}.ass", w, h,
                                      size=st.get("size", 11), pos_y=st.get("pos_y", -0.55))
            mp4 = preview.render(shots, voice_wav, voice_dur, ass, out / mp4_name(job, w, h), w, h, FPS,
                                 bgm, job.get("bgm", {}).get("volume", 0.12) if bgm else 0.12, job["fit"],
                                 clip_volume or 0.0)
            report["outputs"].append({"width": w, "height": h, "file": str(mp4)})
        report["preview_mp4"] = report["outputs"][0]["file"]

    # 6. back to CapCut
    if mode == "full" and "capcut" in report and platform.system() == "Darwin":
        capcut_app.open_app()
        report["next"] = (f"CapCut is open. Open the project '{report['capcut']['project']}' to review. "
                          "To export from CapCut, keep the project open and run: python -m capcut_agent export")

    report["seconds"] = round(time.time() - t0, 1)
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report

