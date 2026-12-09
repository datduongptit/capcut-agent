"""Run: python -m pytest -q   (no CapCut or Whisper needed: uses synthetic media and a fake drafts folder)"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from capcut_agent import draft, media, subtitles
from capcut_agent.config import Settings
from capcut_agent.pipeline import run_job

FF = shutil.which("ffmpeg")


def test_split_japanese_respects_limit_and_punctuation():
    parts = subtitles.split_japanese("実は、豆の挽き方ひとつで味は大きく変わります。今日は三つ紹介します！", 16)
    assert all(len(subtitles.clean_display(p)) <= 16 for p in parts)
    assert parts[0] == "実は、豆の挽き方ひとつで"            # balanced, cut after a particle, not mid-word
    assert subtitles.clean_display("変わります。") == "変わります"


def test_words_to_cues_breaks_on_sentence_and_gap():
    words = [{"word": w, "start": i * 0.2, "end": i * 0.2 + 0.18} for i, w in enumerate("こんにちは。")]
    words += [{"word": "次", "start": 3.0, "end": 3.2}, {"word": "へ", "start": 3.2, "end": 3.4}]
    cues = subtitles.words_to_cues(words)
    assert [c.text for c in cues] == ["こんにちは", "次へ"]
    assert cues[0].end <= cues[1].start


def test_srt_round_trip(tmp_path):
    cues = [subtitles.Cue(0, 1.5, "一つ目"), subtitles.Cue(1.5, 3.25, "二つ目")]
    f = subtitles.write_srt(cues, tmp_path / "a.srt")
    back = subtitles.parse_srt(f.read_text(encoding="utf-8"))
    assert [(c.text, round(c.end, 2)) for c in back] == [("一つ目", 1.5), ("二つ目", 3.25)]


@pytest.fixture
def job(tmp_path):
    if not FF:
        pytest.skip("ffmpeg missing")
    j = tmp_path / "workspace" / "demo"
    (j / "visuals").mkdir(parents=True)
    run = lambda *a: subprocess.run([FF, "-y", "-loglevel", "error", *a], check=True)
    run("-f", "lavfi", "-i", "testsrc=size=1280x720:rate=30", "-frames:v", "1", str(j / "visuals/01.png"))
    run("-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30", "-t", "2", str(j / "visuals/02.mp4"))
    run("-f", "lavfi", "-i", "sine=frequency=300:duration=7", str(j / "voice.wav"))
    (j / "script.txt").write_text("一行目です。\n二行目です。\n", encoding="utf-8")
    (j / "job.json").write_text(json.dumps({"name": "demo", "capcut": {"write": "new"}}), encoding="utf-8")
    (j / "output").mkdir()
    # captions already corrected → the pipeline must not need Whisper
    subtitles.write_srt([subtitles.Cue(0, 3, "一行目です"), subtitles.Cue(3, 6.5, "二行目です")],
                        j / "output" / "captions.edited.srt")
    return j


def test_full_pipeline_new_mode(job, tmp_path):
    drafts = tmp_path / "drafts"; drafts.mkdir()
    s = Settings(drafts_dir=drafts, workspace=job.parent, capcut_app=tmp_path / "none.app")
    rep = run_job(job, s, "full", log=lambda *_: None)
    folder = Path(rep["capcut"]["folder"])
    info = json.loads((folder / "draft_info.json").read_text(encoding="utf-8"))
    assert info == json.loads((folder / "draft_content.json").read_text(encoding="utf-8"))
    kinds = sorted(t["type"] for t in info["tracks"])
    assert kinds == ["audio", "text", "video"]
    texts = [t for t in info["tracks"] if t["type"] == "text"][0]["segments"]
    assert len(texts) == 2
    video = [t for t in info["tracks"] if t["type"] == "video"][0]["segments"]
    ends = [(s["target_timerange"]["start"], s["target_timerange"]["duration"]) for s in video]
    assert all(a + d <= b for (a, d), (b, _) in zip(ends, ends[1:]))          # no overlap
    assert abs(sum(d for _, d in ends) - info["duration"]) < 50_000
    assert info["platform"]["os"] == "mac"
    # every media path points inside the project folder (CapCut cannot read ~/Documents without permission)
    paths = [m["path"] for kind in ("videos", "audios") for m in info["materials"][kind]]
    assert paths and all(str(folder / "agent_media") in p for p in paths)
    mp4 = Path(rep["preview_mp4"])
    assert mp4.exists() and abs(media.duration(mp4) - 7) < 0.3


def test_slot_mode_keeps_capcut_identity(job, tmp_path):
    drafts = tmp_path / "drafts"
    slot = drafts / "AGENT_SLOT"
    (slot / "Timelines" / "abc").mkdir(parents=True)
    seed = {"id": "APP-ID-123", "version": 360000, "new_version": "190.0.0",
            "platform": {"os": "mac", "app_version": "9.3.0", "app_source": "cc"},
            "last_modified_platform": {"os": "mac", "app_version": "9.3.0"}, "tracks": [], "materials": {}}
    for f in (slot / "draft_info.json", slot / "Timelines" / "abc" / "draft_info.json"):
        f.write_text(json.dumps(seed), encoding="utf-8")
    (slot / "draft_meta_info.json").write_text(json.dumps({"draft_name": "AGENT_SLOT", "tm_duration": 0}))
    cfg = json.loads((job / "job.json").read_text()); cfg["capcut"] = {"write": "slot", "slot": "AGENT_SLOT"}
    (job / "job.json").write_text(json.dumps(cfg))
    s = Settings(drafts_dir=drafts, workspace=job.parent, capcut_app=tmp_path / "none.app")
    rep = run_job(job, s, "draft", log=lambda *_: None)
    for f in rep["capcut"]["written"]:
        d = json.loads(Path(f).read_text(encoding="utf-8"))
        assert d["id"] == "APP-ID-123" and d["new_version"] == "190.0.0" and len(d["tracks"]) == 3
    assert Path(rep["capcut"]["backup"]).exists()
    meta = json.loads((slot / "draft_meta_info.json").read_text())
    assert meta["tm_duration"] > 6_000_000


def test_slot_found_by_capcut_display_name(job, tmp_path):
    drafts = tmp_path / "drafts"
    slot = drafts / "1208"
    slot.mkdir(parents=True)
    (slot / "draft_info.json").write_text(json.dumps({"id": "X", "tracks": [], "materials": {}}))
    (slot / "draft_meta_info.json").write_text(json.dumps({"draft_name": "AGENT_SLOT"}))
    cfg = json.loads((job / "job.json").read_text()); cfg["capcut"] = {"write": "slot", "slot": "AGENT_SLOT"}
    (job / "job.json").write_text(json.dumps(cfg))
    s = Settings(drafts_dir=drafts, workspace=job.parent, capcut_app=tmp_path / "none.app")
    rep = run_job(job, s, "draft", log=lambda *_: None)
    assert rep["capcut"]["folder"] == str(slot) and rep["capcut"]["project"] == "AGENT_SLOT"
    assert (slot / "agent_media").is_dir()


def test_slot_refuses_encrypted(job, tmp_path):
    drafts = tmp_path / "drafts"; slot = drafts / "AGENT_SLOT"; slot.mkdir(parents=True)
    (slot / "draft_info.json").write_bytes(b"\x8a\x01binary")
    cfg = json.loads((job / "job.json").read_text()); cfg["capcut"] = {"write": "slot", "slot": "AGENT_SLOT"}
    (job / "job.json").write_text(json.dumps(cfg))
    s = Settings(drafts_dir=drafts, workspace=job.parent, capcut_app=tmp_path / "none.app")
    with pytest.raises(RuntimeError, match="mã hoá"):
        run_job(job, s, "draft", log=lambda *_: None)


def test_captions_are_whole_sentences_without_a_char_setting():
    # one cue per sentence, closing brackets stay with their sentence
    assert subtitles.caption_units("こんにちは。私の名前はダットです。「本当？」と聞いた。") == \
        ["こんにちは。", "私の名前はダットです。", "「本当？」と聞いた。"]
    # a sentence too long for two lines is split into clauses at 、
    long = "実は、豆の挽き方ひとつで味は大きく変わりますし、お湯の温度も九十度に保つことがとても大事なんです。"
    parts = subtitles.caption_units(long, 28)
    assert len(parts) == 2 and parts[0].endswith("、") and "".join(parts) == long
    # line breaks depend on the frame: two lines on 9:16, one on 16:9
    cue = "実は豆の挽き方ひとつで味は大きく変わります"
    assert len(subtitles.wrap(cue, subtitles.line_chars(1080, 1920))) == 2
    assert len(subtitles.wrap(cue, subtitles.line_chars(1920, 1080))) == 1
    assert subtitles.wrap(cue, 16) == ["実は豆の挽き方ひとつで", "味は大きく変わります"]


def test_ass_follows_frame_size_and_caption_position(tmp_path):
    cues = [subtitles.Cue(0, 2, "実は豆の挽き方ひとつで味は大きく変わります")]
    v = subtitles.write_ass(cues, tmp_path / "v.ass", 1080, 1920, size=11, pos_y=-0.55).read_text(encoding="utf-8")
    h = subtitles.write_ass(cues, tmp_path / "h.ass", 1920, 1080, size=11, pos_y=0).read_text(encoding="utf-8")
    assert "\\pos(540,1488)" in v and "\\N" in v              # 9:16: lower part, two lines
    assert "\\pos(960,540)" in h and "\\N" not in h           # 16:9 centred: one line
