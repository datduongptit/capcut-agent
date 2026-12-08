"""Scene mode: one voice file + one line of script and one clip per scene.

1. The voice is cleaned (optional noise removal) and normalised.
2. Whisper finds when each script line is spoken → every scene lasts exactly as long as its line,
   and the captions use the script's own wording at that timing.
3. Each clip's own speech is transcribed; fillers, stutters and long pauses are cut out
   (see cleanup.py), and the kept parts are fitted to the scene's length.
4. CapCut project + MP4, as in the classic pipeline.

Transcripts are cached in output/cache, so a second run after changing only text or order is fast.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from . import align, cleanup, media, subtitles, voice
from .config import Settings
from .media import Shot
from .transcribe import transcribe as _transcribe


def transcribe(*a, **k):          # indirection so tests can replace Whisper
    return _transcribe(*a, **k)


def _key(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:16]


def _file_key(p: Path) -> str:
    st = p.stat()
    return f"{p.name}:{st.st_size}:{int(st.st_mtime)}"


def _cached_asr(cache: Path, key: str, make) -> dict:
    cache.mkdir(parents=True, exist_ok=True)
    f = cache / f"{key}.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    res = make()
    f.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    return res


def scene_shots(path: Path, start: float, end: float, fitted: cleanup.Fit | None) -> list[Shot]:
    """Shots that tile [start, end] exactly, one per kept piece of the clip."""
    k = media.kind(path)
    if k == "image" or fitted is None:
        return [Shot(path, k, start, end - start)]
    shots, t = [], start
    for i, (a, d) in enumerate(fitted.pieces):
        dur = d / fitted.speed
        if i == len(fitted.pieces) - 1:
            dur = end - t                     # absorb rounding so the next scene starts on time
        if dur <= 0.02:
            continue
        shots.append(Shot(path, "video", t, dur, a, fitted.speed))
        t += dur
    return shots


def run_scenes(job: dict, job_dir: Path, s: Settings, mode: str = "full", log=print) -> dict:
    from .pipeline import _finish

    t0 = time.time()
    out = job_dir / "output"
    out.mkdir(exist_ok=True)
    cache = out / "cache"
    lang = job.get("language", "ja")
    scenes = [sc for sc in job["scenes"] if (sc.get("text") or "").strip() or sc.get("video")]
    if not scenes:
        raise ValueError("Chưa có cảnh nào. Thêm lời thoại và video cho từng cảnh.")
    for i, sc in enumerate(scenes, 1):
        if not (sc.get("text") or "").strip():
            raise ValueError(f"Cảnh {i} chưa có lời thoại.")
        if not sc.get("video"):
            raise ValueError(f"Cảnh {i} chưa có video.")
        if not (job_dir / sc["video"]).exists():
            raise FileNotFoundError(f"Cảnh {i}: không thấy file {sc['video']}")
    lines = [sc["text"].strip() for sc in scenes]
    (job_dir / "script.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    report: dict = {"job": job["name"], "mode": mode, "kind": "scenes"}

    # 1. voice
    v = job["voice"]
    timings = None
    if v.get("source") == "voicevox":
        log("① Tạo giọng đọc bằng VOICEVOX…")
        voice_wav, voice_dur, timings = voice.from_voicevox(lines, out, s.voicevox_url,
                                                            v.get("speaker", 3), v.get("speed", 1.1))
    else:
        src = job_dir / v.get("path", "")
        if not v.get("path") or not src.exists():
            raise FileNotFoundError("Chưa có file giọng đọc. Tải file giọng lên ở bước 1.")
        level = v.get("denoise", "off")
        log("① Xử lý giọng đọc" + (f" (lọc tạp âm: {level})" if level != "off" else "") + "…")
        voice_wav, voice_dur = voice.from_file(src, out, level, s.models_dir)
    report["voice"] = {"file": str(voice_wav), "seconds": round(voice_dur, 2), "denoise": v.get("denoise", "off")}

    # 2. when is each line spoken?
    match = None
    if timings:
        spans = [(a, b, t) for (a, b, t) in timings]
        report["timing_source"] = "voicevox"
    else:
        log("② Nhận diện giọng đọc để biết mỗi câu nằm ở đâu (lần đầu tải model Whisper ~1,6 GB)…")
        key = _key("voice", _file_key(job_dir / v["path"]), v.get("denoise", "off"), lang, *lines)
        asr = _cached_asr(cache, key, lambda: transcribe(voice_wav, lang, s.whisper_model_mlx,
                                                          s.whisper_model_fw, "".join(lines)[:200]))
        (out / "transcript.txt").write_text(asr.get("text", ""), encoding="utf-8")
        match: list[float] = []
        spans = align.align_lines(lines, asr["words"], voice_dur, match)
        report["timing_source"] = asr.get("backend", "whisper")
    bounds = align.scene_bounds(spans, voice_dur)

    st = job["subtitles"]
    edited = out / "captions.edited.srt"
    if edited.exists():
        log("   Dùng phụ đề bạn đã sửa (captions.edited.srt)")
        cues = subtitles.parse_srt(edited.read_text(encoding="utf-8"))
        report["captions_source"] = "captions.edited.srt"
    else:
        cues = subtitles.lines_to_cues(spans, st["max_chars"])
        report["captions_source"] = "script + voice timing"
    W, H = job["canvas"]["width"], job["canvas"]["height"]
    srt = subtitles.write_srt(cues, out / "captions.srt")
    ass = subtitles.write_ass(cues, out / "captions.ass", W, H)
    report["captions"] = {"count": len(cues), "srt": str(srt)}

    # 3. clips: cut the dead parts, fit each to its scene
    cut_cfg = job.get("cut", {})
    opt = cleanup.CutOptions(max_gap=cut_cfg.get("max_gap", 0.35))
    cut_pauses = cut_cfg.get("pauses", True)
    shots: list[Shot] = []
    rows = []
    for i, (sc, (a, b), (ls, le, _)) in enumerate(zip(scenes, bounds, spans), 1):
        clip = job_dir / sc["video"]
        need = b - a
        row = {"index": i, "text": sc["text"], "video": sc["video"], "start": round(a, 2), "end": round(b, 2),
               "line": [round(ls, 2), round(le, 2)], "seconds": round(need, 2)}
        fitted = None
        warns = []
        if match is not None:
            row["match"] = round(match[i - 1], 2)
            if match[i - 1] < 0.4:
                warns.append(f"không tìm thấy câu này trong giọng đọc (khớp {match[i - 1]:.0%}), thời gian chỉ là "
                             "ước lượng: kiểm tra thứ tự cảnh và chữ có giống lời đọc không")
        if need < 0.8:
            warns.append(f"cảnh chỉ dài {need:.1f}s")
        if media.kind(clip) == "video":
            cdur = media.duration(clip)
            row["clip_seconds"] = round(cdur, 2)
            if sc.get("cut", True) and media.has_audio(clip):
                log(f"③ Cảnh {i}/{len(scenes)}: tìm đoạn vấp, khoảng lặng trong {clip.name}…")
                ckey = _key("clip", _file_key(clip), lang)
                asr = _cached_asr(cache, ckey, lambda: transcribe(
                    media.extract_audio(clip, out / "cache" / f"_clip_{i}.wav"), lang, s.whisper_model_mlx,
                    s.whisper_model_fw, cleanup.FILLER_PROMPT + sc["text"][:120]))
                res = cleanup.keep_ranges(asr["words"], cdur, opt, cut_pauses)
                # clip too short once pauses are cut: a little slow motion is fine (≥ 0.85x),
                # beyond that keep the pauses (fillers and stutters are still cut)
                if res.ranges and res.kept < need * 0.85 and cut_pauses:
                    loose = cleanup.keep_ranges(asr["words"], cdur, opt, cut_pauses=False)
                    if loose.kept > res.kept:
                        res = loose
                        row["kept_pauses"] = True    # clip was short: pauses kept, fillers still cut
                if not res.ranges:
                    res = cleanup.CutResult(cdur, [(0.0, cdur)], res.removed)
                    warns.append("cả clip chỉ toàn từ đệm, đã giữ nguyên clip")
                row["removed"] = res.removed
                row["speech"] = res.speech
            else:
                res = cleanup.CutResult(cdur, [(0.0, cdur)], [], speech=False)
                log(f"③ Cảnh {i}/{len(scenes)}: giữ nguyên clip {clip.name}"
                    + ("" if sc.get("cut", True) else " (đã tắt tự cắt)"))
            fitted = cleanup.fit(res.ranges, need)
            if fitted.speed < 0.8 and res.speech:
                wider = cleanup.widen(res, need)
                if wider != res.ranges:
                    res = cleanup.CutResult(res.clip_dur, wider, res.removed, res.speech)
                    fitted = cleanup.fit(wider, need)
                    row["widened"] = True        # used the silent lead-in / tail to avoid heavy slow motion
            row["kept"] = res.ranges
            row["kept_seconds"] = round(res.kept, 2)
            row["used"] = [[round(p, 3), round(d, 3)] for p, d in fitted.pieces]
            row["speed"] = round(fitted.speed, 3)
            if fitted.note:
                warns.append(fitted.note)
        else:
            log(f"③ Cảnh {i}/{len(scenes)}: ảnh tĩnh {clip.name}")
        if warns:
            row["warning"] = " · ".join(warns)
            log(f"   ⚠ Cảnh {i}: {row['warning']}")
        shots += scene_shots(clip, a, b, fitted)
        rows.append(row)
    report["scenes"] = rows
    report["shots"] = len(shots)
    return _finish(job, job_dir, s, mode, shots, voice_wav, voice_dur, cues, ass, report, log, t0, out,
                   clip_volume=float(job.get("clip_volume", 0.0)))
