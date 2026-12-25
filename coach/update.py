"""새 버전 확인과 교체. GitHub 릴리스만 보고, '내 기록' 폴더는 건드리지 않는다.

순서: 새 버전을 _update 폴더에 받아 검사해 둔다 → 다음에 켤 때(또는 '지금 바꾸기') 받아 둔 새 프로그램이 옛 파일과 자리를 바꾼다.
실행 중인 프로그램은 자기 파일을 바꿀 수 없어서, 바꾸는 일은 새 프로그램이 맡는다. 실패하면 옛 파일을 되돌린다."""
import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile

from .version import REPO, VERSION

EXE, ASSET = "F1 셋업 코치.exe", "F1-Setup-Coach.zip"
PARTS = ("_internal", EXE, "설명서.txt")
MAX = 200 << 20


def num(v):
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", v or "")
    return tuple(map(int, m.groups())) if m else None


def spawn(exe, *args):
    """다른 자리의 우리 프로그램을 켠다(실행 환경을 물려주지 않게)."""
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    subprocess.Popen([exe, *args], cwd=os.path.dirname(exe), close_fds=True, env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})


class Updater:
    def __init__(self, base, feed=None):
        self.base, self.dir = base, os.path.join(base, "_update")
        self.mark = os.path.join(self.dir, "ready.json")
        self.feed = feed or (f"https://api.github.com/repos/{REPO}/releases/latest" if REPO else None)
        self.src = feed.rsplit("/", 1)[0] + "/" if feed else f"https://github.com/{REPO}/releases/download/"
        self.ready, self.error, self.checked = None, "", None

    def _mark(self):
        try:
            with open(self.mark, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def staged(self):
        """받아 둔 새 프로그램의 자리(지금보다 새 버전일 때만)"""
        v, exe = num(self._mark().get("version")), os.path.join(self.dir, "new", EXE)
        return exe if v and v > num(VERSION) and os.path.isfile(exe) else None

    def launch(self, *args):
        exe = self.staged()
        if exe:
            spawn(exe, "--apply", self.base, *args)
        return bool(exe)

    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        time.sleep(3)
        if os.path.isdir(self.dir) and not self.staged() and not self._mark().get("failed"):
            shutil.rmtree(self.dir, ignore_errors=True)      # 바꾸고 남은 것
        while self.feed:
            try:
                self.check()
                self.error = ""
            except Exception as e:                            # 인터넷이 없어도 프로그램은 그대로 쓴다
                self.error = f"{type(e).__name__}: {e}"
            time.sleep(6 * 3600)

    def _get(self, url, limit):
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "f1-setup-coach"}), timeout=20) as r:
            if self.feed.startswith("https:") and not r.url.startswith("https:"):
                raise ValueError("안전하지 않은 주소")
            b = r.read(limit + 1)
        if len(b) > limit:
            raise ValueError("파일이 너무 큼")
        return b

    def check(self):
        if self.staged():
            self.ready = self._mark()["version"]
            return
        o = json.loads(self._get(self.feed, 1 << 20))
        v, self.checked = num(o.get("tag_name")), time.time()
        if not v or v <= num(VERSION) or self._mark().get("failed") == o["tag_name"].lstrip("v"):
            return
        a = next((x for x in o.get("assets", []) if x.get("name") == ASSET), None)
        want = (a or {}).get("digest") or ""
        if not a or not want.startswith("sha256:") or not a["browser_download_url"].startswith(self.src):
            raise ValueError("배포 파일이 올바르지 않음")
        b = self._get(a["browser_download_url"], MAX)
        if hashlib.sha256(b).hexdigest() != want[7:].lower():
            raise ValueError("받은 파일이 손상됨")
        self._stage(b, o["tag_name"].lstrip("v"))

    def _stage(self, b, version):
        shutil.rmtree(self.dir, ignore_errors=True)
        new = os.path.join(self.dir, "new")
        os.makedirs(new)
        z = os.path.join(self.dir, "dl.zip")
        with open(z, "wb") as f:
            f.write(b)
        with zipfile.ZipFile(z) as f:
            L = [i for i in f.infolist() if not i.is_dir()]
            if sum(i.file_size for i in L) > MAX:
                raise ValueError("파일이 너무 큼")
            for i in L:                                       # 맨 위 폴더 이름을 떼고, 우리가 아는 것만 푼다
                p = i.filename.replace("\\", "/").split("/")[1:]
                if not p or p[0] not in PARTS or any(x in ("", ".", "..") or ":" in x for x in p):
                    raise ValueError(f"예상하지 못한 파일: {i.filename}")
                t = os.path.join(new, *p)
                os.makedirs(os.path.dirname(t), exist_ok=True)
                with f.open(i) as r, open(t, "wb") as w:
                    shutil.copyfileobj(r, w)
        os.remove(z)
        if not os.path.isfile(os.path.join(new, EXE)) or not os.path.isdir(os.path.join(new, "_internal")):
            raise ValueError("배포 파일에 프로그램이 없음")
        with open(self.mark, "w", encoding="utf-8") as f:
            json.dump(dict(version=version), f)
        self.ready = version


def _retry(f, *a, wait=40):
    end = time.time() + wait
    while True:
        try:
            return f(*a)
        except OSError:
            if time.time() > end:
                raise
            time.sleep(.4)


def apply(base, args=()):
    """새 프로그램이 부른다: 옛 프로그램이 꺼지기를 기다렸다가 파일을 바꾸고, 바뀐 프로그램을 켠다."""
    d = os.path.join(base, "_update")
    new, old = os.path.join(d, "new"), os.path.join(d, "old")
    moved = []
    try:
        shutil.rmtree(old, ignore_errors=True)
        os.makedirs(old)
        for n in PARTS:
            p = os.path.join(base, n)
            if os.path.exists(p):
                _retry(os.rename, p, os.path.join(old, n))
                moved.append(n)
        for n in PARTS:
            s, t = os.path.join(new, n), os.path.join(base, n)
            if os.path.isdir(s):
                shutil.copytree(s, t)
            elif os.path.isfile(s):
                shutil.copy2(s, t)
        os.remove(os.path.join(d, "ready.json"))
    except Exception as e:
        for n in moved:
            t = os.path.join(base, n)
            if os.path.isdir(t):
                shutil.rmtree(t, ignore_errors=True)
            elif os.path.exists(t):
                os.remove(t)
            _retry(os.rename, os.path.join(old, n), t, wait=10)
        with open(os.path.join(d, "ready.json"), "w", encoding="utf-8") as f:      # 같은 버전을 끝없이 다시 시도하지 않게
            json.dump(dict(failed=VERSION, error=f"{type(e).__name__}: {e}"), f, ensure_ascii=False)
    spawn(os.path.join(base, EXE), *args)
