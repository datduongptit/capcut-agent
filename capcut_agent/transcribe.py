"""Japanese speech-to-text with word timestamps, fully local.

Apple Silicon (M1–M5): mlx-whisper runs on the GPU through Apple's MLX framework.
Elsewhere: faster-whisper on CPU. CapCut's own auto captions are a Pro feature, so we do not use them.
"""
from __future__ import annotations

import platform
from pathlib import Path


def _is_apple_silicon() -> bool:
    return platform.system() == "Darwin" and platform.machine() == "arm64"


def transcribe(audio: Path, language: str = "ja", model_mlx: str = "mlx-community/whisper-large-v3-turbo",
               model_fw: str = "large-v3", prompt: str | None = None) -> dict:
    """Return {"text": str, "words": [{"word", "start", "end"}], "backend": str}.

    `prompt` (e.g. the first lines of your script) helps Whisper spell names and jargon correctly."""
    if _is_apple_silicon():
        try:
            import mlx_whisper
        except ImportError as e:
            raise RuntimeError("mlx-whisper is missing. Run: pip install mlx-whisper") from e
        res = mlx_whisper.transcribe(str(audio), path_or_hf_repo=model_mlx, language=language,
                                     word_timestamps=True, initial_prompt=prompt,
                                     condition_on_previous_text=False)
        words = [{"word": w["word"], "start": w["start"], "end": w["end"]}
                 for seg in res.get("segments", []) for w in seg.get("words", [])]
        return {"text": res.get("text", ""), "words": words, "backend": f"mlx-whisper:{model_mlx}"}

    try:
        from faster_whisper import WhisperModel
    except ImportError as e:
        raise RuntimeError("No Whisper backend. On Apple Silicon: pip install mlx-whisper; "
                           "elsewhere: pip install faster-whisper") from e
    model = WhisperModel(model_fw, device="cpu", compute_type="int8")
    segs, _ = model.transcribe(str(audio), language=language, word_timestamps=True,
                               initial_prompt=prompt, vad_filter=True)
    words, text = [], []
    for s in segs:
        text.append(s.text)
        words += [{"word": w.word, "start": w.start, "end": w.end} for w in (s.words or [])]
    return {"text": "".join(text), "words": words, "backend": f"faster-whisper:{model_fw}"}
