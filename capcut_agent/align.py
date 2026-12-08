"""Find when each script line is spoken in the voice file, so every scene lasts exactly as long as its line.

How: Whisper gives the voice text with timestamps. The script and the transcript are compared character
by character (Japanese has no spaces, and Whisper may write a word in kanji where the script used kana,
so a fuzzy character match is used). Every script character that matches gets the time it was spoken;
each line runs from its first matched character to its last. Lines with no match are placed in between
their neighbours, in proportion to their length.
"""
from __future__ import annotations

import difflib
import re
import unicodedata

CHAR_SEC = 0.12   # typical time per kana/kanji in Japanese narration
_DROP = re.compile(r"[\s、。，．,.!！?？…・「」『』（）()\[\]【】〜~ー―\-—:：;；\"'“”‘’]")


def norm(text: str) -> str:
    """Characters that carry speech: width-normalised, punctuation and long-vowel marks removed,
    katakana folded to hiragana (Whisper often writes the same word in the other script)."""
    t = unicodedata.normalize("NFKC", text).lower()
    t = _DROP.sub("", t)
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in t)


def _char_times(words: list[dict]) -> tuple[str, list[tuple[float, float]]]:
    chars, times = [], []
    for w in words:
        n = norm(w.get("word", ""))
        if not n:
            continue
        s, e = float(w["start"]), float(w["end"])
        step = max(e - s, 0.0) / len(n)
        for i, c in enumerate(n):
            chars.append(c)
            times.append((s + i * step, s + (i + 1) * step))
    return "".join(chars), times


def align_lines(lines: list[str], words: list[dict], total: float,
                stats: list | None = None) -> list[tuple[float, float, str]]:
    """Return (start, end, line) for every script line, in order, inside [0, total].
    If `stats` is a list, it receives, per line, the share of its characters heard in the voice (0–1);
    0 means the line was not found and its time was guessed."""
    lines = [l for l in lines]
    if not lines:
        return []
    keys = [norm(l) for l in lines]
    script = "".join(keys)
    owner = [i for i, k in enumerate(keys) for _ in k]
    trans, times = _char_times(words)

    spans: list[tuple[float, float] | None] = [None] * len(lines)
    hits = [0] * len(lines)
    if script and trans:
        sm = difflib.SequenceMatcher(None, script, trans, autojunk=False)
        first: dict[int, float] = {}
        last: dict[int, float] = {}
        first_k: dict[int, int] = {}
        last_k: dict[int, int] = {}
        line_start = [sum(len(k) for k in keys[:i]) for i in range(len(keys))]
        for a, b, size in sm.get_matching_blocks():
            for k in range(size):
                li = owner[a + k]
                s, e = times[b + k]
                first.setdefault(li, s)
                first_k.setdefault(li, a + k - line_start[li])
                last[li] = e
                last_k[li] = a + k - line_start[li]
                hits[li] += 1
        for i, k in enumerate(keys):
            # a line counts as found only if a fair share of it matched (avoids one stray kana)
            if i in first and hits[i] >= max(1, len(k) // 4):
                # unmatched characters at the edges (珈琲 vs コーヒー) were still spoken: widen a little
                spans[i] = (first[i] - first_k[i] * CHAR_SEC, last[i] + (len(k) - 1 - last_k[i]) * CHAR_SEC)

    # keep the found spans in order (a bad match must not jump backwards)
    prev_end = 0.0
    for i, sp in enumerate(spans):
        if sp is None:
            continue
        s0 = max(sp[0], prev_end)
        if sp[1] <= s0 + 0.05 or sp[0] < prev_end - 1.0:
            spans[i] = None
            continue
        spans[i] = (s0, sp[1])
        prev_end = sp[1]
    for i in range(len(spans) - 1):               # a widened end must not run into the next line
        if spans[i] and spans[i + 1] and spans[i][1] > spans[i + 1][0]:
            spans[i] = (spans[i][0], max(spans[i][0] + 0.05, spans[i + 1][0]))

    if stats is not None:
        stats[:] = [0.0 if spans[i] is None else min(1.0, hits[i] / max(len(k), 1))
                    for i, k in enumerate(keys)] if script and trans else [0.0] * len(lines)

    # fill the gaps: share the free time between known neighbours by character count
    weight = [max(len(k), 1) for k in keys]
    i = 0
    while i < len(lines):
        if spans[i] is not None:
            i += 1
            continue
        j = i
        while j < len(lines) and spans[j] is None:
            j += 1
        lo = spans[i - 1][1] if i > 0 else 0.0
        hi = spans[j][0] if j < len(lines) else total
        hi = max(hi, lo + 0.1 * (j - i))
        w = sum(weight[i:j])
        t = lo
        for k in range(i, j):
            d = (hi - lo) * weight[k] / w
            spans[k] = (t, t + d)
            t += d
        i = j

    out = []
    for (s, e), line in zip(spans, lines):
        s, e = max(0.0, min(s, total)), max(0.0, min(e, total))
        out.append((s, max(e, s + 0.05), line))
    return out


def scene_bounds(spans: list[tuple[float, float, str]], total: float) -> list[tuple[float, float]]:
    """Scene i covers its line plus half of the pauses around it; the scenes tile [0, total] exactly."""
    if not spans:
        return []
    cuts = [0.0]
    for (s0, e0, _), (s1, e1, _) in zip(spans, spans[1:]):
        cuts.append(max(cuts[-1] + 0.2, (e0 + s1) / 2))
    cuts.append(max(total, cuts[-1] + 0.2))
    return list(zip(cuts, cuts[1:]))
