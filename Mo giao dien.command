#!/bin/zsh
# Bấm đúp file này để mở giao diện dựng video. Giữ cửa sổ Terminal mở trong lúc dùng.
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  echo "Chưa cài đặt. Mở Terminal trong thư mục này và chạy: zsh setup_mac.sh"
  read -k1 "?Bấm phím bất kỳ để đóng…"
  exit 1
fi
.venv/bin/python -m capcut_agent ui
