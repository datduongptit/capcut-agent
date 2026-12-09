"""Scene mode: every scene is one clip + one line of script + (optionally) its own voice file.

Where a scene's sound comes from, in this order:
1. its own voice file → the scene lasts exactly as long as that file;
2. otherwise, if the job has a shared voice file for the whole video, the part of it where this scene's
   line is spoken (Whisper finds it) → the scene lasts as long as its line plus half the pauses around it;
3. otherwise the clip's own sound: fillers, stutters and long pauses are cut out (see cleanup.py) and
   the scene lasts as long as what is left;
4. a still image with no voice is silent and stays on screen long enough to read its caption.

The clip is cut (fillers, stutters, pauses) and fitted to the scene's length. Captions are the script's
own words, one sentence per caption, timed to the voice. All the scenes' sound is joined into one voice
track, then CapCut project + MP4s as in the classic pipeline.

Transcripts are cached in output/cache, so a second run after changing only text or order is fast.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import time
from pathlib import Path

from . import align, cleanup, media, subtitles, voice
from .config import Settings
from .media import Shot
from .subtitles import Cue
from .transcribe import transcribe as _transcribe

READ_SEC = 0.13      # a silent scene stays this long per caption character (reading time) …
MIN_SILENT = 2.0     # … and at least this long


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


def scene_shots(path: Path, start: float, end: float, fitted: cleanup.Fit | None,
                volume: float | None = None) -> list[Shot]:
    """Shots that tile [start, end] exactly, one per kept piece of the clip."""
    k = media.kind(path)
    if k == "image" or fitted is None:
        return [Shot(path, k, start, end - start, volume=volume)]
    shots, t = [], start
    for i, (a, d) in enumerate(fitted.pieces):
        dur = d / fitted.speed
        if i == len(fitted.pieces) - 1:
            dur = end - t                     # absorb rounding so the next scene starts on time
        if dur <= 0.02:
            continue
        shots.append(Shot(path, "video", t, dur, a, fitted.speed, volume))
        t += dur
    return shots


def remap_words(words: list[dict], ranges: list[tuple[float, float]]) -> list[dict]:
    """Word times in the source clip → times in the cut clip (the kept ranges played back to back).
    Words that fall in a cut part are dropped."""
    out, t = [], 0.0
    for a, b in ranges:
        for w in words:
            ws, we = float(w["start"]), float(w["end"])
            if a <= (ws + we) / 2 <= b:
                out.append({"word": w["word"], "start": t + max(ws, a) - a, "end": t + min(we, b) - a})
        t += b - a
    return out


def _share(units: list[str], start: float, end: float) -> list[tuple[float, float, str]]:
    """Spread [start, end] over the caption units by their length."""
    sizes = [max(len(subtitles.clean_display(u)), 1) for u in units]
    total, t, out = sum(sizes), start, []
    for u, n in zip(units, sizes):
        d = (end - start) * n / total
        out.append((t, t + d, u))
        t += d
    return out


def _match(units: list[str], stats: list[float]) -> float:
    """Share of the scene's characters heard in its voice (0–1), weighted by caption length."""
    sizes = [max(len(align.norm(u)), 1) for u in units]
    return sum(s * n for s, n in zip(stats, sizes)) / sum(sizes)


def _scene_cues(units: list[str], t0: float, dur: float, speech: tuple[float, float],
                words: list[dict] | None) -> tuple[list[Cue], float | None]:
    """One cue per caption unit, timed inside the scene. Returns the cues and the match ratio (or None)."""
    if not units:
        return [], None
    match = None
    spans = None
    if words:
        stats: list[float] = []
        found = align.align_lines(units, words, dur, stats)
        match = _match(units, stats)
        if len(units) > 1 and match >= 0.4:      # each sentence where it is heard
            spans = found
    if spans is None:                            # one sentence, or not heard: share the spoken part by length
        spans = _share(units, *speech)
    return [Cue(t0 + a, t0 + b, subtitles.clean_display(u)) for a, b, u in spans], match


def _tidy(cues: list[Cue], total: float, min_dur: float = 0.7, gap: float = 0.3) -> list[Cue]:
    """No overlaps, no flicker: close tiny gaps and give very short captions time to be read."""
    cues = sorted(cues, key=lambda c: c.start)
    for i, c in enumerate(cues):
        nxt = cues[i + 1].start if i + 1 < len(cues) else total
        if nxt - c.end < gap:
            c.end = nxt
        if c.end - c.start < min_dur:
            c.end = min(c.start + min_dur, nxt)
        c.end = min(c.end, nxt, total)
    return [c for c in cues if c.end - c.start > 0.05]


def _validate(job: dict, job_dir: Path) -> list[dict]:
    scenes = [sc for sc in job["scenes"]
              if (sc.get("text") or "").strip() or sc.get("video") or sc.get("voice")]
    if not scenes:
        raise ValueError("Chưa có cảnh nào. Thêm lời thoại và video cho từng cảnh.")
    for i, sc in enumerate(scenes, 1):
        if not (sc.get("text") or "").strip():
            raise ValueError(f"Cảnh {i} chưa có lời thoại.")
        if not sc.get("video"):
            raise ValueError(f"Cảnh {i} chưa có video.")
        if not (job_dir / sc["video"]).exists():
            raise FileNotFoundError(f"Cảnh {i}: không thấy file {sc['video']}")
        if sc.get("voice") and not (job_dir / sc["voice"]).exists():
            raise FileNotFoundError(f"Cảnh {i}: không thấy file giọng {sc['voice']}")
    return scenes


def run_scenes(job: dict, job_dir: Path, s: Settings, mode: str = "full", log=print) -> dict:
    from .pipeline import _finish, output_sizes

    t0 = time.time()
    output_sizes(job)                                  # a bad size fails now, not after minutes of work
    out = job_dir / "output"
    out.mkdir(exist_ok=True)
    cache = out / "cache"
    parts = out / "parts"
    shutil.rmtree(parts, ignore_errors=True)
    parts.mkdir()
    lang = job.get("language", "ja")
    scenes = _validate(job, job_dir)
    n = len(scenes)
    lines = [sc["text"].strip() for sc in scenes]
    (job_dir / "script.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    W, H = job["canvas"]["width"], job["canvas"]["height"]
    st = job["subtitles"]
    units = [subtitles.caption_units(t, subtitles.cue_max_len(W, H, st.get("size", 11))) for t in lines]
    report: dict = {"job": job["name"], "mode": mode, "kind": "scenes"}

    v = job.get("voice") or {}
    level = v.get("denoise", "off")
    shared_src = job_dir / v["path"] if v.get("source", "file") == "file" and v.get("path") else None
    if shared_src is not None and not shared_src.exists():
        raise FileNotFoundError(f"Không thấy file giọng chung {v['path']}")
    has_shared = v.get("source") == "voicevox" or shared_src is not None
    own = [bool(sc.get("voice")) for sc in scenes]
    from_shared = [i for i in range(n) if not own[i] and has_shared]

    # ① shared voice (optional): where is each remaining scene's line?
    shared: dict[int, dict] = {}
    if from_shared:
        sl = [lines[i] for i in from_shared]
        if v.get("source") == "voicevox":
            log("① Tạo giọng đọc bằng VOICEVOX…")
            wav, sdur, timings = voice.from_voicevox(sl, out, s.voicevox_url, v.get("speaker", 3), v.get("speed", 1.1))
            wav = wav.replace(out / "voice_shared.wav")
            line_spans = [(a, b) for a, b, _ in timings]
            words, stats = None, None
            report["timing_source"] = "voicevox"
        else:
            log("① Xử lý giọng đọc chung" + (f" (lọc tạp âm: {level})" if level != "off" else "") + "…")
            wav, sdur = voice.from_file(shared_src, out, level, s.models_dir, name="voice_shared.wav")
            log("② Nhận diện giọng đọc chung để biết mỗi câu nằm ở đâu (lần đầu tải model Whisper ~1,6 GB)…")
            key = _key("voice", _file_key(shared_src), level, lang, *sl)
            asr = _cached_asr(cache, key, lambda: transcribe(wav, lang, s.whisper_model_mlx, s.whisper_model_fw,
                                                              "".join(sl)[:200]))
            (out / "transcript.txt").write_text(asr.get("text", ""), encoding="utf-8")
            words = asr["words"]
            flat = [u for i in from_shared for u in units[i]]
            stats = []
            uspans = align.align_lines(flat, words, sdur, stats)
            line_spans, k = [], 0
            for i in from_shared:                      # a scene's line = its first to its last caption
                m = len(units[i])
                line_spans.append((uspans[k][0], uspans[k + m - 1][1]))
                k += m
            report["timing_source"] = asr.get("backend", "whisper")
        bounds = align.scene_bounds([(a, b, "") for a, b in line_spans], sdur)
        k = 0
        for j, i in enumerate(from_shared):
            a, b = bounds[j]
            m = len(units[i])
            info = {"wav": wav, "a": a, "b": b, "line": line_spans[j]}
            if words is not None:
                info["words"] = [{"word": w["word"], "start": float(w["start"]) - a, "end": float(w["end"]) - a}
                                 for w in words if a <= (float(w["start"]) + float(w["end"])) / 2 < b]
                info["match"] = _match(units[i], stats[k:k + m])
            k += m
            shared[i] = info
        report["shared_voice"] = {"file": v.get("path") or "voicevox", "seconds": round(sdur, 2)}

    # ② scene by scene: sound, picture, captions
    cut_cfg = job.get("cut", {})
    opt = cleanup.CutOptions(max_gap=cut_cfg.get("max_gap", 0.35))
    cut_pauses = cut_cfg.get("pauses", True)
    whisper_ok = True
    t = 0.0
    shots: list[Shot] = []
    cues: list[Cue] = []
    pieces: list[Path] = []
    rows = []
    for i, sc in enumerate(scenes):
        clip = job_dir / sc["video"]
        is_video = media.kind(clip) == "video"
        clip_sound = is_video and media.has_audio(clip)
        row = {"index": i + 1, "text": sc["text"], "video": sc["video"], "voice": sc.get("voice") or None,
               "captions": len(units[i])}
        warns: list[str] = []
        words = None
        match = None

        def clip_words():
            """The clip's own speech, transcribed once and cached (fillers kept in the prompt)."""
            ckey = _key("clip", _file_key(clip), lang)
            return _cached_asr(cache, ckey, lambda: transcribe(
                media.extract_audio(clip, cache / f"_clip_{i + 1}.wav"), lang, s.whisper_model_mlx,
                s.whisper_model_fw, cleanup.FILLER_PROMPT + sc["text"][:120]))["words"]

        # -- sound: own voice / part of the shared voice / the clip's own sound / silence
        if own[i]:
            src = job_dir / sc["voice"]
            log(f"③ Cảnh {i + 1}/{n}: xử lý giọng riêng {src.name}"
                + (f" (lọc tạp âm: {level})" if level != "off" else "") + "…")
            wav, need = voice.from_file(src, parts, level, s.models_dir, name=f"{i:03}_voice.wav")
            speech = (0.0, need)
            if whisper_ok:
                try:
                    key = _key("svoice", _file_key(src), level, lang, sc["text"].strip())
                    words = _cached_asr(cache, key, lambda: transcribe(wav, lang, s.whisper_model_mlx,
                                                                        s.whisper_model_fw, sc["text"][:200]))["words"]
                    if words:
                        speech = (max(0.0, words[0]["start"] - 0.1), min(need, words[-1]["end"] + 0.2))
                except Exception as e:             # no Whisper: captions are spread by length instead
                    whisper_ok = False
                    log(f"   ⚠ Không nhận diện được giọng ({e}); phụ đề chia theo độ dài câu")
            row["audio"] = "voice"
            row["line"] = [round(t + speech[0], 2), round(t + speech[1], 2)]
            pieces.append(wav)
        elif i in shared:
            info = shared[i]
            wav = voice.cut(info["wav"], info["a"], info["b"], parts / f"{i:03}_shared.wav")
            need = media.duration(wav)
            ls, le = info["line"]
            speech = (max(0.0, ls - info["a"]), min(need, le - info["a"]))
            words = info.get("words")
            row["audio"] = "shared"
            row["line"] = [round(t + speech[0], 2), round(t + speech[1], 2)]
            if "match" in info:
                row["match"] = round(info["match"], 2)
                if info["match"] < 0.4:
                    speech = (0.0, need)               # where the line is was only guessed: use the whole scene
                    warns.append(f"không tìm thấy câu này trong giọng đọc chung (khớp {info['match']:.0%}), thời "
                                 "gian chỉ là ước lượng: kiểm tra thứ tự cảnh và chữ có giống lời đọc không")
            pieces.append(wav)
        else:
            row["audio"] = "clip" if clip_sound else "silent"
            need = speech = None                       # set below, from the clip

        # -- picture
        fitted = None
        if is_video:
            cdur = media.duration(clip)
            row["clip_seconds"] = round(cdur, 2)
            if sc.get("cut", True) and clip_sound:
                log(f"③ Cảnh {i + 1}/{n}: tìm đoạn vấp, khoảng lặng trong {clip.name}…")
                cw = clip_words()
                res = cleanup.keep_ranges(cw, cdur, opt, cut_pauses)
                # (voiced scene) clip too short once pauses are cut: a little slow motion is fine (≥ 0.85x),
                # beyond that keep the pauses (fillers and stutters are still cut)
                if need is not None and res.ranges and res.kept < need * 0.85 and cut_pauses:
                    loose = cleanup.keep_ranges(cw, cdur, opt, cut_pauses=False)
                    if loose.kept > res.kept:
                        res = loose
                        row["kept_pauses"] = True
                if not res.ranges:
                    res = cleanup.CutResult(cdur, [(0.0, cdur)], res.removed)
                    warns.append("cả clip chỉ toàn từ đệm, đã giữ nguyên clip")
                row["removed"] = res.removed
                row["speech"] = res.speech
            else:
                cw = None
                res = cleanup.CutResult(cdur, [(0.0, cdur)], [], speech=False)
                log(f"③ Cảnh {i + 1}/{n}: giữ nguyên clip {clip.name}"
                    + ("" if sc.get("cut", True) else " (đã tắt tự cắt)"))

            if need is None:
                # the clip's own sound is this scene's sound: play what is kept, at normal speed
                fitted = cleanup.Fit([(a, b - a) for a, b in res.ranges], 1.0)
                if clip_sound:
                    log(f"   Cảnh {i + 1}: không có giọng đọc, dùng tiếng gốc của clip")
                    wav = voice.from_ranges(clip, res.ranges, parts / f"{i:03}_clip.wav", level, s.models_dir)
                    need = media.duration(wav)
                    if cw is None and whisper_ok:
                        try:
                            cw = clip_words()
                        except Exception as e:
                            whisper_ok = False
                            log(f"   ⚠ Không nhận diện được tiếng clip ({e}); phụ đề chia theo độ dài câu")
                    words = remap_words(cw, res.ranges) if cw else None
                else:
                    need = res.kept
                    wav = voice.silence(need, parts / f"{i:03}_silent.wav")
                    warns.append("cảnh không có giọng đọc và clip không có tiếng: cảnh im lặng")
                speech = (0.0, need)
                row["line"] = [round(t, 2), round(t + need, 2)]
                pieces.append(wav)
            else:
                fitted = cleanup.fit(res.ranges, need)
                if fitted.speed < 0.8 and res.speech:
                    wider = cleanup.widen(res, need)
                    if wider != res.ranges:
                        res = cleanup.CutResult(res.clip_dur, wider, res.removed, res.speech)
                        fitted = cleanup.fit(wider, need)
                        row["widened"] = True    # used the silent lead-in / tail to avoid heavy slow motion
                if fitted.note:
                    warns.append(fitted.note)
            row["kept"] = res.ranges
            row["kept_seconds"] = round(res.kept, 2)
            row["used"] = [[round(p, 3), round(d, 3)] for p, d in fitted.pieces]
            row["speed"] = round(fitted.speed, 3)
        else:
            log(f"③ Cảnh {i + 1}/{n}: ảnh tĩnh {clip.name}")
            if need is None:                           # still image, no voice: long enough to read
                need = max(MIN_SILENT, 0.6 + READ_SEC * len(subtitles.clean_display(lines[i])))
                speech = (0.0, need)
                row["line"] = [round(t, 2), round(t + need, 2)]
                pieces.append(voice.silence(need, parts / f"{i:03}_silent.wav"))
                warns.append("ảnh tĩnh không có giọng đọc: cảnh im lặng")

        # -- captions: the script's own sentences, timed to this scene's sound
        sc_cues, m = _scene_cues(units[i], t, need, speech, words if row["audio"] != "silent" else None)
        cues += sc_cues
        if m is not None and row["audio"] in ("voice", "clip") and m < 0.4:
            what = "giọng riêng" if row["audio"] == "voice" else "tiếng trong clip"
            warns.append(f"{what} của cảnh này nghe không giống lời thoại (khớp {m:.0%}): kiểm tra đã gắn đúng file chưa")
        if m is not None and "match" not in row:
            row["match"] = round(m, 2)
        if need < 0.8:
            warns.append(f"cảnh chỉ dài {need:.1f}s")

        row.update(start=round(t, 2), end=round(t + need, 2), seconds=round(need, 2))
        if warns:
            row["warning"] = " · ".join(warns)
            log(f"   ⚠ Cảnh {i + 1}: {row['warning']}")
        # a clip whose sound already is the scene's sound is muted on the picture track (no echo)
        shots += scene_shots(clip, t, t + need, fitted, 0.0 if row["audio"] == "clip" else None)
        rows.append(row)
        t += need

    # ③ one voice track for the whole video
    log("Ghép âm thanh các cảnh…")
    voice_wav = voice.join(pieces, out / "voice.wav")
    voice_dur = media.duration(voice_wav)
    report["voice"] = {"file": str(voice_wav), "seconds": round(voice_dur, 2), "denoise": level,
                       "sources": {k: sum(r["audio"] == k for r in rows) for k in ("voice", "shared", "clip", "silent")}}

    edited = out / "captions.edited.srt"
    if edited.exists():
        log("   Dùng phụ đề bạn đã sửa (captions.edited.srt)")
        cues = subtitles.parse_srt(edited.read_text(encoding="utf-8"))
        report["captions_source"] = "captions.edited.srt"
    else:
        cues = _tidy(cues, voice_dur)
        report["captions_source"] = "script + voice timing"

    report["scenes"] = rows
    report["shots"] = len(shots)
    return _finish(job, job_dir, s, mode, shots, voice_wav, voice_dur, cues, report, log, t0, out,
                   clip_volume=float(job.get("clip_volume", 0.0)))
