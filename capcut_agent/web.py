"""Local web interface: http://127.0.0.1:8765 — only reachable from this Mac.

Start it with:  .venv/bin/python -m capcut_agent ui     (or double-click "Mo giao dien.command")
"""
from __future__ import annotations

import json
import platform
import re
import shutil
import subprocess
import threading
import time
import traceback
import unicodedata
import webbrowser
from pathlib import Path

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import capcut_app, draft, media, subtitles, voice
from .config import Settings, load_settings
from .pipeline import doctor, run_job

STATIC = Path(__file__).parent / "static"
NAME_RE = re.compile(r"^[A-Za-z0-9_\-]{1,60}$")
EDITABLE = {"scenes", "language", "clip_volume", "cut", "subtitles", "canvas", "fit"}

S: Settings = None  # type: ignore[assignment]
RUN = {"job": None, "running": False, "log": [], "error": None, "report": None, "started": 0.0, "finished": 0.0}
LOCK = threading.Lock()


def new_scene_job(name: str) -> dict:
    return {
        "name": name,
        "kind": "scenes",
        "language": "ja",
        "voice": {"source": "file", "path": "", "denoise": "light"},
        "scenes": [{"id": f"s{i}", "text": "", "video": "", "cut": True} for i in range(1, 4)],
        "cut": {"pauses": True, "max_gap": 0.35},
        "clip_volume": 0.0,
        "subtitles": {"max_chars": 16, "size": 11, "pos_y": -0.55},
        "canvas": {"width": 1080, "height": 1920, "fps": 30},
        "fit": "cover",
        "capcut": {"write": "slot", "slot": "AGENT_SLOT"},
        "export": {"preview_mp4": True},
    }


def _job_dir(name: str) -> Path:
    if not NAME_RE.match(name or ""):
        raise ValueError("Tên video chỉ gồm chữ không dấu, số, _ hoặc - (tối đa 60 ký tự).")
    return S.workspace / name


def _read(name: str) -> dict:
    f = _job_dir(name) / "job.json"
    if not f.exists():
        raise FileNotFoundError(f"Không thấy video '{name}'")
    return json.loads(f.read_text(encoding="utf-8"))


def _write(name: str, job: dict) -> None:
    f = _job_dir(name) / "job.json"
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(f)


def _safe_filename(name: str) -> str:
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    stem = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode() or "file"
    stem = re.sub(r"[^A-Za-z0-9_\-]+", "_", stem).strip("_")[:40] or "file"
    return f"{stem}.{ext.lower()}" if ext else stem


def _err(e: Exception, code: int = 400) -> JSONResponse:
    return JSONResponse({"error": str(e)}, status_code=code)


_DUR: dict[str, float] = {}


def _seconds(p: Path) -> float | None:
    """Media length, cached by file size and time (ffprobe on every page load would be slow)."""
    try:
        st = p.stat()
    except OSError:
        return None
    key = f"{p}:{st.st_size}:{st.st_mtime}"
    if key not in _DUR:
        try:
            _DUR[key] = round(media.duration(p), 2) if p.suffix.lower() not in media.IMAGE_EXT else 0.0
        except Exception:
            return None
    return _DUR[key]


def _job_view(name: str) -> dict:
    d = _job_dir(name)
    job = _read(name)
    paths = [job.get("voice", {}).get("path")] + [sc.get("video") for sc in job.get("scenes") or []]
    seconds = {p: _seconds(d / p) for p in paths if p}
    rep = d / "output" / "report.json"
    out = {"job": job, "report": json.loads(rep.read_text(encoding="utf-8")) if rep.exists() else None,
           "edited_captions": (d / "output" / "captions.edited.srt").exists(), "seconds": seconds}
    mp4 = d / "output" / f"{name}.mp4"
    out["mp4"] = f"/files/{name}/output/{name}.mp4?t={int(mp4.stat().st_mtime)}" if mp4.exists() else None
    return out


# ---------------- API ----------------

async def index(request: Request):
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})


async def info(request: Request):
    d = doctor(S)
    slots = [p["display_name"] or p["name"] for p in draft.list_projects(S.drafts_dir) if p["plaintext"]]
    return JSONResponse({"doctor": d, "slots": slots, "on_mac": platform.system() == "Darwin",
                         "strong_denoise_ai": (S.models_dir / "std.rnnn").exists()})


async def list_jobs(request: Request):
    jobs = []
    for d in sorted(S.workspace.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True) if S.workspace.exists() else []:
        f = d / "job.json"
        if not f.is_file():
            continue
        try:
            j = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        jobs.append({"name": d.name, "title": j.get("title") or d.name, "kind": "scenes" if j.get("scenes") is not None else "classic",
                     "scenes": len(j.get("scenes") or []),
                     "done": (d / "output" / f"{d.name}.mp4").exists()})
    return JSONResponse({"jobs": jobs, "running": RUN["job"] if RUN["running"] else None})


def slugify(title: str) -> str:
    """Folder-safe name from anything the user types: 'Cà phê sáng #2' → 'Ca_phe_sang_2'."""
    t = unicodedata.normalize("NFKD", title.replace("đ", "d").replace("Đ", "D"))
    t = "".join(c for c in t if not unicodedata.combining(c)).encode("ascii", "ignore").decode()
    t = re.sub(r"[^A-Za-z0-9_\-]+", "_", t).strip("_-")
    return re.sub(r"_+", "_", t)[:50] or "video"


async def create_job(request: Request):
    try:
        title = " ".join(str((await request.json()).get("name", "")).split())[:80]
        if not title:
            raise ValueError("Nhập tên video")
        base = slugify(title)
        name, k = base, 2
        while (S.workspace / name).exists():        # same name twice → ca_phe_2, ca_phe_3 …
            name, k = f"{base}_{k}", k + 1
        d = _job_dir(name)
        (d / "scenes").mkdir(parents=True)
        (d / "voice").mkdir()
        job = new_scene_job(name)
        job["title"] = title
        _write(name, job)
        return JSONResponse(_job_view(name))
    except Exception as e:
        return _err(e)


async def get_job(request: Request):
    try:
        return JSONResponse(_job_view(request.path_params["name"]))
    except Exception as e:
        return _err(e, 404)


async def save_job(request: Request):
    name = request.path_params["name"]
    try:
        body = await request.json()
        job = _read(name)
        if "scenes" in body:
            # an upload may finish between two saves: never lose a video the page did not know about yet
            had = {sc.get("id"): sc.get("video") for sc in job.get("scenes") or []}
            for sc in body["scenes"]:
                if not sc.get("video") and had.get(sc.get("id")):
                    sc["video"] = had[sc["id"]]
        for k in EDITABLE & body.keys():
            job[k] = body[k]
        if "denoise" in body:
            if body["denoise"] not in voice.DENOISE_LEVELS:
                raise ValueError("Mức lọc tạp âm không hợp lệ")
            job.setdefault("voice", {})["denoise"] = body["denoise"]
        if "slot" in body:
            job.setdefault("capcut", {"write": "slot"})["slot"] = str(body["slot"]).strip() or "AGENT_SLOT"
        for i, sc in enumerate(job.get("scenes") or []):
            for k in [k for k in sc if k.startswith("_")]:
                sc.pop(k)                                  # page-only fields
            sc.setdefault("id", f"s{i + 1}")
            if sc.get("video") and not (_job_dir(name) / sc["video"]).resolve().is_relative_to(_job_dir(name).resolve()):
                raise ValueError("Đường dẫn video không hợp lệ")
        _write(name, job)
        return JSONResponse({"ok": True, "saved": time.strftime("%H:%M:%S")})
    except Exception as e:
        return _err(e)


async def upload(request: Request):
    name = request.path_params["name"]
    try:
        d = _job_dir(name)
        job = _read(name)
        kind = request.query_params.get("kind")
        form = await request.form(max_part_size=4 * 1024 * 1024)
        up = form.get("file")
        if up is None or not getattr(up, "filename", ""):
            raise ValueError("Không nhận được file")
        fname = _safe_filename(up.filename)
        ext = Path(fname).suffix.lower()
        if kind == "voice":
            if ext not in {".wav", ".mp3", ".m4a", ".aac", ".aiff", ".aif", ".flac", ".ogg", ".caf", ".mp4", ".mov"}:
                raise ValueError(f"Định dạng giọng đọc không hỗ trợ: {ext}")
            rel = f"voice/{fname}"
            old = job.get("voice", {}).get("path")
        elif kind == "scene":
            sid = request.query_params.get("id", "")
            if not re.match(r"^[A-Za-z0-9_\-]{1,40}$", sid):
                raise ValueError("Mã cảnh không hợp lệ")
            if ext not in media.VIDEO_EXT | media.IMAGE_EXT:
                raise ValueError(f"Định dạng video không hỗ trợ: {ext}")
            rel = f"scenes/{sid}__{fname}"
            old = next((sc.get("video") for sc in job["scenes"] if sc.get("id") == sid), None)
        else:
            raise ValueError("kind phải là voice hoặc scene")
        dest = d / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        with open(dest, "wb") as f:
            shutil.copyfileobj(up.file, f, 1024 * 1024)
        await up.close()
        job = _read(name)                      # re-read: the page may have saved while uploading
        if kind == "voice":
            job.setdefault("voice", {"source": "file"})["path"] = rel
            job["voice"]["source"] = "file"
        else:
            for sc in job["scenes"]:
                if sc.get("id") == sid:
                    sc["video"] = rel
                    break
            else:
                job["scenes"].append({"id": sid, "text": "", "video": rel, "cut": True})
        _write(name, job)
        if old and old != rel:
            still_used = old == job.get("voice", {}).get("path") or any(sc.get("video") == old for sc in job["scenes"])
            if not still_used:
                (d / old).unlink(missing_ok=True)
        info = {"path": rel, "url": f"/files/{name}/{rel}"}
        if ext in media.VIDEO_EXT or kind == "voice":
            try:
                info["seconds"] = round(media.duration(dest), 2)
            except Exception:
                pass
        return JSONResponse(info)
    except Exception as e:
        return _err(e)


def _runner(name: str, mode: str):
    def log(msg):
        RUN["log"].append({"t": round(time.time() - RUN["started"], 1), "msg": str(msg)})
    try:
        RUN["report"] = run_job(_job_dir(name), S, mode, log=log)
        log("✅ Xong!")
    except Exception as e:
        RUN["error"] = str(e)
        log(f"❌ Lỗi: {e}")
        (S.workspace / "ui_errors.log").open("a", encoding="utf-8").write(
            f"\n--- {time.ctime()} {name}\n{traceback.format_exc()}")
    finally:
        RUN["running"] = False
        RUN["finished"] = time.time()


async def start_run(request: Request):
    name = request.path_params["name"]
    try:
        body = await request.json() if (await request.body()) else {}
        mode = body.get("mode", "full")
        if mode not in ("full", "preview", "draft"):
            raise ValueError("mode không hợp lệ")
        _read(name)
        with LOCK:
            if RUN["running"]:
                return _err(RuntimeError(f"Đang dựng video '{RUN['job']}'. Đợi xong rồi chạy tiếp."), 409)
            RUN.update(job=name, running=True, log=[], error=None, report=None, started=time.time(), finished=0.0)
        threading.Thread(target=_runner, args=(name, mode), daemon=True).start()
        return JSONResponse({"ok": True})
    except Exception as e:
        return _err(e)


async def status(request: Request):
    name = request.path_params["name"]
    mine = RUN["job"] == name
    return JSONResponse({"running": RUN["running"] and mine, "busy_with": RUN["job"] if RUN["running"] else None,
                         "log": RUN["log"] if mine else [], "error": RUN["error"] if mine else None,
                         "done": mine and not RUN["running"] and RUN["finished"] > 0})


async def voice_test(request: Request):
    name = request.path_params["name"]
    try:
        d = _job_dir(name)
        job = _read(name)
        src = d / (job.get("voice", {}).get("path") or "")
        if not src.is_file():
            raise FileNotFoundError("Chưa có file giọng đọc")
        body = await request.json()
        level = body.get("denoise", job["voice"].get("denoise", "off"))
        sec = float(body.get("seconds", 20))
        (d / "output").mkdir(exist_ok=True)
        clip = d / "output" / "_voice_sample.wav"
        media.run([media.need("ffmpeg"), "-y", "-i", str(src), "-vn", "-t", f"{sec:.1f}", str(clip)])
        out, _ = voice.from_file(clip, d / "output", level, S.models_dir, name=f"voice_test_{level}.wav")
        clip.unlink(missing_ok=True)
        return JSONResponse({"url": f"/files/{name}/output/{out.name}?t={int(time.time())}"})
    except Exception as e:
        return _err(e)


async def captions(request: Request):
    name = request.path_params["name"]
    try:
        out = _job_dir(name) / "output"
        edited, auto = out / "captions.edited.srt", out / "captions.srt"
        if request.method == "GET":
            f = edited if edited.exists() else auto
            cues = subtitles.parse_srt(f.read_text(encoding="utf-8")) if f.exists() else []
            return JSONResponse({"edited": edited.exists(),
                                 "cues": [{"start": c.start, "end": c.end, "text": c.text} for c in cues]})
        if request.method == "DELETE":
            edited.unlink(missing_ok=True)
            return JSONResponse({"ok": True})
        body = await request.json()
        cues = [subtitles.Cue(float(c["start"]), float(c["end"]), str(c["text"]).strip())
                for c in body.get("cues", []) if str(c.get("text", "")).strip()]
        out.mkdir(exist_ok=True)
        subtitles.write_srt(cues, edited)
        return JSONResponse({"ok": True})
    except Exception as e:
        return _err(e)


async def action(request: Request):
    try:
        body = await request.json()
        what = body.get("what")
        on_mac = platform.system() == "Darwin"
        if what == "folder":
            d = _job_dir(body.get("name", ""))
            if on_mac:
                subprocess.run(["open", str(d)])
            return JSONResponse({"ok": True, "path": str(d)})
        if what == "capcut":
            if on_mac:
                capcut_app.open_app()
            return JSONResponse({"ok": on_mac})
        if what == "export":
            if not on_mac:
                raise RuntimeError("Chỉ chạy được trên Mac")
            capcut_app.export_current(S.export_shortcut)
            return JSONResponse({"ok": True})
        raise ValueError("Hành động không hợp lệ")
    except Exception as e:
        return _err(e)


async def files(request: Request):
    name = request.path_params["name"]
    try:
        base = _job_dir(name).resolve()
        p = (base / request.path_params["path"]).resolve()
        if not p.is_relative_to(base) or not p.is_file():
            return Response(status_code=404)
        return FileResponse(p)
    except Exception:
        return Response(status_code=404)


def make_app(settings: Settings | None = None) -> Starlette:
    global S
    S = settings or load_settings()
    return Starlette(routes=[
        Route("/", index),
        Route("/api/info", info),
        Route("/api/jobs", list_jobs),
        Route("/api/jobs", create_job, methods=["POST"]),
        Route("/api/jobs/{name}", get_job),
        Route("/api/jobs/{name}", save_job, methods=["PUT"]),
        Route("/api/jobs/{name}/upload", upload, methods=["POST"]),
        Route("/api/jobs/{name}/run", start_run, methods=["POST"]),
        Route("/api/jobs/{name}/status", status),
        Route("/api/jobs/{name}/voice-test", voice_test, methods=["POST"]),
        Route("/api/jobs/{name}/captions", captions, methods=["GET", "PUT", "DELETE"]),
        Route("/api/action", action, methods=["POST"]),
        Route("/files/{name}/{path:path}", files),
        Mount("/static", StaticFiles(directory=STATIC), name="static"),
    ])


def serve(port: int = 8765, open_browser: bool = True) -> None:
    import uvicorn
    app = make_app()
    url = f"http://127.0.0.1:{port}"
    print(f"\n🎬 Giao diện đang chạy tại {url}\n   Giữ cửa sổ Terminal này mở. Bấm Ctrl+C để tắt.\n")
    if open_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
