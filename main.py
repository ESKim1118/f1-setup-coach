"""F1 셋업 코치 실행 파일."""
import argparse
import json
import os
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser

from coach import rx, update, web
from coach.engine import Engine

PORT = 8626
HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
FROZEN = getattr(sys, "frozen", False)
BASE = os.path.dirname(sys.executable) if FROZEN else HERE


def data_dir():
    d = os.path.join(BASE, "내 기록")
    try:                                                # Program Files처럼 쓸 수 없는 곳에 풀었으면 사용자 폴더에 저장한다
        os.makedirs(d, exist_ok=True)
        t = os.path.join(d, ".쓰기확인")
        with open(t, "w"):
            pass
        os.remove(t)
        return d
    except OSError:
        return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "F1 셋업 코치", "내 기록")


def running(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=1.5) as r:
            return json.load(r).get("app") == "f1-setup-coach"
    except Exception:
        return False


def show(port):
    """주소창 없는 창으로 연다(엣지 → 크롬 → 기본 브라우저 순서)."""
    url = f"http://127.0.0.1:{port}/"
    pf = [os.environ.get(k, "") for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    for exe in [os.path.join(p, *s) for s in (("Microsoft", "Edge", "Application", "msedge.exe"), ("Google", "Chrome", "Application", "chrome.exe")) for p in pf if p]:
        if os.path.isfile(exe):
            try:
                subprocess.Popen([exe, f"--app={url}", "--window-size=1180,860"], close_fds=True)
                return
            except OSError:
                pass
    webbrowser.open(url)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--port", type=int, default=PORT)
    a.add_argument("--data", default=None)
    a.add_argument("--no-window", action="store_true")
    a.add_argument("--udp", default="", help="쉼표로 구분한 UDP 포트")
    a.add_argument("--apply", default=None, help=argparse.SUPPRESS)
    a.add_argument("--feed", default=None, help=argparse.SUPPRESS)         # 시험용: 이 PC 안의 주소만 받는다
    o = a.parse_args()
    keep = [x for k, v in (("--port", o.port if o.port != PORT else None), ("--data", o.data), ("--udp", o.udp), ("--feed", o.feed)) if v for x in (k, str(v))]
    if o.apply:
        return update.apply(o.apply, keep + (["--no-window"] if o.no_window else []))
    if running(o.port):
        if not o.no_window:
            show(o.port)
        return
    d = o.data or data_dir()
    upd = update.Updater(BASE, o.feed if (o.feed or "").startswith("http://127.0.0.1:") else None, os.path.join(d, "update.json")) if FROZEN else None
    if upd and upd.auto and upd.launch(*keep, *(["--no-window"] if o.no_window else [])):       # 받아 둔 새 버전으로 바꾸고 다시 켠다
        return
    os.makedirs(d, exist_ok=True)
    try:
        eng = Engine(d, os.path.join(HERE, "data"))
        ports = [int(x) for x in o.udp.split(",") if x.strip().isdigit()] or rx.ports_for(eng.prefs["udp"])
        r = rx.Receiver(eng.feed, ports)
        stop = threading.Event()
        srv = web.serve(eng, r, os.path.join(HERE, "web"), o.port, stop.set, upd and (upd, keep))
        r.start()
        if upd:
            upd.start()
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        if not o.no_window:
            show(o.port)
        while not stop.wait(5):
            idle = time.time() - max(srv.seen["t"], r.last or 0)
            if idle > 1800 and not r.game:              # 화면도 닫고 게임도 끈 채 30분이면 스스로 끝낸다
                break
        srv.shutdown()
        r.stop()
        eng.store.close()
    except Exception:
        with open(os.path.join(d, "오류.txt"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S\n") + traceback.format_exc() + "\n")
        raise


if __name__ == "__main__":
    main()
