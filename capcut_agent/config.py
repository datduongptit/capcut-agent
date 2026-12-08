"""Settings: where things live on this Mac. Override any value in settings.toml."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # project folder (capcut-agent/)
DEFAULT_DRAFTS = Path.home() / "Movies/CapCut/User Data/Projects/com.lveditor.draft"
CAPCUT_APP = Path("/Applications/CapCut.app")


@dataclass
class Settings:
    drafts_dir: Path = DEFAULT_DRAFTS
    workspace: Path = ROOT / "workspace"          # jobs, inputs and outputs live here
    whisper_model_mlx: str = "mlx-community/whisper-large-v3-turbo"
    whisper_model_fw: str = "large-v3"            # faster-whisper fallback (non-Apple Silicon)
    voicevox_url: str = "http://127.0.0.1:50021"
    export_shortcut: str = "cmd+e"                # check CapCut ▸ Shortcuts; change if yours differs
    capcut_app: Path = CAPCUT_APP
    models_dir: Path = ROOT / "models"            # RNNoise model for strong voice denoising
    extra: dict = field(default_factory=dict)


def load_settings(path: Path | None = None) -> Settings:
    path = path or Path(os.environ.get("CAPCUT_AGENT_SETTINGS", ROOT / "settings.toml"))
    s = Settings()
    if path.exists():
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        for k, v in data.items():
            if hasattr(s, k):
                cur = getattr(s, k)
                setattr(s, k, Path(v).expanduser() if isinstance(cur, Path) else v)
            else:
                s.extra[k] = v
    s.workspace.mkdir(parents=True, exist_ok=True)
    return s
