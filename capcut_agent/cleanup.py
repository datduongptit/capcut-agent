"""Cut the dead parts out of a talking clip: fillers (えー, えっと, あのー, うーん…), stutters (こ、この…),
long pauses, and the silence before the first word and after the last.

The clip's own speech is transcribed with Whisper (word timestamps; the prompt is written with fillers in
it so Whisper keeps them instead of tidying them away). The words worth keeping become "keep ranges" of
the source clip. Then `fit` picks from those ranges exactly the length the scene needs.

Nothing is cut destructively: in CapCut each kept range is its own segment, so you can drag any cut
open again.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from .align import norm

# always fillers (matched with the long-vowel mark ー kept, katakana folded to hiragana)
STRONG = re.compile(r"^(えー*っ?と+|ええ+と|えー+|え{2,}|あー+|あ{2,}|うー*ん+|うー+|んー+|ん{2,}|おー+|"
                    r"はー+|ふー+|まー+|あのー+|そのー+|um+|uh+|ah+|er+|hmm+|ừm|ờ)$")
# one-sound fillers: only when said on their own (otherwise they are part of a word)
SINGLE = {"え", "あ", "う", "ん", "お", "ま"}
# fillers only when said on their own (あの店 / その時 / まあまあ are real words)
WEAK = {"あの", "その", "まあ", "なんか", "ええ", "こう", "ね", "ねえ", "あのね", "なんていうか"}
FILLER_PROMPT = "えーと、あのー、まあ、うーん、その、えっと。"
_PAUSE_MARK = re.compile(r"[、，,…]$")


@dataclass
class CutOptions:
    max_gap: float = 0.35      # a pause longer than this is cut out
    pad_before: float = 0.08   # keep a breath before a word …
    pad_after: float = 0.15    # … and a little tail after it, so cuts are not abrupt
    min_range: float = 0.25    # shorter kept pieces are dropped (flash frames)
    isolated: float = 0.18     # a pause this long around a weak filler marks it as a filler


@dataclass
class CutResult:
    clip_dur: float
    ranges: list[tuple[float, float]]                     # kept parts of the source, in order
    removed: list[dict] = field(default_factory=list)     # what was cut and why (for the report / UI)
    speech: bool = True

    @property
    def kept(self) -> float:
        return sum(b - a for a, b in self.ranges)


def _raw_key(raw: str) -> str:
    t = unicodedata.normalize("NFKC", raw).lower()
    t = re.sub(r"[\s、。，．,.!！?？…・「」（）()~〜]", "", t).replace("-", "ー").replace("～", "ー")
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in t)


def _isolated(words: list[dict], i: int, gap: float) -> bool:
    w = words[i]
    before = w["start"] - words[i - 1]["end"] if i > 0 else gap
    after = words[i + 1]["start"] - w["end"] if i + 1 < len(words) else gap
    marked = bool(_PAUSE_MARK.search(w["word"].strip()))
    return (before >= gap or i == 0) and (after >= gap or marked or i + 1 == len(words))


def classify(words: list[dict], opt: CutOptions = CutOptions()) -> list[str | None]:
    """For each word: None to keep it, or the reason it is cut ("filler" / "stutter")."""
    why: list[str | None] = [None] * len(words)
    keys = [norm(w["word"]) for w in words]
    for i, (w, k) in enumerate(zip(words, keys)):
        raw = w["word"].strip()
        if not k:
            continue
        rk = _raw_key(raw)
        if STRONG.match(rk):
            why[i] = "filler"
        elif rk in SINGLE and (_isolated(words, i, 0.15) or _PAUSE_MARK.search(raw)):
            why[i] = "filler"
        elif k in WEAK and _isolated(words, i, opt.isolated):
            why[i] = "filler"
        elif i + 1 < len(words) and keys[i + 1] and len(k) <= 3:
            gap = words[i + 1]["start"] - w["end"]
            broken = gap >= 0.12 or bool(_PAUSE_MARK.search(raw))
            # "こ、この" or "この この": the first try is cut, the clean take is kept
            if broken and keys[i + 1].startswith(k):
                why[i] = "stutter"
    return why


def keep_ranges(words: list[dict], clip_dur: float, opt: CutOptions = CutOptions(),
                cut_pauses: bool = True) -> CutResult:
    """Kept parts of the clip. `cut_pauses=False` only removes fillers/stutters and the lead-in/tail."""
    words = [w for w in words if w.get("end", 0) > w.get("start", 0) and norm(w.get("word", ""))]
    words.sort(key=lambda w: w["start"])
    if not words:
        return CutResult(clip_dur, [(0.0, clip_dur)], [], speech=False)
    why = classify(words, opt)
    removed = [{"start": round(w["start"], 2), "end": round(w["end"], 2), "text": w["word"].strip(), "why": r}
               for w, r in zip(words, why) if r]

    # group kept words: a cut word or (optionally) a long pause starts a new range
    groups: list[list[dict]] = []
    cur: list[dict] = []
    for w, r in zip(words, why):
        if r:
            if cur:
                groups.append(cur)
                cur = []
            continue
        if cur and cut_pauses and w["start"] - cur[-1]["end"] > opt.max_gap:
            removed.append({"start": round(cur[-1]["end"], 2), "end": round(w["start"], 2), "text": "", "why": "pause"})
            groups.append(cur)
            cur = []
        cur.append(w)
    if cur:
        groups.append(cur)
    if not groups:                                     # the whole clip was fillers
        return CutResult(clip_dur, [], removed)

    cut_words = [w for w, r in zip(words, why) if r]
    ranges: list[tuple[float, float]] = []
    for g in groups:
        a = max(0.0, g[0]["start"] - opt.pad_before)
        b = min(clip_dur, g[-1]["end"] + opt.pad_after)
        # never let the padding reach into a filler we just cut
        for c in cut_words:
            if c["end"] <= g[0]["start"] and c["end"] > a:
                a = c["end"]
            if c["start"] >= g[-1]["end"] and c["start"] < b:
                b = c["start"]
        if ranges and a <= ranges[-1][1]:             # touching ranges merge
            ranges[-1] = (ranges[-1][0], max(b, ranges[-1][1]))
        else:
            ranges.append((a, b))
    ranges = [(a, b) for a, b in ranges if b - a >= opt.min_range] or ranges
    return CutResult(clip_dur, [(round(a, 3), round(b, 3)) for a, b in ranges],
                     sorted(removed, key=lambda r: r["start"]))


def widen(res: CutResult, target: float) -> list[tuple[float, float]]:
    """When the kept speech is too short for the scene, give back footage that holds no filler:
    first the tail after the last word, then the lead-in before the first word."""
    rs = list(res.ranges)
    if not rs:
        return rs
    bad = [(r["start"], r["end"]) for r in res.removed if r["why"] != "pause"]
    clear = lambda a, b: not any(x < b and y > a for x, y in bad)
    if res.kept < target and clear(rs[-1][1], res.clip_dur):
        rs[-1] = (rs[-1][0], res.clip_dur)
    if sum(b - a for a, b in rs) < target and clear(0.0, rs[0][0]):
        rs[0] = (0.0, rs[0][1])
    return rs


@dataclass
class Fit:
    pieces: list[tuple[float, float]]   # (source start, source length), played back to back
    speed: float                        # 1.0 = normal; < 1 = slowed down to fill the scene
    note: str = ""


def fit(ranges: list[tuple[float, float]], target: float, min_speed: float = 0.5) -> Fit:
    """Take `target` seconds of screen time from the kept ranges, in order.
    Longer than needed → the end is trimmed. Shorter → played slightly slower (never below min_speed)."""
    total = sum(b - a for a, b in ranges)
    if total <= 0.01:
        raise ValueError("nothing left to show")
    if total >= target - 1e-3:
        pieces, need = [], target
        for a, b in ranges:
            if need <= 1e-3:
                break
            d = min(b - a, need)
            pieces.append((a, d))
            need -= d
        # a sliver at the end would flash on screen: drop it and play the rest a touch slower
        if len(pieces) > 1 and pieces[-1][1] < 0.35:
            rest = sum(d for _, d in pieces[:-1])
            if target / rest <= 1.15:
                return Fit(pieces[:-1], round(rest / target, 4))
        return Fit(pieces, 1.0)
    speed = total / target
    note = ""
    if speed < 0.8:
        note = (f"clip chỉ còn {total:.1f}s dùng được, cảnh cần {target:.1f}s: "
                f"đã làm chậm {speed:.2f}x. Nên thay clip dài hơn")
    elif speed < 0.97:
        note = f"clip ngắn hơn câu thoại một chút, làm chậm nhẹ {speed:.2f}x"
    return Fit([(a, b - a) for a, b in ranges], speed, note)
