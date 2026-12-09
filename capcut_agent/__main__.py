"""CLI:  .venv/bin/python -m capcut_agent <lệnh>

  doctor                 kiểm tra máy đã sẵn sàng chưa
  projects               liệt kê project CapCut trên máy
  jobs                   liệt kê các video trong workspace/
  new <tên>              tạo thư mục video mới trong workspace/<tên>
  say <tên> [--voice Kyoko]   tạo giọng đọc thử bằng giọng tiếng Nhật có sẵn của macOS
  run <tên> [--mode full|draft|preview]
  export                 xuất project đang mở trong CapCut (bấm phím Export giúp bạn)
  ui [--port 8765]       mở giao diện dựng video theo cảnh trên trình duyệt

Thêm --debug để xem chi tiết lỗi (traceback).
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys

from . import capcut_app, draft, media
from .config import ROOT, load_settings
from .pipeline import doctor, load_job, run_job

NAME = re.compile(r"^[A-Za-z0-9_\-]{1,60}$")


def _job_dir(s, name: str):
    if not NAME.match(name):
        raise ValueError("Tên video chỉ gồm chữ không dấu, số, dấu - và _ (ví dụ: ca_phe_01).")
    d = s.workspace / name
    return d


def _cmd(a, s) -> int:
    if a.cmd == "doctor":
        rep = doctor(s)
        for k, ok in rep["checks"].items():
            print(f"  {'✅' if ok else '❌'} {k}")
        print(f"  CapCut version: {rep['capcut_version']}\n  Drafts folder: {rep['drafts_dir']}")
        for note in rep["notes"]:
            print(f"  ⚠️  {note}")
        return 0

    if a.cmd == "projects":
        rows = draft.list_projects(s.drafts_dir)
        if not rows:
            print("  Chưa thấy project CapCut nào. Mở CapCut, tạo project rồi thoát (⌘Q).")
        for p in rows:
            flag = "agent" if p["made_by_agent"] else ("plain" if p["plaintext"] else "locked")
            shown = p["name"] + (f"  (tên trong CapCut: {p['display_name']})"
                                 if p.get("display_name") and p["display_name"] != p["name"] else "")
            print(f"  {p['modified']}  [{flag:6}] {shown}")
        print("\n  plain/agent = dùng làm slot được · locked = CapCut đã mã hoá, không dùng được")
        return 0

    if a.cmd == "jobs":
        found = False
        for d in sorted(p for p in s.workspace.iterdir() if (p / "job.json").exists()):
            found = True
            job = load_job(d)
            n_vis = len(media.expand(job["visuals"], d))
            built = (d / "output" / "report.json").exists()
            print(f"  {d.name:24} slot={job['capcut'].get('slot')}  ảnh/video={n_vis}  "
                  f"{'đã dựng' if built else 'chưa dựng'}")
        if not found:
            print("  Chưa có video nào. Tạo bằng: new <tên>")
        return 0

    if a.cmd == "new":
        dst = _job_dir(s, a.name)
        if dst.exists():
            print(f"  {dst} đã tồn tại."); return 1
        shutil.copytree(ROOT / "templates" / "job", dst)
        job = json.loads((dst / "job.json").read_text(encoding="utf-8"))
        job["name"] = a.name
        (dst / "job.json").write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  Đã tạo {dst}\n"
              f"  1. Sửa script.txt (lời thoại tiếng Nhật, mỗi câu một dòng)\n"
              f"  2. Thêm giọng đọc: voice.wav, hoặc chạy lệnh  say {a.name}  để tạo giọng thử\n"
              f"  3. Chép ảnh/video vào visuals/\n"
              f"  4. Chạy:  run {a.name}")
        return 0

    if a.cmd == "say":
        d = _job_dir(s, a.name)
        script = d / "script.txt"
        if not script.exists():
            print(f"  Không thấy {script}"); return 1
        out = d / "voice.aiff"
        r = subprocess.run(["say", "-v", a.voice, "-f", str(script), "-o", str(out)],
                           capture_output=True, text=True)
        if r.returncode != 0 or not out.exists():
            print(f"  Không tạo được giọng '{a.voice}'. Tải giọng tiếng Nhật: System Settings ▸ Accessibility ▸ "
                  "Spoken Content ▸ System Voice ▸ Manage Voices ▸ Japanese ▸ Kyoko.\n  " + r.stderr.strip())
            return 1
        job = json.loads((d / "job.json").read_text(encoding="utf-8"))
        job["voice"] = {"source": "file", "path": out.name}
        (d / "job.json").write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
        stale = d / "output" / "captions.edited.srt"
        if stale.exists():
            stale.rename(stale.with_suffix(".srt.old"))
            print("  Đã đổi tên captions.edited.srt cũ (không còn khớp giọng mới).")
        print(f"  Đã tạo {out.name} bằng giọng {a.voice} (chỉ để chạy thử). Giờ chạy:  run {a.name}")
        return 0

    if a.cmd == "run":
        d = _job_dir(s, a.name)
        rep = run_job(d, s, a.mode)
        print("\n  ✅ Xong trong", rep["seconds"], "giây")
        print(f"  Giọng đọc: {rep['voice']['seconds']} giây · Phụ đề: {rep['captions']['count']} dòng "
              f"({rep['captions_source']})")
        if "capcut" in rep:
            print(f"  CapCut: project '{rep['capcut']['project']}' đã được ghi (bản cũ sao lưu ở workspace/backups)")
        for o in rep.get("outputs", []):
            print(f"  MP4 {o['width']}×{o['height']}: {o['file']}")
        if rep.get("next"):
            print("  Tiếp theo: mở project trong CapCut để xem. Muốn xuất từ CapCut: để project đang mở rồi chạy  export")
        return 0

    if a.cmd == "ui":
        from .web import serve
        serve(a.port, not a.no_browser)
        return 0

    if a.cmd == "export":
        print("  " + capcut_app.export_current(s.export_shortcut))
        return 0
    return 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="capcut_agent")
    ap.add_argument("--debug", action="store_true", help="hiện traceback khi lỗi")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("doctor")
    sub.add_parser("projects")
    sub.add_parser("jobs")
    n = sub.add_parser("new"); n.add_argument("name")
    v = sub.add_parser("say"); v.add_argument("name"); v.add_argument("--voice", default="Kyoko")
    r = sub.add_parser("run"); r.add_argument("name")
    r.add_argument("--mode", default="full", choices=["full", "draft", "preview"])
    sub.add_parser("export")
    u = sub.add_parser("ui"); u.add_argument("--port", type=int, default=8765)
    u.add_argument("--no-browser", action="store_true")
    a = ap.parse_args(argv)
    s = load_settings()
    try:
        return _cmd(a, s)
    except Exception as e:  # friendly message; the guide's troubleshooting table matches these
        if a.debug:
            raise
        print(f"\n  ❌ Lỗi: {e}\n  (Xem mục Xử lý sự cố trong HUONG_DAN.md, hoặc chạy lại với --debug để xem chi tiết.)")
        return 1


if __name__ == "__main__":
    sys.exit(main())
