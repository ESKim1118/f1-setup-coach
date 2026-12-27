"""신호를 랩 단위로 묶는다."""
import math
import time
from collections import deque

from . import packets as P
from .const import KEYS, QUALI, RACE

DEG = math.degrees
FIELDS = ("d", "t", "v", "th", "br", "st", "g", "sf", "sr", "wr", "wf", "yr", "x", "z", "tf", "tr",
          "y", "gl", "gg", "gv", "sm", "lf", "lr", "fh", "rh",  # 높이(m), 가속도 센서(g), 직선 모드, 앞뒤 바퀴 하중(N), 앞뒤 차고(mm)
          "dirt")                                             # 바퀴가 하나라도 풀이나 자갈을 밟고 있는지


class Lap:
    def __init__(self, num):
        self.num = num
        self.s = {k: [] for k in FIELDS}
        self.invalid = False
        self.pit = False
        self.out = False              # 아웃랩
        self.inlap = False            # 게임이 인랩이라고 표시한 랩
        self.sc = False
        self.flash = False
        self.s1 = self.s2 = 0
        self.t_last = 0
        self.wear0 = self.wear1 = None
        self.fuel0 = self.fuel1 = None
        self.setup = None
        self.mixed = False            # 랩 중간에 셋업이 바뀜
        self.tyre = self.actual = self.age = None
        self.bb = {}
        self.tc = {}                  # 트랙션 컨트롤(0 끔, 1 중간, 2 전체)마다 몇 번 왔는지
        self.wing = 0

    def add(self, r):
        s = self.s
        d = s["d"]
        if d and r["d"] < d[-1] - 1:              # 되감기(플래시백): 뒤로 간 만큼 지운다
            if r["d"] < d[-1] - 30:
                self.flash = True
            while d and d[-1] >= r["d"]:
                for k in FIELDS:
                    s[k].pop()
        elif d and r["d"] - d[-1] < 0.4:           # 서 있거나 같은 위치
            return
        for k in FIELDS:
            s[k].append(r[k])


class Session:
    """세션 하나(같은 UID)의 상태."""

    def __init__(self, uid, game):
        self.uid, self.game = uid, "%d.%02d" % game      # 게임 버전
        self.info = {}
        self.team = None
        self.tt_equal = None
        self.setup = None
        self.setup_new = False
        self.stat = {}
        self.wear = None
        self.wing = 0
        self.open = False             # 액티브 윙이 직선 모드인지
        self.lap = None
        self.wait = None              # 랩타임이 확정되기를 기다리는 랩
        self.frame = None
        self.buf = {}
        self.has = set()              # 이 세션에 온 적이 있는 센서 신호
        self.last_ms = 0
        self.prev_last = 0

    @property
    def equal(self):
        if self.info.get("stype") == 18 and self.tt_equal is not None:
            return bool(self.tt_equal)
        return bool(self.info.get("equal"))


class Recorder:
    """신호를 받아 완주한 랩을 on_lap(session, lap, time_ms)으로 넘긴다."""

    def __init__(self, on_lap, on_setup=None):
        self.on_lap, self.on_setup = on_lap, on_setup
        self.s = None
        self.live = {}
        self.t, self.gaps = 0.0, deque(maxlen=300)      # 마지막 신호의 게임 시각과, 신호 사이의 간격(초)

    @property
    def hz(self):
        """게임이 지금 1초에 몇 번 보내는지. 게임에서 10, 20, 30, 60 가운데 고르므로 10 단위로 본다. 아직 모르면 0"""
        return int(round(len(self.gaps) / sum(self.gaps), -1)) if len(self.gaps) >= 30 else 0

    def feed(self, d):
        h = P.header(d)
        size = P.SIZE.get(h.id)
        if size is None or len(d) < size:
            return
        if self.s is None or self.s.uid != h.uid:
            if h.uid == 0:
                return
            self.s = Session(h.uid, h.game)
        s, me = self.s, h.me
        if me >= P.CARS:
            return
        if h.id in (0, 2, 6, 13):
            if s.frame != h.oframe:
                if 0 < h.t - self.t < .15:          # 일시정지, 되감기, 차고에서 시간을 건너뛸 때는 세지 않는다
                    self.gaps.append(h.t - self.t)
                self.t = h.t
                self._flush(s)
                s.frame = h.oframe
            if h.id == 2:
                s.buf["lap"] = P.lap(d, me)
            elif h.id == 6:
                s.buf["tel"] = P.telemetry(d, me)
            elif h.id == 13:
                s.buf["ex"] = P.motion_ex(d)
            else:
                s.buf["mo"] = P.motion(d, me)
        elif h.id == 1:
            s.info = P.session(d)
            if s.lap and s.info["sc"] in (1, 2):
                s.lap.sc = True
        elif h.id == 4:
            s.team = P.participant(d, me)["team"]
        elif h.id == 14:
            t = P.time_trial(d)
            s.tt_equal = t["equal"]
        elif h.id == 5:
            v = P.setup(d, me)
            if v["FS"] == 0 and v["RS"] == 0:      # 아직 값이 안 온 빈 셋업
                return
            if s.setup is None or any(v[k] != s.setup[k] for k in KEYS):
                s.setup = v
                if s.lap:
                    if s.lap.s["d"] and s.lap.s["d"][-1] > 150 and s.lap.setup is not None:
                        s.lap.mixed = True
                    s.lap.setup = v
                if self.on_setup:
                    self.on_setup(s, v)
            else:
                s.setup = v
        elif h.id == 16:
            s.open = P.wing(d, me)
        elif h.id == 7:
            s.stat = P.status(d, me)
        elif h.id == 10:
            v = P.damage(d, me)
            s.wear, s.wing = v["wear"], v["wing"]
        elif h.id == 3 and d[29:33] == b"SEND":
            self._flush(s)

    # ---- 프레임 하나 완성
    def _flush(self, s):
        b, s.buf = s.buf, {}
        L, T = b.get("lap"), b.get("tel")
        if not L:
            return
        if s.wait:                                  # 지난 랩 시간 확정
            lap, seen, t0 = s.wait
            if L["last"] and (L["last"] != seen or time.monotonic() - t0 > 1.0 or L["cur"] > 1500):
                s.wait = None
                self._done(s, lap, L["last"])
            elif L["cur"] > 5000:
                s.wait = None
        if s.lap is None or L["num"] != s.lap.num:
            old = s.lap
            if old and L["num"] == old.num + 1 and old.s["d"]:
                self._end(s, old)
                if L["last"] and L["last"] != s.prev_last:
                    self._done(s, old, L["last"])
                    s.wait = None
                else:
                    s.wait = (old, s.prev_last, time.monotonic())
            s.lap = self._begin(s, L["num"])
        lap = s.lap
        if L["last"]:
            s.prev_last = L["last"]
        # 퀄리에서는 아웃랩과 플라잉 랩의 번호가 같다(아웃랩 동안 랩타임은 0). 기록이 다시 0부터 시작하면 새 랩으로 본다.
        d = lap.s["d"]
        if d and (L["cur"] == 0 or L["ld"] < 0 or (L["cur"] < 1500 and L["ld"] < 150 and d[-1] > 1000)):
            lap = s.lap = self._begin(s, L["num"])
        # 랩이 바뀐 직후 몇 프레임은 지난 랩의 표시가 남아 있다
        if L["cur"] > 300 and L["ld"] > 20:
            lap.invalid |= bool(L["invalid"])
            lap.pit |= bool(L["pit"])
            lap.out |= L["status"] in (0, 3)
            lap.inlap |= L["status"] == 2
        if L["s1"]:
            lap.s1 = L["s1"]
        if L["s2"]:
            lap.s2 = L["s2"]
        if lap.setup is None and s.setup:
            lap.setup = s.setup
        self.live = dict(ld=L["ld"], cur=L["cur"], last=L["last"], num=L["num"], pos=L["pos"], pit=L["pit"],
                         status=L["status"], invalid=L["invalid"], v=T["v"] if T else None)
        if not T or L["ld"] < 0 or L["cur"] == 0:
            return
        if lap.wear0 is None and s.wear:
            lap.wear0 = s.wear
        st = s.stat
        if st:
            if lap.fuel0 is None:
                lap.fuel0 = st["fuel"]
            lap.fuel1 = st["fuel"]
            if lap.tyre is None:
                lap.tyre, lap.actual, lap.age = st["tyre"], st["actual"], st["age"]
            lap.bb[st["bb"]] = lap.bb.get(st["bb"], 0) + 1
            lap.tc[st["tc"]] = lap.tc.get(st["tc"], 0) + 1
        lap.wear1 = s.wear or lap.wear1
        lap.wing = max(lap.wing, s.wing)
        if T["br"] > .05:                               # 게임은 브레이크를 밟으면 직선 모드를 닫는다. 닫혔다는 신호를 놓쳐도 열린 채로 두지 않는다
            s.open = False
        ex, mo = b.get("ex"), b.get("mo")
        s.has |= {k for k in ("ex", "mo") if k in b}
        if any(k not in b for k in s.has):              # 오던 신호가 이 순간만 빠졌다. 0으로 적지 않고 건너뛴다
            return
        r = dict(d=L["ld"], t=L["cur"], v=T["v"], th=T["th"], br=T["br"], st=T["st"], g=T["g"],
                 tf=(T["surf"][2] + T["surf"][3]) / 2, tr=(T["surf"][0] + T["surf"][1]) / 2,
                 x=mo["x"] if mo else 0.0, z=mo["z"] if mo else 0.0, sm=float(s.open),
                 dirt=any(2 < x < 9 for x in T["road"]))      # 3 바위, 4 자갈, 5 진흙, 6 모래, 7 풀, 8 물
        for k in ("y", "gl", "gg", "gv"):
            r[k] = mo[k] if mo else 0.0
        if ex:
            sa, sr, fz = ex["sa"], ex["sr"], ex["fz"]
            r.update(lf=fz[2] + fz[3], lr=fz[0] + fz[1], fh=ex["fh"] * 1000, rh=ex["rh"] * 1000)
            r.update(sf=DEG((sa[2] + sa[3]) / 2), sr=DEG((sa[0] + sa[1]) / 2),
                     wr=max(sr[0], sr[1]) if T["br"] < 0.05 else min(sr[0], sr[1]),
                     wf=min(sr[2], sr[3]), yr=ex["yr"])
        else:
            r.update(sf=0.0, sr=0.0, wr=0.0, wf=0.0, yr=0.0, lf=0.0, lr=0.0, fh=0.0, rh=0.0)
        lap.add(r)

    def _begin(self, s, num):
        lap = Lap(num)
        lap.setup = s.setup
        lap.sc = s.info.get("sc") in (1, 2)
        return lap

    def _end(self, s, lap):
        lap.wear1 = s.wear or lap.wear1

    def _done(self, s, lap, ms):
        n = s.info.get("length") or 0
        d = lap.s["d"]
        if not n or len(d) < 60 or d[0] > 120 or d[-1] < n - 120 or not lap.setup or ms < 30000:
            return
        if any(b - a > 150 for a, b in zip(d, d[1:])):     # 신호가 크게 끊긴 랩
            return
        self.on_lap(s, lap, ms)


def purpose(info, fuel_laps, forced="auto"):
    """이 주행이 퀄리용인지 레이스용인지. 연습은 남은 기름으로 짐작한다."""
    t = info.get("stype", 0)
    if forced in ("quali", "race"):
        return forced
    if t in QUALI:
        return "quali"
    if t in RACE:
        return "race"
    return "race" if (fuel_laps or 0) > 5 else "quali"
