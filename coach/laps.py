"""신호를 랩 단위로 묶는다."""
import math
import time
from collections import deque

from . import packets as P
from .const import KEYS, QUALI, RACE, TEAMS

DEG = math.degrees
FIELDS = ("d", "t", "v", "th", "br", "st", "g", "sf", "sr", "wr", "wf", "yr", "x", "z", "tf", "tr",
          "y", "gl", "gg", "gv", "sm", "lf", "lr", "fh", "rh",  # 높이(m), 가속도 센서(g), 직선 모드, 앞뒤 바퀴 하중(N), 앞뒤 차고(mm)
          "dirt")                                             # 바퀴가 하나라도 풀이나 자갈을 밟고 있는지
HEAVY = 15                                                  # 연습에서 이보다(kg) 많이 싣고 나가면 레이스처럼 길게 달리는 것으로 본다. 게임이 처음에 싣는 10kg은 보통의 시험 주행이다(여섯 랩에서 열 랩). 전체의 25%인 레이스에는 17~19kg이 든다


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
        self.fuel0 = self.fuel1 = self.load = None      # 랩을 시작할 때, 마지막으로 온 값, 차고에서 싣고 나온 것(Session.load)
        self.setup = None
        self.mixed = False            # 랩 중간에 셋업이 바뀜
        self.tyre = self.actual = self.age = None
        self.bb = {}
        self.tc = {}                  # 트랙션 컨트롤(0 끔, 1 중간, 2 전체)마다 몇 번 왔는지
        self.wing = 0
        self.hurt = None
        self.bat = self.ti = None     # 배터리와 타이어 속 온도: (랩을 시작할 때, 마지막으로 온 값)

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
        self.setup = self.odd = None    # odd: 달리는 중에 온 다른 셋업과 처음 온 때
        self.setup_new = False
        self.stat = {}
        self.load = self.tank = None    # 차고에서 싣고 나온 기름(kg)과 방금 온 값. 다시 나갈 때까지 load는 그대로다
        self.home = False               # 차고에 있는지
        self.park = self.next = None    # 차고에 들어왔을 때의 기름과, 차고에서 바꿔 놓은 기름(다음에 싣고 나갈 양. 바꾸지 않았으면 None)
        self.wear = None
        self.wing, self.hurt = 0, None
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

    @property
    def purpose(self):
        f = self.load if self.next is None else self.next
        return purpose(self.info, self.stat.get("fuel") if f is None else f)


class Recorder:
    """신호를 받아 완주한 랩을 on_lap(session, lap, time_ms)으로 넘긴다."""

    def __init__(self, on_lap, on_setup=None, on_quit=None):
        """on_quit(session, lap, 거리): 끝내지 않고 그만둔 랩"""
        self.on_lap, self.on_setup, self.on_quit = on_lap, on_setup, on_quit
        self.s = None
        self.live = {}
        self.t, self.gaps = 0.0, deque(maxlen=300)      # 마지막 신호의 게임 시각과, 신호 사이의 간격(초)

    @property
    def hz(self):
        """게임에서 고른 전송 빈도(10, 20, 30, 60). 아직 모르면 0"""
        g = sorted(list(self.gaps)[-40:])                   # 최근 것만 보므로 게임에서 빈도를 바꾸면 2초쯤 만에 따라간다
        g = [x for x in g if .45 < x / g[len(g) // 2] < 2.2]  # 바꾸기 전의 간격과 끊긴 것은 빼고 평균을 낸다. 게임은 장면을 그릴 때 보내므로 60Hz라도 간격이 15·15·20ms처럼 고르지 않다
        if len(g) < 20:
            return 0
        f = len(g) / sum(g)                                   # 30Hz로 받으면 30을 넘지 않는다. 그보다 많으면 60Hz로 두었는데 게임이 초당 60장을 그리지 못하는 것이다
        return 60 if f > 33 else min((10, 20, 30), key=lambda r: abs(math.log(f / r)))

    def feed(self, d):
        h = P.header(d)
        size = P.SIZE.get(h.id)
        if size is None or len(d) < size:
            return
        if self.s is None or self.s.uid != h.uid:
            if h.uid == 0:
                return
            self._quit(self.s)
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
            # 달리는 중에 바꿀 수 있는 것은 디프와 브레이크 밸런스뿐이다. 랩을 다시 시작한 뒤 5초쯤은 게임이 다른 셋업을 보내므로, 달리는 중에 온 다른 값은 7초 넘게 이어질 때만 받는다
            if s.setup and self.live.get("status") == 1 and not self.live.get("pit") and (self.live.get("cur") == 0 or s.odd) and any(v[k] != s.setup[k] for k in KEYS if k not in ("on", "BB")):
                if not s.odd or any(v[k] != s.odd[0][k] for k in KEYS):
                    s.odd = v, h.t
                if h.t - s.odd[1] < 7:
                    return
            s.odd = None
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
            s.wear, s.wing, s.hurt = v["wear"], v["wing"], v["hurt"]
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
            old, fin = s.lap, False
            if old and L["num"] == old.num + 1 and old.s["d"]:
                self._end(s, old)
                fin = bool(L["last"] and L["last"] != s.prev_last)
                s.wait = None if fin else (old, s.prev_last, time.monotonic())
            else:
                self._quit(s)
            s.lap = self._begin(s, L["num"])
            if fin:                                     # 새 랩을 먼저 열어 둔다: 저장하다가 오류가 나도 같은 랩을 신호마다 되풀이하지 않고 다음 랩을 받는다
                s.prev_last = L["last"]
                self._done(s, old, L["last"])
        lap, st = s.lap, s.stat
        if L["last"]:
            s.prev_last = L["last"]
        if st:
            f = st["fuel"]
            if L["status"] and (s.load is None or s.home or f > s.load or s.tank - f > 3):      # 뒤의 둘: 차고에 있던 신호를 놓쳤다. 되감기로는 싣고 나온 것보다 늘지 않고, 한꺼번에 3kg이 줄지도 않는다
                s.load = f
            if L["status"]:
                s.next = None
            elif not s.home:
                s.park = f
            elif s.next is not None or abs(f - s.park) > .3:
                s.next = f
            s.home, s.tank = L["status"] == 0, f
        # 퀄리에서는 아웃랩과 플라잉 랩의 번호가 같다(아웃랩 동안 랩타임은 0). 기록이 다시 0부터 시작하면 새 랩으로 본다.
        d = lap.s["d"]
        if d and (L["cur"] == 0 or L["ld"] < 0 or (L["cur"] < 1500 and L["ld"] < 150 and d[-1] > 1000)):
            self._quit(s)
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
        if st:
            if lap.fuel0 is None:
                lap.fuel0, lap.load = st["fuel"], s.load
            lap.fuel1 = st["fuel"]
            if lap.tyre is None:
                lap.tyre, lap.actual, lap.age = st["tyre"], st["actual"], st["age"]
            lap.bb[st["bb"]] = lap.bb.get(st["bb"], 0) + 1
            lap.tc[st["tc"]] = lap.tc.get(st["tc"], 0) + 1
            lap.bat = (lap.bat or (st["bat"],))[0], st["bat"]
        lap.ti, lap.hurt = (lap.ti or (T["inner"],))[0:1] + (T["inner"],), s.hurt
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
                 x=mo["x"] if mo else 0.0, z=mo["z"] if mo else 0.0, sm=float(s.open or T["drs"] == 1 and s.team not in TEAMS),      # 2026 시즌 차가 아니면 DRS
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

    def _quit(self, s):
        """끝내지 않고 다시 시작한 랩. 자주 그만두는 셋업은 끝낸 랩만 보면 멀쩡해 보인다"""
        lap = s and s.lap
        if self.on_quit and lap and lap.s["d"] and lap.s["d"][-1] > 300 and not (lap.pit or lap.out or lap.inlap) and lap.setup:
            try:
                self.on_quit(s, lap, lap.s["d"][-1])
            except (ValueError, OverflowError):         # 셋업 신호에 셀 수 없는 값이 있었다. 여기서 멈추면 다음 세션이 열리지 않는다
                pass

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


def cond(s, lap):
    """랩의 조건. 셋업의 효과와 섞이지 않게, 나중에 조건이 같은 랩끼리 견주려고 남긴다"""
    out = {k: s.info.get(k) for k in ("mode", "net", "formula", "weather", "ttemp", "atemp", "assist", "rules")}
    out.update(abs=s.stat.get("abs"), actual=lap.actual, hurt=lap.hurt, bb=[min(lap.bb), max(lap.bb)] if lap.bb else None, wear0=lap.wear0 and [round(x, 2) for x in lap.wear0])
    if lap.ti:                                          # 타이어 속 온도(℃): 시작할 때 앞, 뒤, 끝날 때 앞, 뒤
        out["ti"] = [round((t[i] + t[i + 1]) / 2) for t in lap.ti for i in (2, 0)]
    if lap.bat:                                         # 배터리(MJ): 시작, 끝, 쓴 양, 채운 양, 채울 수 있는 양
        out["bat"] = [round(x / 1e6, 2) for x in (lap.bat[0][0], *lap.bat[1])]
    return {k: v for k, v in out.items() if v is not None}


def purpose(info, load):
    """이 주행이 퀄리용인지 레이스용인지. 연습은 차고에서 싣고 나온 기름(load, kg)으로 정한다: 달리는 동안 바뀌지 않는다"""
    t = info.get("stype", 0)
    return "race" if t in RACE or t not in QUALI and (load or 0) > HEAVY else "quali"
