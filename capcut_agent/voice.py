"""External voice. The narration is made outside CapCut (CapCut's own TTS is not used).

Two sources:
- "file":     a recorded or generated audio file you supply (ElevenLabs, a voice actor, your own mic…)
- "voicevox": the free local Japanese TTS engine VOICEVOX (or AivisSpeech, same API) running on this Mac
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
import wave
from pathlib import Path

from . import media


DENOISE_LEVELS = ("off", "light", "strong")


def denoise_filter(level: str = "off", models_dir: Path | None = None) -> str:
    """ffmpeg filter chain that removes background noise (hiss, fan, room hum, street noise).

    light:  FFT noise reduction that learns the noise floor as it goes; keeps the voice natural.
    strong: RNNoise (a small speech AI built into ffmpeg) when its model file is present,
            followed by a light FFT pass; falls back to a stronger FFT pass without the model."""
    if level in (None, "", "off"):
        return ""
    chain = ["highpass=f=80"]                      # rumble, desk knocks, mic handling
    if level == "light":
        chain.append("afftdn=nr=12:nf=-40:tn=1")
    elif level == "strong":
        model = (models_dir / "std.rnnn") if models_dir else None
        if model and model.exists() and media.filter_available("arnndn"):
            esc = str(model).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
            chain += ["aresample=48000", f"arnndn=m='{esc}':mix=0.9", "afftdn=nr=8:nf=-45:tn=1"]
        else:
            chain.append("afftdn=nr=24:nf=-35:tn=1")
    else:
        raise ValueError(f"Unknown denoise level '{level}'. Use one of: {', '.join(DENOISE_LEVELS)}")
    return ",".join(chain)


def from_file(src: Path, out_dir: Path, denoise: str = "off", models_dir: Path | None = None,
              name: str = "voice.wav") -> tuple[Path, float]:
    """Clean and normalise any audio file to 48 kHz WAV: optional noise removal,
    then even loudness (-16 LUFS, the usual level for social video)."""
    out = out_dir / name
    chain = [f for f in (denoise_filter(denoise, models_dir), "loudnorm=I=-16:TP=-1.5:LRA=11") if f]
    media.run([media.need("ffmpeg"), "-y", "-i", str(src), "-vn", "-af", ",".join(chain),
               "-ar", str(RATE), "-ac", str(CHANNELS), "-c:a", "pcm_s16le", str(out)])
    return out, media.duration(out)


RATE, CHANNELS = 48000, 2           # every sound piece uses this format so they join without re-encoding


def cut(src: Path, start: float, end: float, out: Path) -> Path:
    """[start, end] of a voice WAV (sample-exact)."""
    media.run([media.need("ffmpeg"), "-y", "-i", str(src), "-vn",
               "-af", f"atrim=start={start:.6f}:end={end:.6f},asetpts=PTS-STARTPTS",
               "-ar", str(RATE), "-ac", str(CHANNELS), "-c:a", "pcm_s16le", str(out)])
    return out


def from_ranges(src: Path, ranges: list[tuple[float, float]], out: Path, denoise: str = "off",
                models_dir: Path | None = None) -> Path:
    """A clip's own sound, keeping only `ranges` (what is left after cutting fillers and pauses),
    joined with a 5 ms fade at every cut so there are no clicks, then cleaned and normalised like a voice."""
    parts, labels = [], []
    for i, (a, b) in enumerate(ranges):
        fade = min(0.005, (b - a) / 4)
        parts.append(f"[0:a]atrim=start={a:.6f}:end={b:.6f},asetpts=PTS-STARTPTS,"
                     f"afade=t=in:d={fade:.4f},afade=t=out:st={max(0.0, b - a - fade):.6f}:d={fade:.4f}[p{i}]")
        labels.append(f"[p{i}]")
    chain = [f for f in (denoise_filter(denoise, models_dir), "loudnorm=I=-16:TP=-1.5:LRA=11") if f]
    graph = ";".join(parts) + f";{''.join(labels)}concat=n={len(labels)}:v=0:a=1,{','.join(chain)}[a]"
    media.run([media.need("ffmpeg"), "-y", "-i", str(src), "-filter_complex", graph, "-map", "[a]",
               "-ar", str(RATE), "-ac", str(CHANNELS), "-c:a", "pcm_s16le", str(out)])
    return out


def silence(seconds: float, out: Path) -> Path:
    media.run([media.need("ffmpeg"), "-y", "-f", "lavfi", "-i", f"anullsrc=r={RATE}:cl=stereo",
               "-t", f"{seconds:.6f}", "-c:a", "pcm_s16le", str(out)])
    return out


def join(pieces: list[Path], out: Path) -> Path:
    """Play the pieces back to back (all are 48 kHz stereo PCM WAV)."""
    lst = out.with_suffix(".txt")
    lst.write_text("".join(f"file '{p.resolve()}'\n" for p in pieces), encoding="utf-8")
    media.run([media.need("ffmpeg"), "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out)])
    lst.unlink(missing_ok=True)
    return out


def _post(url: str, data: bytes | None = None, ctype: str | None = None, timeout: int = 120) -> bytes:
    req = urllib.request.Request(url, data=data if data is not None else b"", method="POST")
    if ctype:
        req.add_header("Content-Type", ctype)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def voicevox_ok(base_url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{base_url}/version", timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


def from_voicevox(lines: list[str], out_dir: Path, base_url: str, speaker: int = 3,
                  speed: float = 1.1, pause: float = 0.25) -> tuple[Path, float, list[tuple[float, float, str]]]:
    """Synthesize each script line, join them with a short pause.
    Returns the wav, its length, and exact (start, end, text) for every line, so captions need no ASR."""
    if not voicevox_ok(base_url):
        raise RuntimeError(f"VOICEVOX engine is not running at {base_url}. Open the VOICEVOX app first.")
    parts_dir = out_dir / "voice_parts"
    parts_dir.mkdir(parents=True, exist_ok=True)
    timings, t, files = [], 0.0, []
    for i, line in enumerate(l for l in lines if l.strip()):
        q = _post(f"{base_url}/audio_query?" + urllib.parse.urlencode({"text": line, "speaker": speaker}))
        query = json.loads(q)
        query["speedScale"] = speed
        query["postPhonemeLength"] = pause
        wav = _post(f"{base_url}/synthesis?speaker={speaker}", json.dumps(query).encode(), "application/json")
        f = parts_dir / f"{i:03}.wav"
        f.write_bytes(wav)
        with wave.open(str(f)) as w:
            d = w.getnframes() / w.getframerate()
        timings.append((t, t + d - pause * 0.8, line))
        files.append(f)
        t += d
    listfile = parts_dir / "list.txt"
    listfile.write_text("".join(f"file '{f.name}'\n" for f in files), encoding="utf-8")
    joined = out_dir / "voice_raw.wav"
    media.run([media.need("ffmpeg"), "-y", "-f", "concat", "-safe", "0", "-i", str(listfile), "-c", "copy", str(joined)])
    out, dur = from_file(joined, out_dir)
    return out, dur, timings
