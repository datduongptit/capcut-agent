"""Scene mode, clip cleanup, voice/script alignment and the web API. No CapCut or Whisper needed."""
import io
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from capcut_agent import align, cleanup, media, scenes, voice
from capcut_agent.config import Settings
from capcut_agent.pipeline import run_job

FF = shutil.which("ffmpeg")


def W(seq):
    """[(word, duration, gap_after)] → Whisper-style word list."""
    out, t = [], 0.0
    for w, d, g in seq:
        out.append({"word": w, "start": round(t, 3), "end": round(t + d, 3)})
        t += d + g
    return out


# ---------- cleanup ----------

def test_fillers_stutters_and_pauses_are_cut():
    words = W([("えーと、", 0.6, 0.3), ("今日", 0.3, 0.0), ("は", 0.1, 0.05), ("こ、", 0.15, 0.15),
               ("この", 0.2, 0.0), ("コーヒー", 0.4, 0.9), ("あのー", 0.5, 0.3), ("豆", 0.2, 0.0),
               ("を", 0.1, 0.0), ("紹介", 0.3, 0.0), ("します", 0.3, 0.4)])
    r = cleanup.keep_ranges(words, 8.0)
    cut = {(x["text"], x["why"]) for x in r.removed}
    assert ("えーと、", "filler") in cut and ("こ、", "stutter") in cut and ("あのー", "filler") in cut
    # no kept range overlaps a cut filler/stutter
    for x in r.removed:
        if x["why"] != "pause":
            assert all(b <= x["start"] + 1e-6 or a >= x["end"] - 1e-6 for a, b in r.ranges)
    assert r.ranges[0][0] > 0.6                       # lead-in filler gone


def test_real_words_are_not_mistaken_for_fillers():
    # あ|り|が|と|う glued together, は as a particle before a pause, あの as "that" (あの店)
    assert cleanup.classify(W([("あ", 0.1, 0.0), ("り", 0.1, 0.0), ("が", 0.1, 0.0)])) == [None] * 3
    assert cleanup.classify(W([("今日", 0.3, 0.0), ("は", 0.1, 0.4), ("晴れ", 0.3, 0.0)])) == [None] * 3
    assert cleanup.classify(W([("あの", 0.2, 0.0), ("店", 0.3, 0.0)])) == [None, None]
    assert cleanup.classify(W([("あの", 0.3, 0.4), ("店", 0.3, 0.0)]))[0] == "filler"


def test_clip_without_speech_is_kept_whole():
    r = cleanup.keep_ranges([], 5.0)
    assert r.ranges == [(0.0, 5.0)] and r.speech is False


def test_fit_trims_long_clips_and_slows_short_ones():
    f = cleanup.fit([(1.0, 3.0), (4.0, 6.0)], 3.0)
    assert f.speed == 1.0 and sum(d for _, d in f.pieces) == pytest.approx(3.0)
    f = cleanup.fit([(0.0, 1.8)], 2.0)
    assert f.speed == pytest.approx(0.9) and "chậm" in f.note
    f = cleanup.fit([(0.0, 1.0), (2.0, 2.2)], 1.05)     # a 0.05 s sliver is not shown
    assert len(f.pieces) == 1


def test_widen_gives_back_silent_tail_but_not_fillers():
    words = W([("えーと", 0.5, 0.5), ("豆", 0.3, 0.0), ("です", 0.3, 0.0)])
    r = cleanup.keep_ranges(words, 4.0)
    wide = cleanup.widen(r, 3.5)
    assert wide[-1][1] == 4.0                          # tail returned
    assert wide[0][0] >= 0.5                           # the filler at the start stays cut


# ---------- alignment ----------

def test_align_lines_handles_kanji_kana_differences():
    lines = ["今日はいい天気ですね。", "コーヒーを飲みましょう！", "さあ、始めよう。"]
    ws = W([("今日", 0.3, 0), ("は", 0.1, 0), ("いい", 0.2, 0), ("天気", 0.3, 0), ("ですね", 0.4, 0.5),
            ("珈琲", 0.4, 0), ("を", 0.1, 0), ("飲み", 0.3, 0), ("ましょう", 0.4, 0.6), ("さあ", 0.3, 0.1),
            ("始めよう", 0.5, 0.3)])
    sp = align.align_lines(lines, ws, 5.5)
    assert [round(s, 1) for s, _, _ in sp] == [0.0, 2.0, 3.6]
    assert all(a[1] <= b[0] for a, b in zip(sp, sp[1:]))
    bounds = align.scene_bounds(sp, 5.5)
    assert bounds[0][0] == 0 and bounds[-1][1] == 5.5
    assert all(abs(a[1] - b[0]) < 1e-9 for a, b in zip(bounds, bounds[1:]))


def test_align_without_transcript_shares_time_by_length():
    sp = align.align_lines(["ああ", "いいいい"], [], 6.0)
    assert sp[0][1] == pytest.approx(2.0) and sp[1][1] == pytest.approx(6.0)


# ---------- voice ----------

def test_denoise_levels():
    assert voice.denoise_filter("off") == ""
    assert "afftdn" in voice.denoise_filter("light")
    assert "afftdn" in voice.denoise_filter("strong", Path("/nonexistent"))
    with pytest.raises(ValueError):
        voice.denoise_filter("max")


# ---------- full scene pipeline ----------

def fake_transcribe(audio, lang, *a, **k):
    d = media.duration(Path(audio))
    if d > 7:        # the narration
        ws = [("今日は", 0.3, 0.6), ("コーヒーの", 1.0, 1.6), ("話です", 1.7, 2.3), ("豆を", 3.0, 3.5),
              ("挽きます", 3.5, 4.2), ("おいしい", 5.0, 5.8), ("ですね", 5.8, 6.4)]
    elif d > 5:      # clip 1
        ws = [("えーと、", 0.2, 0.8), ("今日", 1.0, 1.3), ("は", 1.3, 1.4), ("こ、", 1.5, 1.65), ("この", 1.8, 2.0),
              ("話", 2.0, 2.4), ("です", 3.6, 4.0)]
    else:            # clip 2
        ws = [("豆", 0.5, 0.8), ("を", 0.8, 0.9), ("うーん", 1.2, 1.7), ("挽きます", 2.0, 2.6)]
    return {"text": "", "words": [{"word": w, "start": a, "end": b} for w, a, b in ws], "backend": "fake"}


@pytest.fixture
def scene_job(tmp_path, monkeypatch):
    if not FF:
        pytest.skip("ffmpeg missing")
    monkeypatch.setattr(scenes, "transcribe", fake_transcribe)
    j = tmp_path / "ws" / "demo"
    (j / "scenes").mkdir(parents=True)
    run = lambda *a: subprocess.run([FF, "-y", "-loglevel", "error", *a], check=True)
    run("-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30", "-f", "lavfi", "-i", "sine=frequency=500",
        "-t", "6", "-shortest", str(j / "scenes/s1.mp4"))
    run("-f", "lavfi", "-i", "testsrc=size=1080x1920:rate=30", "-f", "lavfi", "-i", "sine=frequency=700",
        "-t", "3", "-shortest", str(j / "scenes/s2.mov"))
    run("-f", "lavfi", "-i", "testsrc=size=1280x720:rate=30", "-frames:v", "1", str(j / "scenes/s3.png"))
    run("-f", "lavfi", "-i", "anoisesrc=a=0.05:d=7.5", "-f", "lavfi", "-i", "sine=frequency=220:duration=7.5",
        "-filter_complex", "amix=inputs=2", str(j / "voice.m4a"))
    job = {"name": "demo", "capcut": {"write": "new"}, "clip_volume": 0.3,
           "voice": {"source": "file", "path": "voice.m4a", "denoise": "light"},
           "scenes": [{"id": "s1", "text": "今日はコーヒーの話です。", "video": "scenes/s1.mp4"},
                      {"id": "s2", "text": "豆を挽きます！", "video": "scenes/s2.mov"},
                      {"id": "s3", "text": "おいしいですね。", "video": "scenes/s3.png"}]}
    (j / "job.json").write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    return j


def test_scene_pipeline_end_to_end(scene_job, tmp_path):
    drafts = tmp_path / "drafts"; drafts.mkdir()
    s = Settings(drafts_dir=drafts, workspace=scene_job.parent, capcut_app=tmp_path / "none.app")
    rep = run_job(scene_job, s, "full", log=lambda *_: None)
    rows = rep["scenes"]
    assert [r["index"] for r in rows] == [1, 2, 3]
    assert rows[0]["start"] == 0 and rows[-1]["end"] == pytest.approx(rep["voice"]["seconds"], abs=0.01)
    assert {x["why"] for x in rows[0]["removed"]} >= {"filler", "stutter"}
    assert any(x["text"] == "うーん" for x in rows[1]["removed"])
    # CapCut: video segments tile the timeline, cut clips use source offsets, clip sound at 30 %
    info = json.loads((Path(rep["capcut"]["folder"]) / "draft_info.json").read_text(encoding="utf-8"))
    vid = [t for t in info["tracks"] if t["type"] == "video"][0]["segments"]
    spans = [(x["target_timerange"]["start"], x["target_timerange"]["duration"]) for x in vid]
    assert spans[0][0] == 0 and all(a + d == b for (a, d), (b, _) in zip(spans, spans[1:]))
    assert abs(spans[-1][0] + spans[-1][1] - info["duration"]) < 50_000
    assert vid[0]["source_timerange"]["start"] > 0                 # the leading "えーと" is skipped
    assert all(x["volume"] == pytest.approx(0.3) for x in vid[:-1])
    # captions use the script's own words
    texts = [x["content"] for x in info["materials"]["texts"]]
    assert any("コーヒー" in t for t in texts)
    mp4 = Path(rep["preview_mp4"])
    assert abs(media.duration(mp4) - rep["voice"]["seconds"]) < 0.3 and media.has_audio(mp4)
    # second run hits the transcript cache
    calls = []
    scenes.transcribe = lambda *a, **k: calls.append(1) or fake_transcribe(*a, **k)
    run_job(scene_job, s, "preview", log=lambda *_: None)
    assert calls == []


def test_scene_pipeline_reports_missing_inputs(scene_job, tmp_path):
    cfg = json.loads((scene_job / "job.json").read_text(encoding="utf-8"))
    cfg["scenes"][1]["video"] = ""
    (scene_job / "job.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    s = Settings(drafts_dir=tmp_path, workspace=scene_job.parent, capcut_app=tmp_path / "none.app")
    with pytest.raises(ValueError, match="Cảnh 2 chưa có video"):
        run_job(scene_job, s, "preview", log=lambda *_: None)


# ---------- web API ----------

def test_web_api_create_upload_save(tmp_path):
    from starlette.testclient import TestClient
    from capcut_agent import web
    s = Settings(drafts_dir=tmp_path / "drafts", workspace=tmp_path / "ws", capcut_app=tmp_path / "none.app")
    s.workspace.mkdir()
    c = TestClient(web.make_app(s))
    # any name the user types works: Vietnamese accents become a plain folder name, the title is kept
    r = c.post("/api/jobs", json={"name": "Cà phê sáng #2"}).json()
    assert r["job"]["name"] == "Ca_phe_sang_2" and r["job"]["title"] == "Cà phê sáng #2"
    assert c.post("/api/jobs", json={"name": "Cà phê sáng #2"}).json()["job"]["name"] == "Ca_phe_sang_2_2"
    assert c.post("/api/jobs", json={"name": "đáas"}).json()["job"]["name"] == "daas"
    assert c.post("/api/jobs", json={"name": "   "}).status_code == 400
    r = c.post("/api/jobs", json={"name": "v1"}).json()
    assert len(r["job"]["scenes"]) == 3
    up = c.post("/api/jobs/v1/upload?kind=scene&id=s2", files={"file": ("Cảnh 2 (final).MP4", io.BytesIO(b"x"), "video/mp4")})
    assert up.status_code == 200 and up.json()["path"] == "scenes/s2__Canh_2_final.mp4"
    # a save that does not know about the upload yet must not drop the video
    job = c.get("/api/jobs/v1").json()["job"]
    stale = [dict(sc, video="") for sc in job["scenes"]]
    stale[0]["text"] = "一行目"
    assert c.put("/api/jobs/v1", json={"scenes": stale, "denoise": "strong", "slot": "SLOT_2"}).status_code == 200
    job = c.get("/api/jobs/v1").json()["job"]
    assert job["scenes"][1]["video"] == "scenes/s2__Canh_2_final.mp4" and job["scenes"][0]["text"] == "一行目"
    assert job["voice"]["denoise"] == "strong" and job["capcut"]["slot"] == "SLOT_2"
    assert c.get("/files/v1/../../etc/passwd").status_code == 404
    assert c.get("/files/v1/scenes/s2__Canh_2_final.mp4").content == b"x"
    assert c.post("/api/jobs/v1/upload?kind=scene&id=s1", files={"file": ("a.exe", io.BytesIO(b"x"))}).status_code == 400
