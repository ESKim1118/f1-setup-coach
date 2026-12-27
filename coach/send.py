"""달린 자료 보내기. 1.4.0부터 이 PC에서 달린 것 가운데 아래에 적은 항목만 제작자의 서버로 보낸다.

이름, 게임 계정, 같이 달린 사람, PC 이름, 파일 위치는 보내지 않는다. PC는 이 PC에서 만든 무작위 번호로만 구분하고, 서버는 그 번호도
해시로만 갖는다. 시각은 번호마다 일정하게 밀어서 적는다(순서와 간격은 맞다).
보내는 것을 바꾸면 사람들에게 보이는 글(app.js의 DATA, README, 설명서)도 함께 고치고 version.py의 NOTICE를 올린다."""
import functools
import gzip
import hashlib
import http.client
import json
import math
import os
import secrets
import socket
import sqlite3
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request
import zlib

from .version import NOTICE, VERSION

LAP = "num track length stype purpose car team equal setup ms s1 s2 clean tyre age fuel0 fuel1 wear".split()
CORNER = "tt vmin vex vend us_in rs_in us_mid rs_out ov_out cs_in cs_out spin sp15 sp25 lockF lockR thr gear lift bk".split()
SUMS = "vmax tf tr spin lockF lockR cs_out cs_in lift brk bp eb geo hz game tc box".split()
HABIT = "brake peak trail thr coast".split()
COND = "mode net formula weather ttemp atemp assist rules abs bb actual hurt wear0 ti bat".split()
TRACE = "step v t th br sr sf x z y st yr gl gg gv sm lf lr fh rh wr wf g tf tr dirt".split()
PICK = "k frm to part lap p n metric conf".split()
PREFS = "method count bias_quali bias_race auto_quali auto_race race".split()
EMPTY = dict(keys={}, pc="", first=0, sent=0, drop=[], told={})
QUIET = 30                                              # 게임 신호가 이만큼(초) 끊기면 보낸다. 달리는 동안에는 보내지 않는다
WAITS = (3, 6, 12, 60, 300, 1800, 10800)                # 보내지 못했을 때 다음에 해 보기까지(초). 서버는 쉬고 있으면 깨는 데 몇 초 걸린다
LONG = 1_200_000                                        # 이보다 긴 랩(ms)은 서버가 받지 않는다


def pick(d, ks):
    """적어 둔 항목만"""
    return {k: d[k] for k in ks if d.get(k) is not None}


def plain(x):
    """셀 수 없는 수(NaN, 무한대)만 비운 것"""
    if isinstance(x, dict):
        return {k: plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [plain(v) for v in x]
    return None if isinstance(x, float) and not math.isfinite(x) else x


def digest(*a):
    return hashlib.sha256("|".join(map(str, a)).encode(), usedforsecurity=False).hexdigest()


def machine():
    """이 PC인지 알아보는 표시(이 PC에만 둔다). 기록 폴더를 다른 PC로 옮기면 그 PC의 번호를 따로 만든다"""
    x = ""
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as h:
                x = str(winreg.QueryValueEx(h, "MachineGuid")[0])
        except OSError:
            pass
    return digest("f1sc", x or socket.gethostname())[:16]


class Refused(Exception):
    """서버가 받지 않는다고 답했다"""
    def __init__(self, code, wait=0):
        super().__init__(code)
        self.code, self.wait = code, wait


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):                     # 다른 주소로 넘기면 보내지 않는다
        return None


def alone(f):
    """하는 동안 번호가 바뀌지 않게 한다"""
    @functools.wraps(f)
    def g(self, *a, **k):
        with self.lock:
            return f(self, *a, **k)
    return g


class Sender:
    """보낼 것을 적어 두었다가, 게임 신호가 끊기면 뒤에서 보낸다. 보내지 못해도 프로그램은 그대로 돌고, 남은 것은 다음에 보낸다.

    상태는 모두 prefs의 한 줄(sender)에 있다. keys: 이 기록을 쓴 PC마다의 번호 / pc: 마지막으로 쓴 PC / first: 번호 전에 저장한 마지막 랩 /
    sent: 보낸 랩 수 / drop: 서버에서 지울 번호들 / wiped: 지운 뒤로 아직 보낸 것이 없는지 / told: PC마다 확인을 누른 알림 글 / stop: 서버가 받지 않는 버전. 보낼 것은 outbox 표에 있다"""

    def __init__(self, engine, url="", age=lambda: 1e9, res=None):
        """url이 비어 있으면 아무것도 보내지 않는다. age: 게임 신호가 끊긴 지 몇 초인지. res: 인증서(roots.pem)가 있는 폴더"""
        self.eng, self.store, self.url, self.age = engine, engine.store, url.rstrip("/"), age
        b = self.store.prefs().get("sender")
        self.box = {**EMPTY, **{k: v for k, v in (b.items() if isinstance(b, dict) else ()) if isinstance(v, type(EMPTY.get(k, v)))}}      # 상한 칸은 처음 값으로 둔다
        good = lambda k: isinstance(k, str) and len(k) == 64 and not set(k) - set("0123456789abcdef")
        self.box.update(keys={p: k for p, k in self.box["keys"].items() if good(k)}, drop=[k for k in self.box["drop"] if good(k)])
        self.pc, self.lock, self.wake = machine(), threading.RLock(), threading.Event()
        self.tries, self.at, self.error = 0, 0.0, ""
        self.said, self.maps, self.led = {}, set(), False      # 켜 둔 동안 적은 추천과 코너 지도, 설정을 적었는지. 서버는 이미 받은 것을 다시 받지 않는다
        self.kept, self.stale = True, False             # 상태를 디스크에 적었는지, outbox에 보내지 않기로 한 것이 남아 있는지(디스크가 가득 찼을 때)
        self.res = res
        if self.url:
            if self.box["pc"] != self.pc or self.pc not in self.box["keys"]:
                self.renew()
            engine.tell = self

    @functools.cached_property
    def http(self):
        """처음 보낼 때 만든다: 이 PC의 인증서나 OpenSSL 설정이 이상해도 프로그램은 켜지고, 보내기만 안 된다"""
        tls = ssl.create_default_context()
        tls.verify_flags &= ~ssl.VERIFY_X509_STRICT     # 백신이 끼워 넣는 인증서에는 빠진 칸이 있기도 하다. 누가 내준 것인지와 주소는 그대로 확인한다
        if self.res:                                    # 새로 깐 Windows에는 서버의 인증서를 확인할 뿌리 인증서가 아직 없을 수 있다
            tls.load_verify_locations(os.path.join(self.res, "roots.pem"))
        return urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler(context=tls))

    # ---- 번호
    @property
    def key(self):
        return self.box["keys"][self.pc]

    def keep(self, must=False, **k):
        """상태를 바꾼다. 디스크가 가득 차서 적지 못해도 켜 둔 동안에는 바뀐 대로 하고, 다음에 다시 적는다. must: 꼭 적어야 한다"""
        self.box, self.kept = {**self.box, **k}, False
        try:
            self.save()
        except sqlite3.Error:
            if must:
                raise

    @alone
    def save(self):
        """아직 적지 못한 상태를 적는다. 그 전에는 새로 적거나 보내지 않는다: 디스크에 없는 번호로 보내면, 껐다 켠 뒤에는 그 자료를 지울 수 없다"""
        if not self.kept:
            self.store.sent(self.box, clear=self.stale)
            self.kept, self.stale = True, False

    @alone
    def renew(self, **k):
        """이 PC의 번호를 쓰기 시작한다(없으면 만든다): 처음이거나, 다른 PC에서 쓰던 기록이거나, 보낸 자료를 지웠을 때.
        그 전에 저장한 랩과 아직 보내지 않은 것은 보내지 않는다"""
        b, self.stale = {**self.box, **k}, True
        self.said, self.maps, self.led = {}, set(), False
        self.tries, self.at, self.error = 0, 0.0, ""
        self.keep(**dict(b, keys={self.pc: secrets.token_hex(32), **b["keys"]}, pc=self.pc, first=self.store.last()))

    @alone
    def wipe(self):
        """보낸 자료를 지운다. 지울 번호를 적어 두고 새 번호로 바꾼다. 서버에서 지우는 일은 뒤에서, 연결될 때까지 다시 해 본다"""
        self.renew(drop=list(dict.fromkeys([*self.box["drop"], *self.box["keys"].values()])), keys={}, sent=0, wiped=True)
        self.wake.set()

    @alone
    def seen(self):
        """알림의 '확인'을 눌렀다. 글이 바뀔 때까지 이 PC에서는 다시 보이지 않는다"""
        self.keep(told={**self.box["told"], self.pc: NOTICE})

    # ---- 보낼 것 적기. 생긴 그 자리에서 보낼 모양 그대로 적어 두고, 보내면 지운다
    def put(self, t, o, k=None):
        """적었으면 True. 이상한 값 하나나 가득 찬 디스크 때문에 기록이 멈추지 않게 한다"""
        o = dict(t=t, k=k or secrets.token_hex(6), **o)
        text = lambda o: json.dumps(o, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()
        try:
            try:
                b = text(o)
            except ValueError:
                b = text(plain(o))
            self.save()
            self.store.put_out(t, o["k"], zlib.compress(b, 6))
            return True
        except (ValueError, TypeError, KeyError, sqlite3.Error):
            return False

    def when(self, ts):
        return int(ts) + int(digest(self.key, "t")[:8], 16) % 86400

    def lap_id(self, r):
        return digest(self.key, r["ts"], r["uid"], r["num"], r["ms"])[:12]

    def session(self, uid):
        return digest(self.key, uid)[:10]

    @alone
    def lap(self, r, trace, cm, used):
        """랩 하나와, 그 랩을 나눈 코너 지도. used: 프로그램이 추천에 쓰는 랩인지"""
        if r["ms"] > LONG or r.get("id", math.inf) <= self.box["first"]:      # 저장하고 나서 여기에 오기 전에 지우기를 눌렀다
            return
        if not self.led:                                # 설정은 켜고 나서 첫 랩과 함께 적는다. 달리지 않으면 아무것도 보내지 않는다
            self.led = self.event("prefs", **pick(self.eng.prefs, PREFS))
        m = dict(track=r["track"], length=r["length"], corners=[pick(c, ("n", "p", "a", "b", "c", "dir")) for c in cm])
        mk = digest("map", json.dumps(m, sort_keys=True))[:12]
        if mk not in self.maps and self.put("map", m, mk):
            self.maps.add(mk)
        s = r["sums"]
        o = dict(pick(r, LAP), ts=self.when(r["ts"]), s=self.session(r["uid"]), app=VERSION, why=[w for w in r["why"].split(", ") if w], map=mk, used=int(used),
                 corners=[c and pick(c, CORNER) for c in r["corners"]], sums=dict(pick(s, SUMS), st=pick(s.get("st") or {}, HABIT)), cond=pick(s.get("cond") or {}, COND),
                 trace=trace and pick(trace, TRACE))
        self.put("lap", o, self.lap_id(r))

    def fresh(self, track, car, sk=None):
        """번호를 만든 뒤에 이 차(와 셋업)로 달린 적이 있는지. 옛 기록을 보다가 누른 것은 보내지 않는다"""
        return any(r["id"] > self.box["first"] and r["track"] == track and r["car"] == car and sk in (None, r["skey"]) for r in self.eng.rows)

    @alone
    def event(self, t, **o):
        return (t not in ("feel", "skip", "plan") or self.fresh(o["track"], o["car"], o.get("skey"))) and self.put(t, dict(o, ts=self.when(time.time())))

    def plan(self, key, p, sizes):
        """화면에 나온 추천. 권하는 값이나 예상이 달라졌을 때만 다시 적는다. 권할 것이 없으면 picks가 비어 있다"""
        a = p.get("asked") or [[], []]
        o = dict(track=key[0], car=key[1], purpose=key[2], skey=p["skey"], setup=p["setup"], state=p["state"], n=p["n"], picks=[pick(r, PICK) for r in p["picks"]], feels=a[0], skips=a[1], app=VERSION)
        if p["picks"]:
            o["target"] = p.get("target") or {**p["setup"], **{r["k"]: float(r["to"]) for r in p["picks"]}}
        if sizes:
            o["size"] = [round(x, 3) for x in sizes]
        sig = json.dumps([[(r["k"], r["frm"], r["to"], r.get("part"), round(r.get("lap") or 0, 2), round(r.get("p") or 0, 1)) for r in p["picks"]], o["feels"], o["skips"]])
        k = (*key, p["skey"])
        with self.lock:
            if self.said.get(k) != sig and self.event("plan", **o):
                self.said[k] = sig

    @alone
    def hide(self, rows):
        L = [self.lap_id(r) for r in rows if r["id"] > self.box["first"]]
        for i in range(0, len(L), 5000):                # 서버가 한 줄에 받는 만큼씩
            self.event("hide", laps=L[i:i + 5000])

    def prefs(self):
        if self.led:
            self.event("prefs", **pick(self.eng.prefs, PREFS))

    # ---- 보내기
    def call(self, path, key, body):
        r = urllib.request.Request(self.url + path, data=body, method="POST", headers={
            "Authorization": "Bearer " + key, "Content-Type": "application/octet-stream", "User-Agent": "f1-setup-coach/" + VERSION})
        try:
            with self.http.open(r, timeout=30) as h:
                o = json.loads(h.read(1 << 16))
        except urllib.error.HTTPError as e:
            w = e.headers.get("Retry-After") or ""
            e.close()
            raise Refused(e.code, int(w) if w.isdigit() else 0) from None
        if not isinstance(o, dict) or o.get("ok") is not True:
            raise ValueError("알 수 없는 답")
        return o

    @staticmethod
    def why(e):
        if isinstance(e, Refused):
            return "이 버전에서는 더 보내지 않습니다. 업데이트하면 다시 보냅니다." if e.code == 426 else "서버가 지금은 받지 않습니다. 나중에 다시 보냅니다."
        if isinstance(e, sqlite3.Error):
            return "기록 파일에 쓰지 못해서 보내지 못했습니다. 디스크에 빈 공간이 있는지 확인해 주세요."
        return "서버에 연결하지 못했습니다. 나중에 다시 보냅니다." if isinstance(e, (OSError, ValueError, http.client.HTTPException)) else f"{type(e).__name__}: {e}"

    def clear(self):
        """지우기로 한 번호의 자료를 서버에서 지운다"""
        for k in self.box["drop"]:
            self.call("/v1/forget", k, b"")
            with self.lock:
                self.keep(drop=[x for x in self.box["drop"] if x != k])

    def step(self):
        """한 묶음을 보낸다. 더 보낼 것이 있을 수 있으면 True"""
        with self.lock:
            self.save()
            key, L = self.key, self.store.outbox(VERSION, max(1, 8 >> self.tries))      # 느린 인터넷에서도 끝나게, 실패하면 덜 보낸다
            text, good, ok, no, n = [json.dumps(dict(app=VERSION))], [], [], [], 0
            for i, kind, b in L:
                try:
                    text.append(zlib.decompress(b).decode())
                    good.append((i, kind))
                except (zlib.error, ValueError, TypeError):      # 파일이 상해서 읽을 수 없는 줄은 버린다
                    ok.append(i)
            if good and self.box.get("wiped"):          # 답을 받지 못해도 서버에는 있을 수 있다. 이제부터는 '모두 지웠습니다'라고 하지 않는다
                self.keep(must=True, wiped=False)
        if not L:
            return False
        bad = self.call("/v1/laps", key, gzip.compress("\n".join(text).encode(), 6, mtime=0)).get("bad") if good else []
        for j, (i, kind) in enumerate(good):
            if j in (bad or []):
                no.append(i)
            else:
                ok.append(i)
                n += kind == "lap"
        with self.lock:
            if self.key == key:                         # 보내는 사이에 지우기를 눌렀으면 그대로 둔다
                box = {**self.box, "sent": self.box["sent"] + n}
                self.store.sent(box, ok, no, VERSION)
                self.box, self.kept = box, True
        return True

    def due(self):
        """지금 보내도 되는지"""
        return self.box.get("stop") != VERSION and self.age() > QUIET

    def turn(self):
        """할 일을 한 번 한다. 이어서 할 것이 있으면 True"""
        try:
            self.save()
        except sqlite3.Error:                           # 디스크가 가득 차 있어도 서버에서 지우는 일은 한다
            pass
        if time.monotonic() < self.at:
            return False
        key = self.key
        try:
            self.clear()
            more = self.due() and self.step()
            self.tries, self.at, self.error = 0, 0.0, ""
            return more
        except Exception as e:                          # 끄는 중이라 기록 파일이 닫혔을 때도 여기로 온다
            code, wait = getattr(e, "code", 0), max(min(getattr(e, "wait", 0), 86400), WAITS[min(self.tries, len(WAITS) - 1)])
            with self.lock:
                if code == 410 and self.key == key:     # 이 번호의 자료를 다른 곳(복사한 폴더)에서 지웠다. 새 번호로 이어 간다
                    self.renew(keys={p: k for p, k in self.box["keys"].items() if p != self.pc}, sent=0)
                    return False
                if code == 426:                         # 이 버전에서는 그만 보낸다
                    self.keep(stop=VERSION)
                self.error, self.tries = self.why(e), self.tries + 1
                self.at = time.monotonic() + (min(wait, 60) if self.box["drop"] else wait)      # 지우기는 오래 미루지 않는다
            return False

    def start(self):
        if self.url:
            threading.Thread(target=self.run, daemon=True, name="send").start()

    def run(self):
        if not self.box["drop"]:
            self.wake.wait(10)
        while True:
            self.wake.clear()
            try:
                while self.turn():
                    time.sleep(.5)
            except Exception:                           # 디스크가 가득 차서 상태도 적지 못했다. 다음에 다시 한다
                pass
            self.wake.wait(max(1, min(20, self.at - time.monotonic())) if self.at else 20)

    def status(self):
        """화면에 보일 것. old: 번호를 만들기 전에 달린 랩이 있는지, told: 알림을 확인했는지, drop: 아직 지우는 중인지, wiped: 다 지웠고 그 뒤로 보낸 것이 없는지"""
        b = self.box
        return dict(sent=b["sent"], left=0 if self.stale else self.store.left(VERSION), old=b["first"] > 0, told=b["told"].get(self.pc) == NOTICE, drop=bool(b["drop"]), wiped=bool(b.get("wiped") and not b["drop"]),
                    error=self.why(Refused(426)) if b.get("stop") == VERSION and not b["drop"] else self.error)
