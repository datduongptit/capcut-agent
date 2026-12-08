"""MCP server: lets Claude (Desktop or Code) drive the CapCut pipeline in natural language.

Run by Claude, not by hand. Registration is in the setup guide:
  claude mcp add capcut-agent -- /path/to/capcut-agent/.venv/bin/python /path/to/capcut-agent/mcp_server.py
Files are only written inside workspace/ and the CapCut drafts folder.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from capcut_agent import capcut_app, draft, media  # noqa: E402
from capcut_agent.config import ROOT, load_settings  # noqa: E402
from capcut_agent.pipeline import doctor as _doctor, load_job, run_job as _run_job  # noqa: E402

try:                                    # MCP Python SDK 2.x
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:                     # MCP Python SDK 1.x
    from mcp.server.fastmcp import FastMCP as _Server

S = load_settings()
mcp = _Server("capcut-agent", instructions=(
    "Builds Japanese short videos as CapCut drafts on this Mac. Typical flow: doctor → create_job (write the "
    "Japanese script yourself, one sentence per line) → add_files (voice + visuals) → run_job(mode='full') → "
    "get_captions, compare with the script, fix mistakes with save_captions → run_job again. "
    "CapCut must be closed while a draft is written; run_job does that itself."))

NAME = re.compile(r"^[A-Za-z0-9_\-]{1,60}$")


def _job_dir(name: str) -> Path:
    if not NAME.match(name):
        raise ValueError("Job names may use letters, digits, - and _ only.")
    return S.workspace / name


@mcp.tool()
def doctor() -> str:
    """Check that ffmpeg, Whisper (mlx), pyCapCut, CapCut and the drafts folder are ready."""
    return json.dumps(_doctor(S), ensure_ascii=False, indent=2)


@mcp.tool()
def list_jobs() -> str:
    """List video jobs in the workspace with their status."""
    rows = []
    for d in sorted(p for p in S.workspace.iterdir() if (p / "job.json").exists()):
        rep = d / "output" / "report.json"
        rows.append({"job": d.name, "built": rep.exists(),
                     "visuals": len(media.expand(load_job(d)["visuals"], d))})
    return json.dumps(rows, ensure_ascii=False, indent=2)


@mcp.tool()
def create_job(name: str, script_ja: str, voice_source: str = "file", voicevox_speaker: int = 3,
               slot: str = "AGENT_SLOT", capcut_write: str = "slot", width: int = 1080, height: int = 1920) -> str:
    """Create a job. script_ja = Japanese narration, one sentence per line.
    voice_source: 'file' (you will add voice.wav/mp3 with add_files) or 'voicevox' (local VOICEVOX engine).
    capcut_write: 'slot' (fill an empty project you made in CapCut, safest), 'new', or 'none'."""
    d = _job_dir(name)
    if d.exists():
        raise ValueError(f"Job '{name}' already exists.")
    shutil.copytree(ROOT / "templates" / "job", d)
    (d / "script.txt").write_text(script_ja.strip() + "\n", encoding="utf-8")
    job = json.loads((d / "job.json").read_text(encoding="utf-8"))
    job.update({"name": name, "canvas": {"width": width, "height": height, "fps": 30},
                "capcut": {"write": capcut_write, "slot": slot}})
    job["voice"] = ({"source": "voicevox", "speaker": voicevox_speaker, "speed": 1.1}
                    if voice_source == "voicevox" else {"source": "file", "path": "voice.wav"})
    (d / "job.json").write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
    return f"Created {d}. Next: add_files(name='{name}', ...) for the voice and visuals."


@mcp.tool()
def add_files(name: str, paths: list[str], role: str = "visual") -> str:
    """Copy files from this Mac into a job. role='visual' (images/videos, kept in given order),
    'voice' (narration audio, saved as the job's voice), or 'bgm' (background music)."""
    d = _job_dir(name)
    job = load_job(d)
    home = Path.home().resolve()
    copied = []
    for i, p in enumerate(paths):
        src = Path(p).expanduser().resolve()
        if not src.is_file() or home not in src.parents:
            raise ValueError(f"Not a file in your home folder: {p}")
        if role == "visual":
            media.kind(src)
            n = len(media.expand(["visuals/*"], d)) + 1
            dst = d / "visuals" / f"{n:02}_{src.name}"
        elif role == "voice":
            dst = d / f"voice{src.suffix.lower()}"
            job["voice"] = {"source": "file", "path": dst.name}
        elif role == "bgm":
            dst = d / f"bgm{src.suffix.lower()}"
            job["bgm"] = {"path": dst.name, "volume": 0.12}
        else:
            raise ValueError("role must be visual, voice or bgm")
        shutil.copy2(src, dst)
        copied.append(dst.name)
    (d / "job.json").write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
    return f"Copied: {', '.join(copied)}"


@mcp.tool()
def run_job(name: str, mode: str = "full") -> str:
    """Build the video. mode: 'full' (draft + MP4 preview + reopen CapCut), 'draft', or 'preview' (MP4 only).
    Quits CapCut automatically before writing the draft."""
    if mode not in ("full", "draft", "preview"):
        raise ValueError("mode must be full, draft or preview")
    logs: list[str] = []
    rep = _run_job(_job_dir(name), S, mode, log=logs.append)
    return json.dumps({"log": logs, **rep}, ensure_ascii=False, indent=2)


@mcp.tool()
def get_captions(name: str) -> str:
    """Return the job's current captions (SRT) and the script, so you can proofread the Japanese."""
    out = _job_dir(name) / "output"
    srt = out / "captions.edited.srt" if (out / "captions.edited.srt").exists() else out / "captions.srt"
    if not srt.exists():
        raise ValueError("No captions yet. Run run_job first.")
    script = (_job_dir(name) / "script.txt").read_text(encoding="utf-8")
    return f"=== script.txt ===\n{script}\n=== {srt.name} ===\n{srt.read_text(encoding='utf-8')}"


@mcp.tool()
def save_captions(name: str, srt_text: str) -> str:
    """Save corrected captions (full SRT, keep the timestamps). The next run_job uses them instead of Whisper."""
    from capcut_agent.subtitles import parse_srt
    cues = parse_srt(srt_text)
    if not cues:
        raise ValueError("That does not look like SRT.")
    f = _job_dir(name) / "output" / "captions.edited.srt"
    f.parent.mkdir(exist_ok=True)
    f.write_text(srt_text.strip() + "\n", encoding="utf-8")
    return f"Saved {len(cues)} captions. Run run_job('{name}', 'full') to rebuild."


@mcp.tool()
def list_capcut_projects() -> str:
    """List CapCut projects on this Mac (newest first). 'plaintext': false means CapCut stores it encrypted."""
    return json.dumps(draft.list_projects(S.drafts_dir), ensure_ascii=False, indent=2)


@mcp.tool()
def capcut_open() -> str:
    """Open the CapCut app."""
    capcut_app.open_app()
    return "CapCut opened."


@mcp.tool()
def capcut_quit() -> str:
    """Quit CapCut (needed before a draft is written)."""
    return "CapCut closed." if capcut_app.quit_app() else "CapCut did not close; ask the user to close it."


@mcp.tool()
def capcut_export_current() -> str:
    """Export the project that is open in CapCut's editor right now (sends the Export shortcut, then Return).
    Ask the user to open the project first. Needs Accessibility permission."""
    return capcut_app.export_current(S.export_shortcut)


if __name__ == "__main__":
    mcp.run()
