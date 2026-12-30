"""F1 셋업 코치 실행 파일."""
import argparse
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser

from coach import rx, send, update, web
from coach.engine import Engine
from coach.version import DATA_URL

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
    try:                                                # 프록시를 쓰는 PC에서도 이 PC 안의 주소는 바로 부른다
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{port}/api/ping", timeout=1.5) as r:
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
    a.add_argument("--collect", default=None, help=argparse.SUPPRESS)      # 시험용: 자료를 보낼 곳. 이 PC 안의 주소가 아니면 보내지 않는다
    o = a.parse_args()
    keep = [x for k, v in (("--port", o.port if o.port != PORT else None), ("--data", o.data), ("--udp", o.udp), ("--feed", o.feed), ("--collect", o.collect)) if v for x in (k, str(v))]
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
        end = time.time() + 60
        while True:
            try:
                eng = Engine(d, os.path.join(HERE, "data"))
                break
            except sqlite3.OperationalError as e:       # 먼저 켠 프로그램이 아직 기록을 읽는 중이다(업데이트하고 처음 켤 때는 몇 초 걸린다): 그 화면이 나오면 그것을 연다
                if running(o.port):
                    if not o.no_window:
                        show(o.port)
                    return
                if "locked" not in str(e) or time.time() > end:
                    raise
                time.sleep(1)
        ports = [int(x) for x in o.udp.split(",") if x.strip().isdigit()] or rx.ports_for(eng.prefs["udp"])
        to = DATA_URL if FROZEN and o.collect is None else o.collect if (o.collect or "").startswith("http://127.0.0.1:") else ""      # 소스로 켜면 보내지 않는다
        snd = send.Sender(eng, to, lambda: abs(time.time() - (r.last or 0)), os.path.join(HERE, "data"))
        r = rx.Receiver(eng.feed, ports)
        stop = threading.Event()
        srv = web.serve(eng, r, os.path.join(HERE, "web"), o.port, stop.set, upd and (upd, keep), snd)
        r.start()
        snd.start()
        if upd:
            upd.start()
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        if not o.no_window:
            show(o.port)
        was = time.time()
        while not stop.wait(5):
            eng.save()                                  # 디스크가 가득 차서 저장하지 못한 랩이 있으면 다시 해 본다
            now = time.time()
            if now - was > 60:                          # PC가 잠들었다 깼다: 잠든 동안은 세지 않는다
                srv.seen["t"] = now
            was, idle = now, now - max(srv.seen["t"], r.last or 0)
            if idle > (86400 if snd.url and snd.box["drop"] else 1800) and not r.game:      # 화면도 닫고 게임도 끈 채 30분이면 스스로 끝낸다. 보낸 자료를 아직 못 지웠으면 하루까지 기다린다
                break
        srv.shutdown()
        r.stop()
        eng.save()
        eng.store.close()
    except Exception:
        with open(os.path.join(d, "오류.txt"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S\n") + traceback.format_exc() + "\n")
        if upd and upd.auto:                            # 켜지지 않는 버전이었어도, 고친 버전이 나와 있으면 받아 두었다가 다음에 켤 때 바꾼다
            upd.look()
        raise


if __name__ == "__main__":
    main()
