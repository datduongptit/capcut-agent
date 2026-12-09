"""Japanese subtitle cues: one meaningful sentence per cue, SRT and ASS output.

Rules for Japanese short-form captions:
- one cue = one sentence (ends at 。！？); there is no character limit to set
- a sentence too long for two lines on screen is split into clauses at 、 (or, failing that,
  after a particle), so every cue still reads as a meaningful phrase
- line breaks are added only when drawing, at natural points, for the frame being drawn:
  the same cue is one line on 16:9 and two lines on 9:16
- drop the trailing 。 for display (common in JP captions); keep ！？
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

SENT_END = "。！？!?"
SOFT_BREAK = "、，,…"
CLOSERS = "」』）)】"


@dataclass
class Cue:
    start: float
    end: float
    text: str


def clean_display(text: str) -> str:
    t = re.sub(r"\s+", "", text.strip())  # Japanese captions: no spaces
    return t.rstrip("。.、,")


def split_japanese(text: str, max_chars: int = 16) -> list[str]:
    """Split one line of Japanese into caption-sized pieces at natural boundaries."""
    text = re.sub(r"\s+", "", text.strip())
    if not text:
        return []
    # 1) sentences
    parts, buf = [], ""
    for i, ch in enumerate(text):
        buf += ch
        nxt = text[i + 1] if i + 1 < len(text) else ""
        if ch in SENT_END and nxt not in CLOSERS and nxt not in SENT_END:
            parts.append(buf)
            buf = ""
    if buf:
        parts.append(buf)
    out: list[str] = []
    for p in parts:
        while len(clean_display(p)) > max_chars:
            cut = _best_cut(p, max_chars)
            out.append(p[: cut + 1])
            p = p[cut + 1:]
        if p:
            out.append(p)
    return [x for x in out if clean_display(x)]


def split_sentences(text: str) -> list[str]:
    """One piece per sentence. Closing brackets stay with their sentence."""
    text = re.sub(r"\s+", "", text.strip())
    parts, buf = [], ""
    for i, ch in enumerate(text):
        buf += ch
        nxt = text[i + 1] if i + 1 < len(text) else ""
        if ch in SENT_END and nxt not in CLOSERS and nxt not in SENT_END:
            parts.append(buf)
            buf = ""
    if buf:
        parts.append(buf)
    return [p for p in parts if clean_display(p)]


def caption_units(text: str, max_len: int = 32) -> list[str]:
    """Caption pieces of a script line: its sentences; a sentence longer than `max_len` characters
    (more than about two lines on screen) is split into clauses at 、 or after a particle."""
    out: list[str] = []
    for sent in split_sentences(text):
        out += split_japanese(sent, max_len) if len(clean_display(sent)) > max_len else [sent]
    return [x for x in out if clean_display(x)]


# Hiragino Sans in libass: a Japanese character is about 0.74 × the font size wide
GLYPH_W = 0.74
CAPCUT_LINE_W = 0.82     # CapCut text box width (share of the frame), see draft.TextLook


def font_px(width: int, height: int, size: float = 11.0) -> float:
    """Caption font size in pixels: CapCut size 11 ≈ 7.5 % of the frame's short side."""
    return 0.0745 * min(width, height) * size / 11.0


def line_chars(width: int, height: int, size: float = 11.0, usable: float = 0.88) -> int:
    """How many Japanese characters fit on one caption line of this frame."""
    return max(6, int(width * usable / (font_px(width, height, size) * GLYPH_W)))


def cue_max_len(width: int, height: int, size: float = 11.0) -> int:
    """Longest cue before a sentence is split into clauses: two lines of the CapCut frame."""
    return 2 * line_chars(width, height, size, CAPCUT_LINE_W)


def wrap(text: str, per_line: int) -> list[str]:
    """Balanced lines broken at natural points (after 、, after a particle, before a new word)."""
    if len(text) <= per_line:
        return [text]
    out, p = [], text
    while len(p) > per_line:
        cut = _best_cut(p, per_line)
        out.append(p[: cut + 1])
        p = p[cut + 1:]
    if p:
        out.append(p)
    return out


PARTICLES = "はがをにでともへやか"
NO_START = "ぁぃぅぇぉゃゅょっァィゥェォャュョッー、。！？」』）"


def _is_hira(c: str) -> bool:
    return "ぁ" <= c <= "ゟ"


def _starts_word(c: str) -> bool:
    """Kanji, katakana, latin or digits usually start a new word in Japanese text."""
    return ("一" <= c <= "鿿" or "ァ" <= c <= "ヺ" or c.isascii() and c.isalnum()
            or c in "「『（(")


def _best_cut(p: str, max_chars: int) -> int:
    """Index to cut after. Pieces stay balanced and within the limit; good break points first:
    after 、 → after a particle that precedes a new word → any hiragana→kanji/katakana boundary."""
    n = len(p)
    pieces = -(-len(clean_display(p)) // max_chars)
    last = min(max_chars, n - 1) - 1
    while True:
        first = max(1, n - (pieces - 1) * max_chars - 1)   # the rest must still fit in pieces-1 lines
        if first <= last - 3 or pieces > n:              # leave some room to find a good break
            break
        pieces += 1
    target = -(-n // pieces)
    best = None
    for i in range(first, last + 1):
        nxt = p[i + 1]
        if nxt in NO_START:
            continue
        if p[i] in SOFT_BREAK:
            score = 0
        elif p[i] in PARTICLES and _starts_word(nxt):
            score = 1
        elif _is_hira(p[i]) and _starts_word(nxt):
            score = 2
        else:
            continue
        key = (score, abs(i + 1 - target))
        if best is None or key < best[0]:
            best = (key, i)
    if best:
        return best[1]
    i = max(first, min(target, last + 1) - 1)
    while i < last and p[i + 1] in NO_START:
        i += 1
    return i


def words_to_cues(words: list[dict], max_len: int = 32, max_dur: float = 6.0,
                  gap_break: float = 0.6, min_dur: float = 0.6) -> list[Cue]:
    """Turn Whisper word timestamps ({word,start,end}) into cues.

    Each token's time is spread over its characters, the text is cut into sentences (punctuation or a
    pause longer than `gap_break`), a long sentence is split into clauses (`caption_units`),
    and every piece takes the time of its own characters."""
    chars: list[tuple[str, float, float]] = []
    for w in words:
        token = re.sub(r"\s+", "", str(w.get("word", "")))
        if not token:
            continue
        ws, we = float(w["start"]), float(w["end"])
        step = max(we - ws, 0.01) / len(token)
        chars += [(ch, ws + k * step, ws + (k + 1) * step) for k, ch in enumerate(token)]

    groups, cur = [], []
    for i, c in enumerate(chars):
        if cur and (c[1] - cur[-1][2] > gap_break or c[1] - cur[0][1] > max_dur * 3):
            groups.append(cur)
            cur = []
        cur.append(c)
        nxt = chars[i + 1][0] if i + 1 < len(chars) else ""
        if c[0] in SENT_END and nxt not in CLOSERS and nxt not in SENT_END:
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)

    cues: list[Cue] = []
    for g in groups:
        pos = 0
        for piece in caption_units("".join(ch for ch, _, _ in g), max_len):
            span = g[pos:pos + len(piece)]
            pos += len(piece)
            if span and clean_display(piece):
                cues.append(Cue(span[0][1], max(span[-1][2], span[0][1] + min_dur), clean_display(piece)))
    # no overlaps; close tiny gaps so captions do not flicker
    for x, y in zip(cues, cues[1:]):
        if y.start - x.end < 0.25:
            x.end = y.start
        x.end = min(x.end, y.start)
    return cues


def lines_to_cues(lines: list[tuple[float, float, str]], max_len: int = 32) -> list[Cue]:
    """Known per-line timing (e.g. TTS output): one cue per sentence, the line's time shared by length."""
    cues: list[Cue] = []
    for s, e, text in lines:
        pieces = caption_units(text, max_len)
        total = sum(len(clean_display(p)) for p in pieces) or 1
        t = s
        for p in pieces:
            d = (e - s) * len(clean_display(p)) / total
            cues.append(Cue(t, t + d, clean_display(p)))
            t += d
    return cues


def _ts_srt(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def write_srt(cues: list[Cue], path: Path) -> Path:
    blocks = [f"{i}\n{_ts_srt(c.start)} --> {_ts_srt(c.end)}\n{c.text}\n" for i, c in enumerate(cues, 1)]
    path.write_text("\n".join(blocks), encoding="utf-8")
    return path


def _ts_ass(t: float) -> str:
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02}:{s:02}.{cs:02}"


def write_ass(cues: list[Cue], path: Path, width: int, height: int, font: str = "Hiragino Sans",
              size: float = 11.0, pos_y: float = -0.55) -> Path:
    """ASS file for the ffmpeg render (burned-in captions, white text with black outline).
    Same size and place as the CapCut captions: `size` in CapCut units, `pos_y` the text centre
    (0 = middle of the frame, -1 = bottom edge). Lines are broken here, for this frame's width."""
    fs = font_px(width, height, size)
    per_line = line_chars(width, height, size)
    x, y = width // 2, round(height / 2 * (1 - pos_y))
    head = (
        "[Script Info]\nScriptType: v4.00+\n"
        f"PlayResX: {width}\nPlayResY: {height}\nWrapStyle: 2\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{font},{round(fs)},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,"
        f"-1,0,0,0,100,100,0,0,1,{max(2, round(fs / 12))},0,5,0,0,0,128\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    place = "{\\an5\\pos(%d,%d)}" % (x, y)          # text centre at the same spot as in CapCut
    br = "\\N"                                       # ASS line break
    ev = "".join(f"Dialogue: 0,{_ts_ass(c.start)},{_ts_ass(c.end)},Default,,0,0,0,,"
                 f"{place}{br.join(wrap(c.text, per_line))}\n" for c in cues)
    path.write_text(head + ev, encoding="utf-8")
    return path


def parse_srt(text: str) -> list[Cue]:
    """Read an SRT back (used when a human or Claude corrected the captions)."""
    def secs(ts: str) -> float:
        h, m, rest = ts.strip().replace(".", ",").split(":")
        s, ms = rest.split(",")
        return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000
    cues = []
    for block in re.split(r"\n\s*\n", text.strip().replace("\r\n", "\n")):
        lines = [l for l in block.split("\n") if l.strip()]
        idx = next((i for i, l in enumerate(lines) if "-->" in l), None)
        if idx is None:
            continue
        a, b = lines[idx].split("-->")
        body = "".join(lines[idx + 1:]).strip()
        if body:
            cues.append(Cue(secs(a), secs(b), body))
    return cues
