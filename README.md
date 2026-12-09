# capcut-agent (MVP)

**Hướng dẫn tiếng Việt đầy đủ: [HUONG_DAN.md](HUONG_DAN.md).** Quick start: `zsh setup_mac.sh`, then double-click `Mo giao dien.command` (scene-based web UI: each scene = one clip + one line + an optional voice file of its own, else a shared voice or the clip's own sound; auto-cuts fillers, stutters and pauses; voice denoise; one caption per sentence; MP4 export in several sizes at once: 9:16, 4:5, 1:1, 16:9, HD to 4K).

AI agent that turns a Japanese script + an external voice + your images/videos into a **CapCut project**
on macOS (Apple Silicon), with Japanese captions made locally, plus a finished **MP4 preview**.
Claude drives it through MCP; you can also use the CLI.

```
script.txt (ja) ─┐
voice (file / VOICEVOX) ─┼─► captions (mlx-whisper or exact TTS timing) ─► CapCut draft (slot project)
visuals/*  ──────┘                                                       └► MP4 preview (ffmpeg)
```

## Quick start (after setup — see the guide)

```bash
source .venv/bin/activate
python -m capcut_agent doctor              # everything green?
python -m capcut_agent new coffee_tips     # job folder in workspace/coffee_tips
# put voice.wav + images/videos in it, edit script.txt
python -m capcut_agent run coffee_tips     # full mode
python -m capcut_agent projects            # CapCut projects on this Mac
python -m capcut_agent export              # export the project open in CapCut
python -m pytest -q                        # tests (no CapCut needed)
```

Register with Claude Code:

```bash
claude mcp add capcut-agent -- "$PWD/.venv/bin/python" "$PWD/mcp_server.py"
```

## What is (and is not) automated

| Step | How | Notes |
|---|---|---|
| Voice | external: your file, or local VOICEVOX | CapCut's own TTS is not used |
| Japanese captions | mlx-whisper on the M5 GPU, or exact timing from VOICEVOX | CapCut auto captions are Pro; not needed |
| Caption proofreading | Claude compares captions with the script (`get_captions` / `save_captions`) | |
| CapCut timeline | pyCapCut, written into an empty project you made in CapCut ("slot") | no official API: file format can change with CapCut updates |
| Export in CapCut | Export shortcut via macOS Accessibility | you open the project; the agent presses Export |
| MP4 without CapCut | ffmpeg, captions burned in | always produced in full mode |

## Layout

```
capcut_agent/   pipeline code (voice, transcribe, subtitles, media, draft, preview, capcut_app)
mcp_server.py   tools for Claude
templates/job/  starter job (job.json, sample Japanese script)
workspace/      your jobs and backups (created on first run)
tests/          pytest suite with synthetic media and a fake CapCut drafts folder
```
