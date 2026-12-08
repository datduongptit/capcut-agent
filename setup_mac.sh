#!/bin/zsh
# One-time setup for capcut-agent on an Apple Silicon Mac (M1–M5).
# Run from the capcut-agent folder:  zsh setup_mac.sh
#
# The Python environment is made with uv and a uv-managed CPython 3.12, not Homebrew's Python:
# on some macOS versions `python3 -m venv` with Homebrew Python fails at "ensurepip … exit status 1".
set -e
cd "$(dirname "$0")"

if [[ "$(uname -m)" != "arm64" ]]; then
  echo "This setup targets Apple Silicon (arm64)."; exit 1
fi

if ! command -v brew >/dev/null 2>&1; then
  echo "Homebrew is missing. Install it first (see the guide, step 3), then run this again."; exit 1
fi

echo "==> Installing uv and ffmpeg-full (ffmpeg with libass for Japanese captions)…"
brew install uv ffmpeg-full

FF="$(brew --prefix ffmpeg-full)/bin"
if ! grep -q "ffmpeg-full/bin" ~/.zprofile 2>/dev/null; then
  echo "export PATH=\"$FF:\$PATH\"" >> ~/.zprofile
  echo "    added $FF to PATH in ~/.zprofile"
fi
export PATH="$FF:$PATH"

echo "==> Creating the Python environment (.venv, CPython 3.12 managed by uv)…"
uv venv .venv --seed --python 3.12 --managed-python --clear
uv pip install --python .venv/bin/python -r requirements.txt

[[ -f settings.toml ]] || cp settings.example.toml settings.toml
mkdir -p workspace

echo "==> Downloading the Japanese Whisper model (~1.6 GB, first time only)…"
.venv/bin/python -c "from huggingface_hub import snapshot_download; snapshot_download('mlx-community/whisper-large-v3-turbo')"

echo "==> Downloading the RNNoise model for strong voice denoising (~300 KB)…"
mkdir -p models
if [[ ! -s models/std.rnnn ]]; then
  curl -fsSL -o models/std.rnnn https://raw.githubusercontent.com/richardpl/arnndn-models/master/std.rnnn \
    || echo "    (could not download; 'Mạnh' denoise will use the built-in FFT filter instead)"
fi
chmod +x "Mo giao dien.command" menu.sh 2>/dev/null || true

echo "==> Checking…"
.venv/bin/python -m capcut_agent doctor
echo
echo "Done. Next: prepare CapCut (HUONG_DAN.md, part 2), then double-click 'Mo giao dien.command'"
echo "      (or run: .venv/bin/python -m capcut_agent ui)"
