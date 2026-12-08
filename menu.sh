#!/bin/zsh
# Menu bấm số cho capcut-agent. Chạy:  zsh menu.sh   (trong thư mục capcut-agent)
cd "$(dirname "$0")"
PY=.venv/bin/python
if [[ ! -x $PY ]]; then
  echo "Chưa cài đặt. Chạy trước:  zsh setup_mac.sh"; exit 1
fi

pick_job() {
  local jobs=()
  for d in workspace/*(N/); do
    [[ -f $d/job.json ]] && jobs+=("${d:t}")
  done
  if (( ${#jobs} == 0 )); then
    echo "Chưa có video nào. Chọn 3 để tạo."; JOB=""; return 1
  fi
  echo "Chọn video:"
  local i=1
  for j in $jobs; do echo "  $i) $j"; ((i++)); done
  read "k?Số: "
  JOB="${jobs[$k]}"
  [[ -n $JOB ]] || { echo "Không hợp lệ."; return 1; }
}

while true; do
  echo
  echo "========== capcut-agent =========="
  echo " u) Mở GIAO DIỆN dựng video theo cảnh (trình duyệt)"
  echo " 1) Kiểm tra máy"
  echo " 2) Xem project CapCut (slot)"
  echo " 3) Tạo video mới"
  echo " 4) Tạo giọng đọc thử (giọng Kyoko của macOS)"
  echo " 5) Dựng video: CapCut + MP4  (full)"
  echo " 6) Chỉ làm MP4, không đụng CapCut  (preview)"
  echo " 7) Xuất project đang mở trong CapCut"
  echo " 8) Mở thư mục của một video"
  echo " 9) Danh sách video"
  echo " 0) Thoát"
  read "c?Chọn: "
  case $c in
    u|U) $PY -m capcut_agent ui ;;
    1) $PY -m capcut_agent doctor ;;
    2) $PY -m capcut_agent projects ;;
    3) read "n?Tên video (chữ không dấu, số, _ hoặc -): "
       $PY -m capcut_agent new "$n" && open "workspace/$n" ;;
    4) pick_job && $PY -m capcut_agent say "$JOB" ;;
    5) pick_job && $PY -m capcut_agent run "$JOB" ;;
    6) pick_job && $PY -m capcut_agent run "$JOB" --mode preview && open "workspace/$JOB/output" ;;
    7) echo "Mở sẵn project trong CapCut trước. Bắt đầu sau 3 giây…"; sleep 3
       $PY -m capcut_agent export ;;
    8) pick_job && open "workspace/$JOB" ;;
    9) $PY -m capcut_agent jobs ;;
    0) exit 0 ;;
    *) echo "Chọn một số từ 0 đến 9." ;;
  esac
done
