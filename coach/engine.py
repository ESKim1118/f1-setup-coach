"""수신 → 랩 저장 → 분석 → 추천을 잇고, 화면에 보낼 내용을 만든다."""
import json
import os
import sqlite3
import sys
import threading
import time
import traceback

from . import analyze as A
from . import cause
from . import drill
from . import effect
from . import laps as L
from . import physics
from . import road
from . import style
from . import views
from .advise import (CHOSEN, CLEAR, EPS, FEEL, FEEL_GROUPS, FWKEEP, GIVE, NOBRK, LABEL, LATE, LEAST, LEVEL, LITTLE, MID, MOVES, NEAR, OLD_FEEL, SCALE, SHORT, SMALL, SPIN, STABLE,
                     UNIT, WEIGHT, WING, Advisor, allow, apply_feel, capped, chance, drain, felt_metrics, judge, lapdiff, severity, signed, slackness, steady, sway, told, toll, verdict)
from .const import KEYS, LIMIT, NAME, PARAMS, RACE_KEYS, SESSIONS, STEP, TC, TRACKS, TYRES, car_key, car_name, fmt, is_eq
from .model import CLEAN, IDX, METRICS, NOISE, Model, delta
from .rx import valid_port
from .store import Store
from .version import CALC

# race: 레이스 주행도 추천에 쓸지. auto_*: 추천 저울을 이 PC에서 달린 사람의 주행으로 정할지(끄면 bias_* 값을 쓴다)
DEFAULTS = dict(method="split", count=2, bias_quali=0.0, bias_race=0.0, auto_quali=True, auto_race=True, udp=0, race=False)
USUAL = dict(FW=(20, 50), on=(60, 100), off=(30, 100), FS=(20, 41), RS=(10, 41), FA=(1, 12), RA=(1, 20), FRH=(18, 27), RRH=(40, 47), BB=(54, 60),
             FT=(23, 29.5), RT=(20.5, 25))
AGE = .14                                               # 닳는 타이어를 한 랩 더 탈 때마다 느려지는 시간(초). 레이스 21번(40스틴트)의 평균. 새 타이어의 첫 여섯 랩도 비슷하다
LONG = 6                                                # 이보다 많은 항목이 다르면 한꺼번에 되돌리라고 하지 않는다
TUNE = 3                                                # 추천과 상관없이 직접 바꾼 항목이 이만큼까지면 같은 셋업을 다듬은 것으로 보고 번호를 잇는다
NEW = dict(quali=2, race=3)                             # 새로 권하기 전에 이 셋업으로 달려야 하는 깨끗한 랩 수
SHOT = {9, 14}                                          # 한 랩만 달리는 원샷 퀄리: 더 달릴 수 없으므로 기다리지 않는다
LEAVE, EASE = .03, .5                                   # 카드 전체로 얻을 랩타임(초)이 이보다 작으면 셋업을 그대로 두라고 한다. 이미 권한 카드는 그 절반보다 작아질 때 거둔다(한 랩마다 권했다 거뒀다 하지 않게)
SEEN = .03                                              # 코너 하나에서 이만큼(°)은 줄어야 "이 코너만"에 적는다
PURPOSE = dict(quali="퀄리", race="레이스")


def skey(s):
    return "|".join(fmt(k, s[k]) for k in KEYS)


def tidy(s, snap=False):
    """게임에서 쓸 수 있는 값으로 맞춘다. 타이어 압력은 게임이 0.1 단위라 그대로 두고, 새로 만들 때(snap)만 0.5 단위로."""
    out = {}
    for k in KEYS:
        lo, hi = LIMIT[k]
        fine = STEP[k] == .5
        st = .1 if fine and not snap else STEP[k]
        v = min(hi, max(lo, round(round(s[k] / st) * st, 1)))
        out[k] = round(float(v), 1) if fine else int(v)
    return out


def sectors(r):
    """구간 기록 세 개(ms). 게임이 구간을 다 주지 않은 랩은 None"""
    s = (r["s1"] or 0, r["s2"] or 0, r["ms"] - (r["s1"] or 0) - (r["s2"] or 0))
    return s if min(s) > 5000 else None


def kit(g):
    """두 셋업을 견주려면 같아야 하는 것: 타이어와 트랙션 컨트롤"""
    return g["tyre"], g.get("tc", 0)


def unlike(a, b):
    """두 셋업을 견줄 수 없는 이유("타이어가", 뒤에 "달라"가 온다). 견줄 수 있으면 빈 문자열"""
    w = [n for n, x, y in zip(("타이어", "트랙션 컨트롤"), kit(a), kit(b)) if x != y]
    return "와 ".join(w) + ("가" if w == ["타이어"] else "이") if w else ""


RATED = (*effect.WHERE, "brk")      # 똑같이 달려도 게임이 신호를 얼마나 자주 보냈는지에 따라 다르게 재어지는 수치: 미끄럼과 제동 거리


def apart(s):
    """함께 견줄 수 없는 수치(RATED 가운데). s: 랩마다 적은 (갈래들, 1초에 받은 수)의 묶음(Engine.low). 모든 랩에 있는 갈래가 있으면 견줄 수 있다. 10보다 작은 갈래는 미끄럼의 것, 나머지는 제동 거리의 것"""
    both = set.intersection(*(set(f) for f, _ in s)) if s else {0, 10}
    return (() if min(both, default=10) < 10 else tuple(effect.WHERE)) + (() if max(both, default=0) >= 10 else ("brk",))


def uneven(a, b):
    """두 셋업의 랩을 모두 써서는 견주지도 배우지도 않을 수치. 함께 견줄 수 있는 랩뿐이면 없다. 랩타임과 나머지는 늘 견준다"""
    return apart(a["low"] | b["low"])


def because(odd, p, q, card=True):
    """견줄 수 없는 수치(odd)가 있으면 그 까닭과 이름을 적은 말, 없으면 빈 글. p, q: 앞뒤 랩들의 (갈래들, 1초에 받은 수). card: 추천과 기록 화면에 적을 말, 아니면 코너 비교에 적을 말.
    비슷한 빈도로 받은 랩이 있는데 한쪽만 1.5.1까지의 방법으로 쟀으면 재는 방법 때문이고, 아니면 빈도 때문이다"""
    if not odd:
        return ""
    way = "brk" not in odd and any(max(x) == max(y) and (h > 30) == (j > 30) and (min(x) < 2) != (min(y) < 2) and max(h, j) < A.LOW for x, h in p for y, j in q)
    what = "과 ".join(n for k, n in (("in_rear", "미끄러짐"), ("brk", "제동 거리" if card else "페달")) if k in odd)
    return (("1.5.1까지와 " if card else "") + "재는 방법이" if way else "게임 신호를 받은 빈도가") + f" 달라 {what}" + (("는" if "brk" in odd else "은") if card else "")


class Engine:
    def __init__(self, data_dir, res_dir):
        os.makedirs(data_dir, exist_ok=True)
        self.dir = data_dir
        self.lock = threading.RLock()
        self.store = Store(os.path.join(data_dir, "coach.db"))

        def load(n):
            """내 기록 폴더에 있으면 그것을, 없으면 프로그램에 든 것을 읽는다"""
            for d in (data_dir, res_dir):
                try:
                    with open(os.path.join(d, n), encoding="utf-8") as f:
                        return {int(k): v for k, v in json.load(f).items()}
                except OSError:
                    pass
            return {}
        self.official = load("corners.json")
        saved = self.store.prefs()
        saved.pop("sender", None)                       # 번호와 보낸 기록은 send.py가 맡는다. 화면으로 나가는 설정에 섞지 않는다
        self.prefs = {**DEFAULTS, **saved}
        for p in PURPOSE:                               # 1.1까지는 저울을 직접 정했다. 그때 옮겨 둔 값은 그대로 쓴다
            if "bias_" + p in saved and "auto_" + p not in saved:
                self.prefs["auto_" + p] = False
        self.leans = {}
        self.seen = self.prefs.pop("seen", None)        # 마지막으로 들어간 트랙(랩이 없어도 화면이 이전 트랙으로 돌아가지 않게)
        drilled = self.prefs.pop("drilled", None)       # (트랙, 차, 용도)마다 지금 연습할 코너로 보여 주는 것. 껐다 켜도 같은 코너를 이어서 연습하게 저장해 둔다
        try:
            self.drilled = {tuple(json.loads(k)): [str(x) for x in v] for k, v in (drilled or {}).items()}
        except (ValueError, TypeError, AttributeError):
            self.drilled = {}
        self.late, self.unsaved = [], False             # 저장하지 못해 들고 있는 랩(디스크가 가득 찼다), 그것을 화면에 알릴지
        self.rec = L.Recorder(self.on_lap, self.on_setup, self.on_quit)
        self.tell = None                                # 자료 보내기(send.Sender). 보내지 않으면 없다
        self.rows = [r for r in self.store.laps() if r["setup"] and all(k in r["setup"] for k in KEYS)]      # 셋업 항목이 빠진 랩은 쓰지 않는다
        self.put(self.store.rename_feels, OLD_FEEL)
        self.feels = self.store.feels()
        self.maps, self.loose = {}, {}                  # 코너 지도. loose: 저장한 지도가 없는 트랙에서, 보내기만 하는 랩에 쓰는 것
        self.lost()
        self.rekey()
        for r in self.rows:
            self.refill(r)
        self.cars = physics.load(res_dir)               # 게임에서 잰 차의 숫자가 있는 팀
        built, mine = load("roads.json"), self.store.roads()
        self.roads = {**built, **mine}                  # 노면. 센서가 있는 랩마다 고쳐 간다
        self.ground = {**{t: x.get("first", x) for t, x in mine.items()}, **built}     # 바뀌지 않는 노면: 프로그램에 든 것, 없으면 처음 잰 것
        self.phys, self.effects, self.tail = {}, {}, {}  # 랩마다 계산한 결과, 셋업마다 합친 것, 무엇으로 계산했는지
        self.todo, self.fresh, self.job = [], set(), None      # 계산할 랩, 방금 달린 랩, 지금 계산하는 랩
        self.more, self.goals = {}, {}                  # 다른 셋업으로도 다시 달리게 해 볼 랩 {랩: {이름: 셋업}}, 셋업마다 지금 권하는 셋업(파크페르메는 퀄리와 레이스 둘)
        self.wake, self.idle = threading.Event(), threading.Event()
        old = self.store.phys()
        for r in self.rows:
            v, b = old.get(r["id"], ("", None))
            if self.counts(r):
                same = v[:-1] == self.stamp(r)          # 뒤의 것: 원본을 비운 오래된 랩(store.thin)은 다시 계산할 수 없으니 그대로 쓴다
                if same and (not b or effect.kept(b)) and not (v[-1] == "n" and r["track"] in self.roads) or same and b and "to" in b and effect.sane(b) and not self.trace(r["id"]):
                    if b:                               # 다른 셋업으로 달리게 하지 못했던 것은 켤 때 한 번 더 해 본다
                        b["to"] = {k: x for k, x in b["to"].items() if x}
                    self.phys[r["id"]], self.tail[r["id"]] = b, v[-1]
                else:
                    self.todo.append(r["id"])
        self.cache, self.causes, self.shapes, self.tc0 = {}, {}, {}, 0
        self.marks, self.drills = {}, {}                # 코칭: 랩마다 5m 기록에서 뽑아 둔 것(60랩까지), (트랙, 차, 용도)마다 계산해 둔 결과
        self.model, self.sizes = Model(), {}
        self.ver = 1
        self.live_key = None
        self.live_at = self.info_at = 0.0
        self.plans, self.shelf = {}, {}                 # shelf: (트랙, 차, 용도, 셋업)에서 느낌이나 설정을 바꾸기 전에 권했는데, 바꾼 뒤로는 권할 것이 없는 것
        self.rebuild()
        self.plans = self.store.plans()
        self.trail()
        for r in (r for L_ in self.plans.values() for p in L_ for r in p.get("picks", [])):
            if not r.get("short"):                       # 1.0에서 저장한 추천에는 짧은 말이 없다
                r["short"] = "이전 값으로 되돌리기" if r.get("back") else SHORT.get(r.get("metric")) or r.get("why", "")
            elif r["short"] == "최고 속도 올리기 시험":      # 1.5.0까지의 이름. 기록 화면에는 지금 이름으로 적는다(저장한 것은 그대로 둔다)
                r["short"] = SHORT["top"]
        for k, gs in self.chains.items():
            gs = [g for g in gs if g["n"]]
            if gs and k not in self.plans:
                self.remember(k, gs[-1]["setup"], self.advice(*k, gs[-1]["setup"]))
        if self.cars:
            sys.setswitchinterval(.0005)                 # 계산하는 동안에도 게임 신호를 제때 받는다. 기본값(5ms)이면 신호가 밀려 그때 달린 랩을 잃는다
            threading.Thread(target=self.work, daemon=True).start()

    def refill(self, r):
        """예전 버전이 저장한 랩에 없는 수치를 저장해 둔 5m 기록에서 채운다. 이상한 랩 하나나 가득 찬 디스크 때문에 프로그램이 켜지지 않으면 안 된다: 켜져야 고친 버전도 받을 수 있다"""
        z, cs = r["sums"], r["corners"]
        todo = [k for k in ("brk", "st", "ends", "bk", "cut") if k not in z or k == "bk" and (z[k] or 0) < 2]
        if not todo:
            return
        try:
            tr, cm = self.store.trace(r["id"]), self.map_for(r["track"])
        except sqlite3.DatabaseError:                   # 읽지 못한 랩: 있던 수치로 쓰고, 다음에 켤 때 다시 해 본다
            return

        def ends():                                     # 첫 코너와 마지막 코너 시간
            if tr and cm:
                A.true_ends(cs, tr["t"], cm, r["ms"], tr["step"])
            return int(bool(tr and cm))

        def brakes():                                   # 코너별 브레이크 시작, 그 앞의 속도와 스로틀을 뗀 곳, 같은 자리에서 잰 탈출 속도와 풀스로틀
            self.brakes(cs, tr or {}, cm or [])
            return 2

        def slips():                                    # 앞 코너에 붙어 있는 코너의 미끄럼
            A.part_slips(cs, tr, cm, tr["step"] if tr else 5)
            return 1
        how = dict(brk=(lambda: A.braking(tr["v"], tr["br"]) if tr else None, None), st=(lambda: style.measure(tr), None), ends=(ends, 0), bk=(brakes, 2), cut=(slips, 1))      # 제동 거리와 운전 습관은 랩의 수치로 남는다
        for k in todo:
            try:
                z[k] = how[k][0]()
            except Exception:                           # 자료가 이상한 랩: 그 수치 없이 쓴다
                z[k] = how[k][1]
        self.put(self.store.set_sums, r["id"], z, cs)

    def trace(self, i):
        """저장해 둔 5m 기록. 파일의 그 자리가 상해서 읽을 수 없는 랩은 기록이 없는 것으로 본다"""
        try:
            return self.store.trace(i)
        except sqlite3.DatabaseError:
            return None

    # ---- 랩마다의 계산(뒤에서 돈다)
    def counts(self, r):
        return bool(r["clean"] and not r["hidden"] and r["team"] in self.cars)

    def stamp(self, r):
        return f"{effect.VERSION}.{self.cars[r['team']].id}."

    def fast(self, g):
        """계산에 쓰는 랩: 계산이 된 것 가운데 빠른 순서로 여섯"""
        n = len(self.map_for(g["track"]) or [])
        return [i for i in sorted(g["ids"], key=lambda i: self.by_id[i]["ms"]) if self.phys.get(i) and self.phys[i]["n"] == n][:6]

    def near(self, key):
        """이 셋업의 랩을 그대로 다시 달리게 해 볼 셋업 {이름: 셋업}: 앞뒤로 견줄 셋업과 지금 권하는 셋업. 항목별로 더한 것은 많이 바꿀수록 어긋난다"""
        out = {v["skey"]: v["setup"] for *_, a, b in self.tests for u, v in ((a, b), (b, a)) if u["key"] == key}
        out.update({skey(x): x for x in self.goals.get(key, ())})
        return out

    def queue(self, keys):
        """이 셋업들에서 아직 안 한 것을 줄 세운다"""
        parts = {}
        for *_, dy, a, b in self.tests:                 # 같은 조건의 랩끼리만 견주는 셋업은 그 랩들도. 제동 거리만 견주는 랩은 계산이 필요 없다
            for g in (a, b) if dy.keys() != {"brk"} else ():
                parts.setdefault(g["key"], []).append(g)
        for k in keys:
            to = self.near(k)
            for i in dict.fromkeys(i for g in (self.groups[k], *parts.get(k, ())) for i in self.fast(g)) if to else ():
                w = {n: s for n, s in to.items() if n not in self.phys[i]["to"]}
                if w:
                    self.more[i] = w
        if self.more:
            self.idle.clear()
            self.wake.set()

    def rekey(self):
        """예전 버전이 다르게 묶은 랩의 차와 용도를 바로잡고, 그 셋업의 느낌·추천과 빼 둔 항목도 함께 옮긴다.
        차: 시즌이 다른 이퀄 차를 하나로 묶었다. 용도: 1.5.2까지 연습은 랩마다 남은 기름으로 정해서, 한 번 나가 달린 랩이 레이스와 퀄리로 갈렸다"""
        key, moved, L_, runs, ran = lambda r: (r["track"], r["car"], r["purpose"], r["skey"]), {}, [], {}, {}
        for r in self.rows:
            k = key(r)
            if r["equal"] and r["team"] is not None:
                r["car"] = car_key(r["team"], True)
            if r["stype"] not in L.QUALI | L.RACE:
                p, f = runs.get(r["uid"]), r["sums"].get("load")
                runs[r["uid"]] = r, f if f is not None else p[1] if p and self.onward(p[0], r) else r["fuel0"]      # 같은 세션의 앞 랩과, 그때 싣고 나간 기름
                r["purpose"] = L.purpose(r, runs[r["uid"]][1])
            if key(r) != k:
                moved.setdefault(k, {})[key(r)] = 1
                L_.append(r)
            ran.setdefault(k, []).append((r["ts"], key(r)))
        if moved:
            left = {key(r) for r in self.rows}
            for t, c, p, s in self.store.feels():       # 연습만 한 셋업인데 레이스 화면에서 고른 느낌: 그 화면은 연습을 레이스로 나누어서 나온 것이다
                if p == "race" and (t, c, p, s) not in left and (t, c, p, s) not in moved and any(key(r) == (t, c, "quali", s) and r["stype"] not in L.QUALI | L.RACE for r in self.rows):
                    moved[t, c, p, s] = {(t, c, "quali", s): 1}
            put = [(self.store.move_marks, moved, left, ran)]
            for r in self.rows:                         # 다른 용도로 달린 앞 셋업(side)도 옮겨진 자리로 적는다
                x = r["sums"].get("side")
                k = x and (r["track"], r["car"], *x[:2])
                if k in moved and k not in left:
                    r["sums"]["side"] = [next(iter(moved[k]))[2], *x[1:]]
                    put.append((self.store.mark, r["id"], dict(side=r["sums"]["side"])))
            try:                                        # 랩을 맨 나중에 옮긴다: 중간에 꺼지거나 디스크가 가득 차도 다음에 켤 때 이어서 한다
                for f, *a in put + [(self.store.set_car, r["id"], r["car"], r["purpose"]) for r in L_]:
                    f(*a)
            except sqlite3.Error:
                self.store.db.rollback()                # 반만 옮긴 것을 남기지 않는다
            self.feels = self.store.feels()
            z, r = self.seen, self.rows[-1]
            if z and (z["car"], r["car"]) in {(k[1], new[1]) for k, to in moved.items() for new in to}:      # 마지막으로 달린 차가 옮겨졌으면 화면도 그 차로 둔다
                z["car"] = r["car"]
                self.put(self.store.set_pref, "seen", z)

    @staticmethod
    def onward(p, r):
        """같은 세션의 랩 r이 앞에 저장한 랩 p에서 이어 달린 것인지: 사이에 저장하지 않은 랩이 있으면 그만큼 기름이 줄어 있다. 차고에 들렀다 나왔으면 다시 채워져 있다"""
        if None in (p["fuel0"], p["fuel1"], r["fuel0"]) or r["num"] <= p["num"]:
            return False
        return abs(p["fuel1"] - (p["fuel0"] - p["fuel1"]) * (r["num"] - p["num"] - 1) - r["fuel0"]) < 1

    def work(self):
        """새 랩부터 하나씩 계산하고, 그다음에 견줄 셋업으로도 달리게 해 본다. 계산하는 동안에는 자물쇠를 놓아서 신호 수신과 화면이 멈추지 않는다."""
        t0, late = 0.0, None
        while True:
            with self.lock:
                new, to = bool(self.todo), {}
                i = self.nextlap() if new else next(reversed(self.more), None)
                if not new and i is not None:
                    to = self.more.pop(i)
                r = self.by_id.get(i)
                self.job = r if new else None
                if r:
                    cm, car, road = self.map_for(r["track"]), self.cars[r["team"]], self.roads.get(r["track"])
                    if new:
                        to = self.near((r["track"], r["car"], r["purpose"], r["skey"]))
                elif i is None:
                    self.idle.set()
            if not r:
                if i is None:
                    self.wake.wait()
                    self.wake.clear()
                continue
            body, own, now, lost = None, False, road, False
            try:
                g = self.store.trace(i)
                if g and new:
                    own = any(g.get("gv") or ())
                    now = effect.road(g, road) if own else road
                    body = effect.compute(car, g, cm, r["setup"], r["fuel0"], now, to, self.ground.get(r["track"], now))
                elif g:
                    L_ = effect.Lap(car, g, cm, r["setup"], r["fuel0"], road)
                    body = effect.rerun(L_, to) if L_.ok else None
            except sqlite3.ProgrammingError:            # 프로그램이 꺼지는 중
                return
            except sqlite3.Error:                       # 랩을 읽지 못했다. 결과를 저장하지 않고 다음에 켤 때 다시 한다
                traceback.print_exc()
                lost = True
            except Exception:                           # 이상한 랩 하나 때문에 멈추지 않는다(그 랩은 일반적인 경향으로 본다)
                traceback.print_exc()
            with self.lock:
                self.job = None
                if new:
                    self.phys[i], self.tail[i] = body, "n" if not now else "s" if own else "r"
                elif self.phys.get(i):
                    T = self.phys[i]["to"]
                    T.update(body or dict.fromkeys(to))  # 안 되는 것은 다시 하지 않는다
                    for k in list(T)[:-8]:
                        del T[k]
                try:
                    if not lost:
                        self.store.set_phys(i, self.stamp(r) + self.tail[i], self.phys[i])
                    if now is not road and body:
                        self.roads[r["track"]] = now
                        self.store.set_road(r["track"], {**now, "first": self.ground.setdefault(r["track"], now)})
                        if not road:                    # 이 트랙을 처음 쟀다: 노면 없이 계산한 랩을 다시 계산한다
                            self.todo[:0] = [x["id"] for x in self.rows if x["track"] == r["track"] and self.tail.get(x["id"]) == "n"]
                except sqlite3.ProgrammingError:
                    return
                except sqlite3.Error:                   # 저장하지 못해도 이번에 켜 둔 동안은 쓴다
                    traceback.print_exc()
                if i in self.fresh or not self.todo and (new or not self.more) or new and not self.behind(r["track"], r["car"]) or time.monotonic() - t0 > 2:
                    t0 = time.monotonic()
                    try:
                        self.rebuild()
                        if i in self.fresh:
                            late = (r["track"], r["car"], r["purpose"]), r["setup"]
                        if late and (i in self.fresh or not self.more):
                            self.remember(late[0], late[1], self.advice(*late[0], late[1]))
                            late = late if self.more or self.todo else None
                    except sqlite3.ProgrammingError:
                        return
                    except Exception:                   # 디스크가 가득 찬 때처럼 한 번 실패해도 다음 랩은 계산한다
                        traceback.print_exc()
                    self.fresh.discard(i)

    def nextlap(self):
        """다음에 계산할 랩: 지금 보고 있는 트랙과 차의 랩부터, 그 안에서는 새 랩부터"""
        z = self.seen or {}
        for j in range(len(self.todo) - 1, -1, -1):
            r = self.by_id.get(self.todo[j])
            if r and r["track"] == z.get("track") and r["car"] == z.get("car"):
                return self.todo.pop(j)
        return self.todo.pop()

    def settle(self, timeout=60):
        """남은 계산이 끝날 때까지 기다린다(시험용)"""
        return not self.cars or self.idle.wait(timeout)

    def effect(self, g):
        """이 셋업에서 항목을 바꾸면 어떻게 되는지 계산한 것. 계산할 수 없는 차나 랩이면 None"""
        if not g or not g.get("ids"):
            return None
        if g["at"] not in self.effects:
            cm, c = self.map_for(g["track"]) or [], self.spec(g["car"])
            L_ = [self.phys.get(i) for i in sorted(g["ids"], key=lambda i: self.by_id[i]["ms"])]
            L_ = [b for b in L_ if b and b["n"] == len(cm)]
            self.effects[g["at"]] = effect.Effect(L_, g["agg"], cm, self.model.car(g["car"]), c.P.get("err"), self.gain(g["car"], c),
                                                   self.sizes.get(g["car"], (1.0, effect.REL)), None if g["tc"] else c.P.get("exit")) if L_ and c else None
        return self.effects[g["at"]]

    def gain(self, car, c):
        """계산한 미끄럼이 내 랩에서 나타나는 크기. 이퀄과 논이퀄은 따로 배운다"""
        k = is_eq(car), c.id
        if k not in self.gains:
            T = {}
            for r in reversed(self.rows):
                b, L_ = self.phys.get(r["id"]), T.setdefault((r["track"], r["tyre"], self.tc(r), self.low(r)[0][0]), [])      # 타이어나 신호를 받은 빈도가 다르면 같은 트랙이어도 따로 배운다
                if b and not r["hidden"] and is_eq(r["car"]) == k[0] and self.cars[r["team"]] is c and len(L_) < 40 and b["n"] == len(r["corners"]):
                    L_.append((b, r["corners"]))
            self.gains[k] = effect.gain([L_ for L_ in T.values() if len(L_) > 1], c.P.get("seen", (1.0,) * len(effect.SLIP)))
        return self.gains[k]

    def pending(self, g):
        """이 셋업의 랩을 아직 계산하는 중인지"""
        w = set(self.todo) | {self.job["id"] if self.job else None}
        return bool(g and w & set(g.get("ids", ())))

    def behind(self, track, car):
        """이 트랙과 차의 지난 랩 가운데 아직 계산하지 못한 것의 수(업데이트한 뒤 처음 켰을 때, 트랙의 오르내림을 처음 쟀을 때).
        일부만으로 낸 추천은 계산이 끝나면 바뀌므로 그동안은 권하지 않는다"""
        L_ = [self.by_id.get(i) for i in self.todo] + [self.job]
        return sum(bool(r and r["id"] not in self.fresh and r["track"] == track and r["car"] == car) for r in L_)

    # ---- 들어오는 신호
    def feed(self, d):
        with self.lock:
            self.rec.feed(d)
            s = self.rec.s
            if s and s.info and s.info["track"] >= 0:
                self.info_at = time.time()
                if s.team is not None and s.setup:
                    self.live_at = self.info_at
                    if not self.seen or self.seen["track"] != s.info["track"]:
                        self.see(s)

    def on_setup(self, s, v):
        self.ver += 1
        if s.info and s.team is not None and self.seen and self.seen["track"] == s.info["track"]:
            self.see(s)

    def see(self, s):
        self.seen = dict(ts=time.time(), track=s.info["track"], car=car_key(s.team, s.equal), setup=tidy(s.setup), stype=s.info["stype"],
                         length=s.info["length"], uid=str(s.uid))
        self.put(self.store.set_pref, "seen", self.seen)
        self.ver += 1

    def map_for(self, track, length=None, g=None):
        if track in self.maps:
            return self.maps[track]
        r = self.store.track(track)
        if r:
            self.maps[track] = r[1]
            return r[1]
        if g is None:
            return None
        cm = A.corner_map(g, length, self.official.get(track))
        self.maps[track] = cm                           # 이 트랙의 랩을 처음 저장할 때 함께 저장한다(save)
        return cm

    @staticmethod
    def brakes(cs, tr, cm):
        """코너마다 브레이크를 밟기 시작한 곳(bk)과 그 전에 스로틀을 떼기 시작한 곳(lf), 정점에서 몇 m 앞인지. bv: 브레이크를 밟기 10m 앞의 속도. 탈출 속도와 풀스로틀은 같은 자리에서 다시 잰다"""
        if tr.get("v") and tr.get("th"):
            A.places(cs, tr, cm)
        for i, (c, m, b) in enumerate(zip(cs, cm, A.brake_points(tr["br"], cm) if tr.get("br") else [])):
            if c:
                c["bk"] = b
                if b is not None:
                    s = max(0, min(len(tr["v"]) - 1, round((m["p"] - b) / 5)))
                    k = A.let_go(tr["th"], s, max(s - 60, int(cm[i - 1]["p"] / 5) + 4 if i else 0))
                    c["bv"], c["lf"] = round(tr["v"][max(0, s - 2)]), None if k is None else round(m["p"] - k * 5)

    def on_lap(self, s, lap, ms):
        i = s.info
        if s.team is None or i.get("track", -1) < 0 or i.get("spectating"):
            return
        purpose = L.purpose(i, lap.load)
        off = purpose == "race" and not self.prefs.get("race")      # 레이스는 추천에 쓰지 않고(교통·마모·기름이 섞인다), 자료로만 보낸다
        if off and not self.tell:
            return
        n = i["length"]
        raw = lap.s
        g = A.grid(raw, n)
        if lap.pit or lap.out:
            return
        if lap.inlap:                                   # 인랩 표시여도 끝까지 제 속도로 달렸으면 쓴다
            ref = [r["ms"] for r in self.rows if r["track"] == i["track"] and r["clean"] and r["team"] == s.team]
            if not ref or ms > min(ref) * 1.02:
                return
        if self.map_for(i["track"]) is None and not (off and i["track"] in self.loose) and A.spun(g):      # 코너 지도는 처음 달린 랩으로 한 번만 만든다. 스핀한 랩으로 만들면 계속 틀리므로 다음 랩부터 받는다
            return
        if off and self.map_for(i["track"]) is None:    # 보내기만 하는 랩의 지도는 저장하지 않는다. 켜 둔 동안에는 처음 것을 계속 써서 모두 같은 구간으로 나눈다
            if i["track"] not in self.loose:
                self.loose[i["track"]] = A.corner_map(g, n, self.official.get(i["track"]))
            cm = self.loose[i["track"]]
        else:
            cm = self.map_for(i["track"], n, g)
        tc = max(lap.tc, key=lap.tc.get) if lap.tc else None
        cs, hz = A.corners(raw, cm, A.HELD if tc else A.SPIN), round(len(raw["d"]) / (ms / 1000))
        if hz < A.LOW:
            A.reslip(raw, cs, cm)
        if i.get("gearbox") == 3:                       # 자동 변속이면 기어는 운전자가 고른 것이 아니다
            for c in cs:
                c and c.pop("gear", None)
        sums = A.summarize(raw, cs, cm)
        sums["brk"], sums["bp"] = A.braking(g["v"], g["br"]), lap.setup.get("bp")
        sums["hz"], sums["game"] = hz, s.game
        sums["tc"], sums["box"] = tc, i.get("gearbox")
        sums["geo"], sums["eb"], sums["cond"] = [lap.setup.get(k) for k in ("fc", "rc", "ft", "rt")], lap.setup.get("eb"), L.cond(s, lap)      # 추천하지 않는 셋업 값(캠버, 토, 엔진 브레이크)과 랩의 조건
        why = []
        if lap.invalid:
            why.append("트랙 이탈")
        if lap.sc:
            why.append("세이프티카")
        if lap.flash:
            why.append("되감기")
        if lap.mixed:
            why.append("셋업 바뀜")
        if lap.tyre in (7, 8) or i.get("weather", 0) >= 3:
            why.append("젖은 노면")
        if lap.wing >= 5:
            why.append("앞날개 손상")
        if i["stype"] in L.RACE and lap.num == 1:
            why.append("출발 랩")
        setup = tidy(lap.setup)
        w0, w1 = lap.wear0, lap.wear1
        wear = [round(b - a, 3) for a, b in zip(w0, w1)] if w0 and w1 and all(b >= a - .01 for a, b in zip(w0, w1)) else None
        eq = s.equal
        row = dict(ts=time.time(), uid=str(s.uid), num=lap.num, track=i["track"], length=n, stype=i["stype"], purpose=purpose,
                   car=car_key(s.team, eq), team=s.team, equal=int(eq), skey=skey(setup), setup=setup, ms=ms, s1=lap.s1, s2=lap.s2,
                   clean=int(not why), why=", ".join(why), tyre=lap.tyre, age=lap.age, fuel0=lap.fuel0, fuel1=lap.fuel1,
                   wear=wear, corners=cs, sums=sums)
        trace = dict(step=5, v=[round(x) for x in g["v"]], t=[round(x) for x in g["t"]], th=[round(x, 2) for x in g["th"]],
                     br=[round(x, 2) for x in g["br"]], sr=[round(abs(x), 1) for x in g["sr"]], sf=[round(abs(x), 1) for x in g["sf"]],
                     x=[round(x, 1) for x in g["x"]], z=[round(x, 1) for x in g["z"]])
        if any(g["gv"]) and any(g["lf"]):               # 계산에 쓰는 신호. 게임이 보내지 않으면 남기지 않는다
            trace.update({k: [round(x, q) for x in g[k]] for k, q in (("y", 2), ("st", 3), ("yr", 3), ("gl", 3), ("gg", 3), ("gv", 3), ("sm", 1), ("lf", -1), ("lr", -1), ("fh", 1), ("rh", 1))})
        if any(raw["wr"]):
            trace.update(A.wheels(raw, n))
        trace["dirt"] = sorted({min(int(n // 5), round(d / 5)) for d, x in zip(raw["d"], raw["dirt"]) if x})      # 바퀴가 풀이나 자갈을 밟은 칸. 아직 쓰지 않는다
        sums["st"], sums["ends"] = style.measure(trace), 1
        A.true_ends(cs, trace["t"], cm, ms)
        self.brakes(cs, trace, cm)
        sums["bk"], sums["cut"] = 2, 2 if hz < A.LOW else 1      # cut 2: 미끄럼을 이은 신호에서 잰 랩(A.reslip)
        sums["load"] = lap.load                         # 연습의 용도를 정한 기름(rekey)
        if off:                                         # 레이스는 다섯 랩에 하나만 그래프까지 보낸다
            self.tell.lap(row, trace if lap.num % 5 == 0 else None, cm, False)
            return
        self.late = self.late[-9:] + [(row, trace, cm)]
        self.save()

    def save(self):
        """달린 랩을 차례대로 저장한다. 디스크가 가득 차서 저장하지 못한 랩은(열 랩까지) 들고 있다가 자리가 생기면 저장한다(main.py가 5초마다 다시 부른다)"""
        with self.lock:
            full = False
            while self.late and not full:
                row, trace, cm = lap = self.late.pop(0)
                try:
                    if not self.store.track(row["track"]):      # 코너 지도는 그 트랙의 랩을 처음 저장할 때
                        self.store.set_track(row["track"], row["length"], cm)
                    row["id"] = self.store.add_lap(row, trace)
                except sqlite3.DatabaseError as e:
                    if type(e) not in (sqlite3.OperationalError, sqlite3.DatabaseError):      # 디스크가 아니라 이 랩의 값이 이상하다: 다시 해 봐도 저장할 수 없고, 뒤의 랩까지 막는다
                        raise
                    self.late.insert(0, lap)
                    full = True
                else:
                    self.stored(row, trace, cm)
            if full != self.unsaved:
                self.unsaved, self.ver = full, self.ver + 1

    def stored(self, row, trace, cm):
        """저장한 랩을 화면과 계산에 넣는다"""
        row["hidden"] = 0
        self.rows.append(row)
        if self.tell:
            self.tell.lap(row, trace, cm, True)
        if row["id"] % 200 == 0:
            self.put(self.store.thin)
        self.rebuild()
        self.trail()
        if self.counts(row):                            # 추천은 계산이 끝난 뒤에(0.3초쯤)
            self.todo.append(row["id"])
            self.fresh.add(row["id"])
            self.idle.clear()
            self.wake.set()
            self.ver += 1
        else:
            k = (row["track"], row["car"], row["purpose"])
            if not self.follow(k, row["setup"]):        # 추천대로 바꾸고 나갔는데 아직 세는 랩이 없다(출발 랩, 무효 랩): 따라 하던 추천을 그대로 둔다
                self.remember(k, row["setup"], self.advice(*k, row["setup"]))

    def on_quit(self, s, lap, d):
        i, p = s.info, L.purpose(s.info, lap.load)
        if self.tell and s.team is not None and i.get("track", -1) >= 0 and not i.get("spectating") and (p == "quali" or self.prefs.get("race")):
            self.tell.event("try", track=i["track"], car=car_key(s.team, s.equal), purpose=p, skey=skey(tidy(lap.setup)), s=self.tell.session(str(s.uid)), num=lap.num, d=int(d))

    # ---- 묶음과 학습
    def group(self, key, rows, only=None):
        """같은 트랙·차·용도·셋업의 랩을 합친 결과. only: 이 조건(kit, 뒤에 갈래(low)까지 적으면 그 갈래가 있는 랩만)으로 달린 랩만"""
        rows, at = [r for r in rows if only is None or only[:2] == (r["tyre"], self.tc(r)) and (len(only) < 3 or only[2] in self.low(r)[0])], key if only is None else (key, only)
        sig = [r["id"] for r in rows]
        c = self.cache.get(at)
        if c and c["sig"] == sig:
            return c
        ok = [r for r in rows if r["clean"]]
        race = key[2] == "race"
        if ok:
            best = min(r["ms"] for r in ok)
            ref = A.median([r["ms"] for r in ok]) if race else best
            near = [r for r in ok if r["ms"] <= ref * (1.05 if race else 1.04)]
            ok = near[-15:]
        g = dict(sig=sig, key=key, at=at, kits={}, track=key[0], car=key[1], purpose=key[2], skey=key[3], setup=rows[-1]["setup"], n=len(ok), all=len(rows),
                 first=rows[0]["ts"], last=rows[-1]["ts"], uid=rows[-1]["uid"], ids=[r["id"] for r in ok], m={}, pace=None, best=None,
                 agg=None, best_id=None, spread=None, tyre=None, tc=0, low=set())
        if ok:
            cm = self.map_for(key[0]) or []
            b = min(ok, key=lambda r: r["ms"])
            ks, al = ([(r["tyre"], self.tc(r)) for r in L_] for L_ in (ok, near))
            g["kits"] = {k: min(15, al.count(k)) for k in al}      # 요즘 랩이 모두 다른 타이어여도, 전에 같은 조건으로 달린 랩은 견줄 수 있다
            g["tyre"], g["tc"] = max(ks[::-1], key=ks.count)      # 가장 많이 달린 조건(kit). 같으면 나중에 달린 쪽
            g["best"], g["best_id"], g["low"] = b["ms"] / 1000, b["id"], {self.low(r) for r in near}      # kits처럼, 요즘 열다섯 랩보다 전에 달린 것까지
            # 견줄 때는 기름(1kg에 0.03초)과 닳은 타이어의 몫을 뺀다. 퀄리의 기록(pace)은 달린 그대로
            age = lambda r: (r.get("age") or 0) if sum(r["wear"] or [0]) > .4 else 0      # 타임 트라이얼의 타이어는 닳지 않는다
            sec = lambda r: r["ms"] / 1000 - .03 * (r["fuel0"] or 0) - AGE * age(r)
            v = sorted(map(sec, ok) if race else (r["ms"] / 1000 for r in ok))
            g["pace"] = A.median(v) if race else sum(v[:2]) / len(v[:2])
            g["laps"] = [(r["ts"], sec(r), age(r)) for r in near if (r["tyre"], self.tc(r)) == kit(g)]      # 두 셋업을 견줄 때는 서로 가까이 달린 랩끼리(lapdiff)
            v = v if len({*ks}) < 2 else [sec(r) if race else r["ms"] / 1000 for r in ok if (r["tyre"], self.tc(r)) == kit(g)]      # 타이어가 다르면 그 차이는 운전의 들쭉날쭉함이 아니다
            if len(v) > 2:
                g["spread"] = A.quant(v, .75) - A.quant(v, .25)
            wr = [r["wear"] for r in ok if r["wear"] and sum(r["wear"]) > .2]
            wear = None
            if wr:
                wear = (sum((w[2] + w[3]) / 2 for w in wr) / len(wr), sum((w[0] + w[1]) / 2 for w in wr) / len(wr))
            g["wear"] = wear
            g["agg"] = A.aggregate([r["corners"] for r in ok], cm)
            g["m"] = A.metrics(g["agg"], cm, [r["sums"] for r in ok], wear)
            if sum(r["sums"].get("spin") is not None for r in ok) * 2 < len(ok):      # 거의 예전 랩(old_spins)이면 휠스핀을 잰 랩이 너무 적다
                g["m"].pop("spin", None)
        self.cache[at] = g
        return g

    def only(self, g, k):
        """셋업 g의 랩 가운데 조건(kit)이 k인 것만 모은 것. 모두 그 조건이면 g 그대로"""
        return g if set(g["kits"]) == {k} else self.group(g["key"], self.by[g["key"]], k)

    def pair(self, a, b):
        """두 셋업을 견줄 때 쓸 랩: 둘 다 달려 본 조건 가운데 랩이 가장 많은 것으로 달린 랩끼리. 함께 달려 본 조건이 없으면 그대로(unlike)"""
        both = [k for k in b["kits"] if k in a["kits"]]
        if not both:
            return a, b
        k = max(both, key=lambda k: (min(a["kits"][k], b["kits"][k]), k == kit(b)))
        return self.only(a, k), self.only(b, k)

    def even(self, a, b, stop=False):
        """미끄럼(stop: 제동 거리)을 견줄 때 쓸 랩(a, b: pair로 고른 것): 함께 견줄 수 없는 랩이 섞였으면(uneven) 둘 다 달려 본 갈래(low)의 랩끼리.
        함께 달려 본 갈래가 없으면 그대로. 여러 랩을 달린 셋업에 그런 랩이 하나뿐이어도 그대로: 한 랩은 운전 차이가 너무 크다"""
        if ("brk" if stop else "in_rear") not in uneven(a, b) or unlike(a, b):
            return a, b
        both = sorted((k for k in set.intersection(*({k for f, _ in g["low"] for k in f} for g in (a, b))) if (k >= 10) == stop), reverse=stop)
        L_ = [tuple(self.group(g["key"], self.by[g["key"]], (*kit(g), k)) for g in (a, b)) for k in both]
        L_ = [q for q in L_ if all(x["n"] >= min(2, g["n"]) for x, g in zip(q, (a, b)))]
        return max(L_, key=lambda q: (stop or all(map(self.effect, q)), min(g["n"] for g in q)), default=(a, b))      # 미끄럼은 계산할 수 있는 랩이 먼저, 그다음 랩이 많은 쪽. 같으면 자주 받은 쪽

    def looks(self, a, b):
        """이웃한 두 셋업에서 배울 것: [(앞 셋업, 지금 셋업, 이 수치만)]. 빈도가 섞였으면 모든 랩으로는 함께 견줄 수 있는 것만 배우고, 미끄럼과 제동 거리는 저마다 견줄 수 있는 랩끼리 그것만 배운다"""
        a, b = self.pair(a, b)
        return [(a, b, ())] + [(u, v, part) for part, (u, v) in ((tuple(effect.WHERE), self.even(a, b)), (("brk",), self.even(a, b, True))) if u is not a or v is not b]

    def tc(self, r):
        """이 랩의 트랙션 컨트롤. 1.2까지의 랩에는 없으므로 그 뒤 처음 달린 다섯 랩에서 가장 자주 쓴 것과 같았다고 본다"""
        x = r["sums"].get("tc")
        return self.tc0 if x is None else x

    @staticmethod
    def low(r):
        """이 랩을 함께 견줄 수 있는 갈래들과, 1초에 받은 신호의 수. 같은 갈래가 하나라도 있는 랩끼리만 견준다.
        미끄럼의 갈래가 먼저: 0: 60Hz(얼마나 자주 받았는지 적지 않던 버전의 랩도), 1: 드문 신호. 2(10Hz), 3(20, 30Hz), 4(1초에 31~39번): 드문 신호를 1.5.1까지의 방법으로 잰 랩. 미끄럼이 빈도마다 다르게 치우쳐 있다.
        1초에 40번쯤 받은 랩은 4와 거의 똑같이 잰 것이라 0과도 4와도 견준다.
        마지막은 제동 거리의 갈래: 받은 빈도(10, 20, 30, 60). 재는 방법은 그대로지만 드물게 받을수록 길게 재어지는 트랙이 있다(60Hz보다 30Hz는 0.8m, 20Hz는 1.2m, 10Hz는 1.9m쯤). 31~39번도 30Hz와 같다"""
        z = r["sums"]       # 게임에서 고르는 것은 10, 20, 30, 60Hz이고 30Hz로 받은 랩은 30을 넘지 않는다. 그보다 많으면 60Hz로 두고 신호를 잃었거나, 아주 느리게 달렸거나, 게임이 초당 60장을 그리지 못한 랩이다
        hz = z.get("hz") or 60
        k = 60 if hz >= A.LOW else 30 if hz >= 25 else 20 if hz >= 15 else 10
        if hz < A.LOW and z.get("cut") != 2:
            return (4 if hz > 30 else 3 if hz >= 15 else 2, k), hz
        return ((1, k) if hz <= 30 else (0, 4, k) if A.LOW <= hz < 1.2 * A.LOW else (0, k)), hz

    def old_spins(self):
        """1.2까지는 잘 나가고 있는 가속(슬립비 0.15~0.2)도 휠스핀으로 셌다. 그때 랩의 휠스핀은 쓰지 않는다(저장된 값은 그대로 둔다)"""
        v = [r["sums"]["tc"] for r in self.rows if not r["hidden"] and r["sums"].get("tc") is not None][:5]
        now = max(sorted(set(v)), key=v.count, default=0)
        old = [r for r in self.rows if "tc" not in r["sums"] and r["sums"].get("spin") is not None]
        for r in old:
            r["sums"], r["corners"] = dict(r["sums"], spin=None), [c and dict(c, spin=None) for c in r["corners"]]
        if old or now != self.tc0:
            self.tc0, self.cache = now, {}

    def rebuild(self):
        self.old_spins()
        by = self.by = {}
        for r in self.rows:
            if not r["hidden"]:
                by.setdefault((r["track"], r["car"], r["purpose"], r["skey"]), []).append(r)
        self.groups = {k: self.group(k, v) for k, v in by.items()}
        self.by_id, self.causes, self.effects, self.gains = {r["id"]: r for r in self.rows}, {}, {}, {}
        self.drills = {}                                # 코칭은 다시 계산한다(랩마다 뽑아 둔 self.marks는 그대로 쓴다)
        chains = {}
        for g in self.groups.values():                  # 처음 달린 순서. 시각으로 세우면 PC 시계가 뒤로 갔을 때 came과 어긋난다
            chains.setdefault(g["key"][:3], []).append(g)
        self.chains = chains
        self.sways = {k: sway([g["laps"] for g in gs if g["n"]]) for k, gs in chains.items()}      # 이 트랙·차·용도에서 내 랩이 얼마나 들쭉날쭉한지
        self.swung = {}                                 # 셋업마다, 앞 셋업과 견줄 때 쓸 것(swing)
        self.came, self.names, self.final = {}, None, {}      # 셋업마다 처음 달리기 전에 깨끗한 랩을 달린 마지막 셋업, 셋업 번호, 지금 그 셋업(모두 같은 트랙·차·용도에서)
        self.past_, self.ends = {}, {}                  # 용도와 상관없이 그렇게 본 것
        self.homes = {}
        self.routes = {}                                # 앞으로의 길(road)을 구해 둔 것. 랩이 늘거나 계산이 달라지면 버린다
        self.gap_, self.tip, self.since = {}, {}, {}    # 셋업마다 (그 앞의 무효 랩만 달린 셋업들보다 앞 랩, 처음 달린 랩)의 시각, 마지막 랩의 시각, 무효 랩만 달린 셋업들보다 앞 랩의 시각
        self.void, self.voids, good = {}, {}, set()     # 그 뒤로 달린 무효 랩마다 (셋업, 시각). 셋업마다, 지금. 앞 셋업에서 받은 추천을 따라 가는 길에 달린 것이라 앞 셋업으로 치지 않는다
        for r in self.rows:
            if not r["hidden"]:
                k = (r["track"], r["car"], r["purpose"], r["skey"])
                if k not in self.came:
                    self.came[k], self.past_[k], self.void[k] = self.final.get(k[:3]), self.ends.get(k[:2]), tuple(self.voids.get(k[:2], ()))
                    self.gap_[k] = self.since.get(k[:2], 0), r["ts"]
                self.tip[k[:2]] = r["ts"]
                if r["clean"]:                          # 퀄리에서 달렸으면 레이스 화면에도 추천이 나온다
                    good.add(k[:2] + k[3:])
                ok = lambda x: x[:2] + x[3:] in good
                for L_, q in ((self.final, k[:3]), (self.ends, k[:2])):
                    if ok(k) or q not in L_ or not ok(L_[q]):      # 깨끗한 랩이 아직 하나도 없으면 바로 앞에 달린 것
                        L_[q] = k
                self.voids[k[:2]] = [] if ok(k) else [*self.voids.get(k[:2], ()), (k, r["ts"])]
                if ok(k):
                    self.since[k[:2]] = r["ts"]
        obs, self.tests, S = [], [], {}                # tests: 무엇을 바꿨더니 어떻게 됐는지, S: 계산한 변화와 잰 변화
        for (t, car, p), gs in chains.items():
            gs = [g for g in gs if g["n"]]
            for a, b, part in (y for q in zip(gs, gs[1:]) for y in self.looks(*q)):
                x = delta(a["setup"], b["setup"])
                if unlike(a, b) or not any(x):
                    continue
                sc = min(1.8, max(.6, ((1 / a["n"] + 1 / b["n"]) / (2 / 3)) ** .5))
                if min(a["n"], b["n"]) < 2:
                    sc *= 1.6                          # 한 랩끼리의 비교는 운전 차이가 훨씬 크게 섞인다
                many = 1 + .12 * max(0, sum(1 for v in x if v) - 3)      # 한꺼번에 많이 바꾸면 무엇 때문인지 알기 어렵다
                sc *= many
                if b["first"] - a["last"] > 86400 * 2:
                    sc *= 1.4                          # 며칠 지나면 운전도 달라진다
                odd = uneven(a, b)
                dy = {k: b["m"][k] - a["m"][k] for k in METRICS if k in a["m"] and k in b["m"] and k not in odd and (k, p) != ("top", "race")}      # 레이스의 최고 속도에는 앞차의 바람과 추월 모드가 섞여 있다
                dy["lap"], e = lapdiff(a, b, self.sways[t, car, p])
                miss, pair = ({}, {}) if part == ("brk",) else self.missed(a, b, x, dy["lap"])
                pair = {} if "in_rear" in odd else pair
                dy.update(miss)
                if part:
                    dy = {k: y for k, y in dy.items() if k in part}
                    if not dy:                         # 제동 거리를 잴 수 없는 트랙처럼 배울 것이 없다
                        continue
                S.setdefault(car, []).extend((c, y, CLEAN[q] * sc) for q, (c, y) in pair.items())
                obs.append((car, x, dy, sc, many * e / NOISE["lap"]))
                self.tests.append((t, car, p, x, dy, a, b))
                if "in_rear" in pair:
                    dy["inr"] = pair["in_rear"]
        self.sizes = {car: effect.size(L_) for car, L_ in S.items()}
        for car, _, dy, *_ in obs:
            if "inr" in dy:                            # 진입 때 뒤: 배율로도 설명되지 않은 몫만 따로 배운다
                c, y = dy["inr"]
                dy["inr"] = y - self.sizes[car][0] * c
        self.model.reset(obs)
        self.effects = {}
        self.advs, self.leans = {}, {}
        self.more = {}
        self.queue(sorted(self.groups, key=lambda k: self.groups[k]["last"]))
        self.ver += 1

    def spec(self, car):
        """이 차의 잰 숫자(physics.Car). 없으면 None. 이퀄은 모든 팀이 같은 차라서 마지막에 탄 팀으로 찾는다"""
        if not is_eq(car):
            return self.cars.get(int(car))
        t = next((r["team"] for r in reversed(self.rows) if r["car"] == car), self.rec.s.team if self.rec.s else None)
        return self.cars.get(t)

    def worn(self, g):
        """이 셋업의 랩 가운데 그립을 계산한 것들이 달린 타이어의 평균 나이(랩)"""
        v = [(r.get("age") or 0) if sum(r["wear"] or [0]) > .4 else 0 for r in (self.by_id[i] for i in g["ids"] if self.phys.get(i))]
        return sum(v) / len(v) if v else 0.0

    def missed(self, a, b, x, dlap):
        """셋업 a → b(x칸)에서 (계산이 놓친 앞뒤 그립(로그)과 랩타임, {미끄럼 수치: (계산한 변화, 운전 차이를 뺀 잰 변화)}).

        그립과 미끄럼은 실제로 달린 속도로 계산하므로 운전 차이가 거의 빠진다"""
        u, v = self.effect(a), self.effect(b)
        if not u or not v:
            return {}, {}
        d = u.both(v, x)
        out, pair = dict(lapr=dlap - d["lap"]), {k: (d[k], y) for k, y in u.compare(v, x).items()}
        p, q = u.alike(v)
        if p and q and not (a["purpose"] == "race" and abs(self.worn(a) - self.worn(b)) > 1):      # 레이스: 타이어는 한 랩 달릴 때마다 그립을 0.5~1% 잃는다. 타이어 나이가 다르면 그립의 차이는 셋업의 것이 아니다
            out.update(gF=q[0][0] - p[0][0], gR=q[0][1] - p[0][1])
        return out, pair

    def check(self, car):
        """계산이 실제와 맞았는지. 셋업을 바꿔서 잡음보다 크게 변한 미끄럼 수치(운전 차이를 뺀 것)의 (개수, 계산한 방향이 맞은 개수). 배운 보정은 빼고 본다"""
        n = hit = 0
        for _, c, _, x, dy, a, b in self.tests:
            E, F = (self.effect(a), self.effect(b)) if c == car and "in_rear" not in uneven(a, b) and dy.keys() != {"brk"} else (None, None)
            if E and F:
                d, y, sc = E.both(F, x), E.compare(F, x), ((1 / a["n"] + 1 / b["n"]) / (2 / 3)) ** .5
                v = [d[q] * y[q] for q in y if abs(y[q]) > CLEAN[q] * sc]
                n, hit = n + len(v), hit + sum(y > 0 for y in v)
        return n, hit

    def adv(self, car):
        """추천기. 기준은 차의 종류마다 다르고, 내 주행의 평소 수준에 맞춰 조금씩 옮긴다(이퀄과 논이퀄은 따로)"""
        eq, c = is_eq(car), self.spec(car)
        key = eq, c and c.id
        if key not in self.advs:
            lev = {}
            for k, (ok, bad) in self.level(c).items():
                v = [] if k in CHOSEN else [g["m"][k] for g in self.groups.values() if is_eq(g["car"]) == eq and k in g["m"] and g["n"] >= 2 and self.spec(g["car"]) is c]
                if len(v) >= 8:
                    q = min(ok * 1.35, max(ok * .7, .5 * ok + .5 * A.quant(v, .45)))
                    lev[k] = (round(q, 2), round(q + bad - ok, 2))
                else:
                    lev[k] = (ok, bad)
            self.advs[key] = Advisor(self.model, lev)
        return self.advs[key]

    @staticmethod
    def level(c):
        """처음 기준: 차의 숫자 파일에 있으면 그것"""
        return {**LEVEL, **{k: tuple(v) for k, v in (c.P.get("level") or {}).items()}} if c else LEVEL

    def base(self, car):
        """이 차의 처음 기준(내 주행에 맞춰 옮기기 전)"""
        return self.level(self.spec(car))

    # ---- 운전 문제인지 셋업 문제인지
    def same(self, g):
        """이 셋업의 랩 가운데 서로 견줄 수 있는 것(같은 타이어, 같은 트랙션 컨트롤)"""
        return [r for r in (self.by_id[i] for i in g.get("ids", ())) if (r["tyre"], self.tc(r)) == kit(g)]

    @staticmethod
    def timer(purpose, rows=()):
        """코너 시간(초). 레이스는 랩마다 다른 기름 무게만큼, 오래 탄 타이어는 닳아서 느려진 만큼 뺀다. rows: 견줄 랩들"""
        kg = 30 if purpose == "race" else 0
        lose = lambda r: kg * (r["fuel0"] or 0) / 1000
        f = cause.fade(rows, lambda r: r["ms"] / 1000 - lose(r))
        return lambda r, i: r["corners"][i]["tt"] / 1000 * (1 - (lose(r) + f * (r.get("age") or 0)) * 1000 / r["ms"])

    def cause(self, g):
        c = self.causes.get(g["key"])
        if not c:
            rest = [r for x in self.chains.get(g["key"][:3], []) if x is not g and g["kits"] and kit(g) in x["kits"] for r in self.same(self.only(x, kit(g)))]
            ks, os_ = ([k for r in L for k in self.low(r)[0] if k < 10] for L in (self.same(g), rest))
            k = max(sorted(set(ks)), key=lambda k: (ks.count(k), os_.count(k)), default=0)      # 이 셋업의 랩 대부분이 미끄럼을 잰 갈래(같으면 견줄 랩이 많은 쪽). 다른 갈래로 잰 랩과 견주면 똑같이 달려도 "이 셋업에서만"이 된다
            as_ = lambda L: [r for r in L if k in self.low(r)[0]]
            c = cause.split(self.same(g), rest, self.map_for(g["track"]) or [], self.adv(g["car"]).lev, WEIGHT[g["purpose"]],
                            self.timer(g["purpose"], self.same(g)), self.timer(g["purpose"]), (as_(self.same(g)), as_(rest)))
            if g["purpose"] == "race":                  # 기름을 뺀 시간이라 랩타임으로 보여 줄 수 없다
                c["ideal"] = c["gain"] = None
            self.causes[g["key"]] = c
        return c

    def gears(self, g):
        """휠스핀이 두 랩에 한 번 넘게 나는 코너와 거기서 가속을 시작한 기어. 한 단 높이면 덜 헛돈다(measure/README.md).
        마지막 랩을 트랙션 컨트롤을 다 켜거나 자동 변속으로 달렸으면 해 볼 수 없으므로 비우고, 이미 더 높은 기어로도 나가 본 코너는 뺀다(어느 쪽이 빨랐는지는 운전에 나온다)"""
        if not g.get("ids") or not self.by_hand(self.by_id[g["ids"][-1]]):
            return {}
        L_, out = [r["corners"] for r in self.same(g) if self.by_hand(r)], {}
        for i, c in enumerate(self.map_for(g["track"]) or []):
            v = [x[i] for x in L_ if i < len(x) and x[i] and x[i].get("gear")]
            hit = [x["gear"] for x in v if (x.get("spin") or 0) >= .1]
            now = max(sorted(set(hit)), key=hit.count, default=8)
            if len(hit) * 2 > len(v) and max(x["gear"] for x in v) <= now < 8:
                out[c["n"]] = now
        return out

    @staticmethod
    def by_hand(r):
        """트랙션 컨트롤을 다 켜지 않고 기어를 직접 바꾸며 달린 랩인지"""
        return r["sums"].get("tc") in (0, 1) and r["sums"].get("box") in (1, 2)

    def fair(self, g):
        """추천에 쓸 수치. 휠스핀과 바퀴 잠김은 랩 평균이라 한 랩의 실수가 셋업 문제로 보인다. 3랩부터는 보통 랩의 값을 쓴다."""
        L_, m = [self.by_id[i]["sums"] for i in g.get("ids", ())], dict(g["m"])
        if len(L_) >= cause.MIN:
            for k in ("spin", "lockF", "lockR"):
                v = [x[k] for x in L_ if x.get(k) is not None]
                if v and k in m:
                    m[k] = round(A.median(v), 3)
        return m

    def swing(self, b):
        """셋업 b를 앞 셋업과 견줄 때 쓸 들쭉날쭉함(sway): b를 마지막으로 달린 때까지의 랩으로만 본다.
        나중에 다른 셋업에서 한 실수 때문에 이미 끝난 비교의 결과가 바뀌면, 더 나빠서 되돌린 것을 또 권하게 된다. 그 뒤 앞 셋업을 다시 달려도 이 값은 그대로다.
        b를 다시 달리면 새 비교이므로 그때까지의 랩으로 다시 잰다. 처음 달린 동안의 랩만 보면 들쭉날쭉한 사람에게 틀린 '나빠짐'이 두 배로 나온다"""
        k = b["key"]
        if k not in self.swung:
            self.swung[k] = sway([[r for r in g["laps"] if r[0] <= b["last"]] for g in self.chains.get(k[:3], ()) if g["n"]])
        return self.swung[k]

    def ragged(self, a, b, k):
        """랩마다 재는 수치 k(휠스핀, 잠김, 제동 거리, 타이어 온도)를 견줄 때의 오차: 두 셋업 안에서 랩마다 달라진 만큼. 모르면 0"""
        L = [[v for v in (self.by_id[i]["sums"].get(k) for i in g["ids"]) if v is not None] for g in (a, b)]
        n = sum(map(len, L)) - 2
        return (sum((v - sum(q) / len(q)) ** 2 for q in L for v in q) / n * sum(1 / len(q) for q in L)) ** .5 if n > 0 and all(L) else 0.0

    def result(self, a, b, adv, purpose, bias=0.0):
        """앞 셋업(a) → 지금 셋업(b)의 결과. 계산이 있는 차는 잰 차이에서 운전 차이를 빼고, 계산한 변화도 함께 본다"""
        on = [sorted({k[i] or 0 for g in (a, b) for k in g["kits"]}) for i in (0, 1)]
        sd, (a, b) = self.swing(b), self.pair(a, b)
        if unlike(a, b):                                # 타이어나 트랙션 컨트롤이 다르면 달라진 것이 셋업 때문인지 알 수 없다. 좋아졌다고도 나빠졌다고도 하지 않는다
            return dict(verdict(a, b, adv, purpose, bias, None, sd), clean=False, state="same", rows=[], j=0.0, car=0.0, n=(a["n"], b["n"]), apart=unlike(a, b))
        on = ", ".join(([TYRES.get(a["tyre"], "")] if len(on[0]) > 1 else []) + ([TC[a["tc"]]] if len(on[1]) > 1 else []))      # 여러 조건으로 달린 셋업이면 어느 랩끼리 견줬는지
        rate, two, brk = uneven(a, b), self.even(a, b), self.even(a, b, True)      # 빈도가 섞였으면 미끄럼과 제동 거리(rate)만 저마다 견줄 수 있는 랩끼리(two, brk) 잰 값으로 바꾼다. few, stop: 그 랩 수
        odd = tuple(k for g, ks in ((two, effect.WHERE), (brk, ("brk",))) for k in uneven(*g) if k in ks)      # 그런 랩이 없어서 견주지 않을 것
        why = because(odd, a["low"], b["low"])
        a, b = ({**g, "few": h["n"], "stop": s["n"], "m": {k: q["m"][k] for k in g["m"] for q in (g if k not in rate else s if k == "brk" else h,) if k in q["m"]}} for g, h, s in zip((a, b), two, brk))
        E, F, x = *map(self.effect, two), delta(a["setup"], b["setup"])
        c = E.compare(F, x) if E and F else None
        wide = {**(E.doubt(F, x) if c else {}), "brk": self.ragged(*brk, "brk"), **{k: self.ragged(a, b, k) for k in ("spin", "lockF", "lockR", "tf", "tr")}}
        if E and F:                                     # 두 셋업에서 함께 잰 코너가 없는 수치는 견주지 않는다
            both = E.common(F)
            a, b = ({**g, "m": {k: y for k, y in g["m"].items() if k in both or k not in effect.WHERE}} for g in (a, b))
        if odd:                                         # 잰 값끼리는 견주지 않는다. 계산한 변화(judge)는 앞 셋업에서 잰 수준에서 그대로 본다
            c, b = None if "in_rear" in odd else c, {**b, "m": {k: y for k, y in b["m"].items() if k not in odd}}
        v = dict(verdict(a, b, adv, purpose, bias, c, sd, wide), clean=bool(c), n=(a["n"], b["n"]), on=on, brk=bool(a["m"].get("brk") and b["m"].get("brk")), **(dict(odd=why) if odd else {}))
        return judge(v, a, b, adv, purpose, bias, E, x, F, c, wide) if E else v

    def early(self, g):
        """같은 트랙·차·용도에서 셋업 g보다 먼저 처음 달린, 깨끗한 랩이 있는 셋업들. 시각이 아니라 달린 순서로 본다: PC 시계가 뒤로 갔을 수 있다"""
        gs = self.chains.get(g["key"][:3], [])
        return [x for x in gs[:next((i for i, y in enumerate(gs) if y["key"] == g["key"]), len(gs))] if x["n"]]

    def worse(self, chain, adv, purpose, bias=0.0, now=None):
        """바꿨더니 더 나빴던 것. 셋업마다 prior가 고른 앞 셋업과 견준다. 운전 때문에 느렸던 것은 세지 않는다.
        한 랩만 달린 것은 지금 보고 있는 셋업(now)일 때만 센다: 방금 느렸던 쪽으로 더 가라고는 하지 않지만, 그 한 랩으로 앞 셋업의 추천을 지우지도 않는다.

        {(항목, 올렸는지): [(나았던 값, 그 셋업, 나빴던 값)]}, {나빴던 셋업: 그 전의 셋업}. 나중에 그 사이가 더 나았으면 나았던 값을 거기로 옮기고, 나빴던 값 너머까지 나았으면 뺀다"""
        out, back = {}, {}
        for j in range(1, len(chain)):
            b = chain[j]
            a, v = self.prior(chain[:j], b, adv, purpose, bias)
            bad = v["state"] == "bad"
            if v["state"] == "same" or bad and (v["n"][1] < 2 and b["key"] != now or "good" in self.feel_of(b["key"]) or self.driver(a, b, v)):
                continue
            if bad:
                back[b["key"]] = a
            for k in (c["k"] for c in v["changes"] if len(v["changes"]) <= 4):      # 추천 셋과 내가 바꾼 것 하나까지
                x, y = a["setup"][k], b["setup"][k]
                up = y > x
                lo, hi, to = (y, x, not up) if bad else (x, y, up)      # 둘 가운데 나빴던 값, 나았던 값, 나은 쪽이 더 높은지
                q, keep = 1 if to else -1, []
                for r in out.get((k, to), []):
                    if (r[0] - lo) * q < 0 or (hi - r[0]) * q <= 0:     # 이 결과와 상관없는 규칙
                        keep.append(r)
                    elif (r[2] - hi) * q > 0:                           # 더 가도 나았지만 나빴던 값까지는 아니다
                        keep.append((hi, (a if bad else b)["setup"], r[2]))
                out[k, to] = keep
                if bad:
                    out.setdefault((k, up), []).append((x, a["setup"], y))
        return out, back

    def prior(self, chain, g, adv, purpose, bias=0.0):
        """이 셋업(g)의 결과를 앞서 달린 것(chain) 가운데 무엇과 견줄지: (그 셋업, 결과). 없으면 (None, None)

        항목이 가장 비슷한 셋업, 같으면 더 빨랐던 것. 한 랩만 달렸거나 타이어가 다르거나 사흘 넘게 지난 것은 세 항목 더 다른 것으로 친다.
        조금씩 느려져서, 그동안 가장 빨랐던 비슷한 셋업보다 뚜렷이 느리면 그 셋업과 견준다."""
        if not chain:
            return None, None
        far = lambda x: sum(x["setup"][k] != g["setup"][k] for k in KEYS)
        P = {x["key"]: self.pair(x, g) for x in chain}
        top = max((y["n"] for x, y in P.values() if not unlike(x, y)), default=0)      # 이 셋업의 랩이 둘 넘게 쓰이는 비교가 있으면 한 랩으로 견주지 않는다
        fit = lambda x: P[x["key"]][0]["n"] > 1 and P[x["key"]][1]["n"] >= min(2, top) and not unlike(*P[x["key"]]) and g["first"] - x["last"] <= LATE
        lead = lambda x: P[x["key"]][0]["pace"] - P[x["key"]][1]["pace"]      # 같은 조건에서 g보다 얼마나 느린지
        a = min(chain, key=lambda x: (far(x) + 3 * (not fit(x)), lead(x)))
        t = min((x for x in chain if fit(x) and far(x) <= LONG), key=lead, default=None) if g["n"] > 1 else None
        if t and t is not a:
            v = self.result(t, g, adv, purpose, bias)
            p, d = v.get("p"), v["dlap"]      # 가장 빨랐던 셋업은 운이 좋아서 빨랐을 수도 있다. 그래서 바로 앞 셋업과 견줄 때(LOST)보다 더 뚜렷해야 한다: 똑같이 빠른 셋업을 이어 달려도 LOST면 백에 셋쯤, 이만큼이면 하나쯤 나빠졌다고 나온다
            if v["state"] == "bad" and (p is not None and p <= .1 or (p is None if d is None else d > (1.6 if p is None else 3) * v["err"])) and not self.driver(t, g, v):
                return t, v
        return a, self.result(a, g, adv, purpose, bias)

    @staticmethod
    def limits(rules, setup):
        """worse의 결과 → pick에 넘길 값. 그때와 다른 항목이 여섯 이상 다르면 막지 않고 점수만 낮춘다"""
        out = {}
        for (k, up), L_ in rules.items():
            if L_:
                far, near = min if up else max, [r[0] for r in L_ if sum(r[1][q] != setup[q] for q in KEYS if q != k) <= 5]
                out[k, up] = far(near) if near else None, far(r[0] for r in L_)
        return out

    def driver(self, a, b, v):
        """셋업 b가 a보다 느렸던 것(결과 v)이 운전 때문인가: 가장 빨랐던 코너 통과끼리는 그대로이고, 차의 움직임도 뚜렷이 나빠지지 않았다"""
        x = self.pure(a, b)
        return x is not None and x <= .03 and v["car"] > -.25

    def pure(self, a, b):
        """셋업 b가 a보다 느린 정도에서 운전 차이를 뺀 것(초): 코너마다 가장 빨랐던 통과끼리 견준다. 랩이 모자라면 None"""
        a, b = self.pair(a, b)
        x, y, cm = self.same(a), self.same(b), self.map_for(b["track"]) or []
        t = self.timer(b["purpose"], x + y)
        m = min(len(x), len(y))
        if m < cause.MIN or unlike(a, b):
            return None
        p, q = cause.ideal(x, cm, t, m), cause.ideal(y, cm, t, m)
        return None if p is None or q is None else q - p

    # ---- 지금 보고 있는 것
    def current(self):
        """(트랙, 차, 용도, 셋업, 실시간 여부, 세션 종류)"""
        s = self.rec.s
        if s and s.info and s.team is not None and s.setup and time.time() - self.live_at < 900 and s.info["track"] >= 0:
            su = tidy(s.setup)
            if self.off(s):                             # 레이스 중에는 마지막 퀄리 셋업과 그 추천을 그대로 둔다
                t, c = s.info["track"], car_key(s.team, s.equal)
                r = next((r for r in reversed(self.rows) if not r["hidden"] and (r["track"], r["car"], r["purpose"]) == (t, c, "quali")), None)
                return dict(track=t, car=c, purpose="quali", setup=r["setup"] if r else su, live=time.time() - self.live_at < 4, off=True,
                            stype=s.info["stype"], length=s.info["length"], uid=str(s.uid))
            return dict(track=s.info["track"], car=car_key(s.team, s.equal), purpose=s.purpose, setup=su,
                        live=time.time() - self.live_at < 4, stype=s.info["stype"], length=s.info["length"], uid=str(s.uid))
        now = time.time()
        r, z = self.rows[-1] if self.rows else None, self.seen
        if s and s.info and s.info["track"] >= 0 and now - self.info_at < 900:
            # 새 트랙에 막 들어왔거나 관전 중이라 차·셋업 신호가 아직 없다. 이전 트랙의 추천을 보여 주지 않는다
            t = s.info["track"]
            car = car_key(s.team, s.equal) if s.team is not None or s.equal else r["car"] if r else "EQ"
            x = self.last_on(t, car)
            return dict(track=t, car=car, purpose="quali" if self.off(s) else s.purpose, setup=x["setup"] if x else None,
                        live=now - self.info_at < 4, off=self.off(s), stype=s.info["stype"], length=s.info["length"], uid=str(s.uid))
        if z and (not r or z["track"] != r["track"] and z["ts"] > r["ts"]):
            x = self.last_on(z["track"], z["car"])
            return dict(x and {k: x[k] for k in ("track", "car", "purpose", "setup", "stype", "length", "uid")} or
                        dict({k: z[k] for k in ("track", "car", "setup", "stype", "length", "uid")}, purpose="quali"), live=False)
        if r:
            return dict(track=r["track"], car=r["car"], purpose=r["purpose"], setup=r["setup"], live=False, stype=r["stype"], length=r["length"],
                        uid=r["uid"])
        return None

    def last_on(self, track, car):
        return next((r for r in reversed(self.rows) if not r["hidden"] and r["track"] == track and r["car"] == car), None)

    def off(self, s):
        """지금 세션을 추천에 쓰지 않는가: 레이스이고, '추천에 쓸 주행'이 '퀄리만'일 때"""
        return not self.prefs.get("race") and s.purpose == "race"

    def lean(self, eq):
        """이 PC에서 달린 사람의 주행으로 정한 저울 자리와 그 까닭. 이퀄과 논이퀄은 따로 본다"""
        if eq not in self.leans:
            k = "lean_eq" if eq else "lean_ne"
            ln = self.leans[eq] = style.lean(self.kind(eq)[0], self.prefs.get(k), self.base)
            if ln["v"] != self.prefs.get(k):            # 쓰던 자리를 기억해 두고, 계산한 값이 뚜렷이 달라질 때만 옮긴다
                self.prefs[k] = ln["v"]
                self.put(self.store.set_pref, k, ln["v"])
        return self.leans[eq]

    def bias(self, p, car=None):
        """추천 저울(-1 안정 ~ +1 속도). 자동이면 내 주행으로 정한 자리, 직접 정했으면 그 값"""
        if self.prefs.get("auto_" + p, True):
            return self.lean(is_eq(car))["v"] if car is not None else 0.0
        return float(self.prefs.get("bias_" + p, 0))

    def past(self, p):
        """지난 변경이 나았는지 따질 때 쓰는 저울 자리. 자동이면 가운데로 본다: 새로 달린 랩 때문에 자동 자리가 움직여도 지난 결과의 좋고 나쁨은 그대로이게"""
        return 0.0 if self.prefs.get("auto_" + p, True) else float(self.prefs.get("bias_" + p, 0))

    def room(self, p, bias, usual=True):
        """이 저울 자리에서 뒤의 안정을 위해 내줘도 되는 랩타임(초). 자동으로 정한 자리는 가운데의 양을 넘지 않는다(더 내주려면 설정에서 직접 옮긴다)"""
        return min(allow(bias), MID) if usual and self.prefs.get("auto_" + p, True) else allow(bias)

    def scale(self, eq):
        """화면용: 퀄리와 레이스의 저울 자리. mine: 내 주행으로 정한 자리, give: 이 자리에서 안정을 위해 내주는 랩타임(초)"""
        ln, out = self.lean(eq), {}
        for p in PURPOSE:
            auto = bool(self.prefs.get("auto_" + p, True))
            v = ln["v"] if auto else float(self.prefs.get("bias_" + p, 0))
            out[p] = dict(auto=auto, v=round(v, 2), give=round(self.room(p, v), 2), mine=ln["v"], why=ln["why"], laps=ln["laps"])
        return out

    def base_match(self, a, b):
        return all(a[k] == b[k] for k in KEYS if k not in RACE_KEYS)

    def feel_of(self, key):
        return self.feels.get(tuple(key), set())

    def lit(self, key, g, est):
        """key의 화면에 켜져 있는 느낌. 다른 용도의 주행 g로 계산하는 화면(est)에는 거기서 고른 것도 켜져 있다. '좋음'과 문제가 엇갈리면 이 화면에서 고른 것을 따른다"""
        own, lent = self.feel_of(key), self.feel_of(g["key"]) if est and g else set()
        return own if "good" in own else (own | lent) - ({"good"} if own else set())

    def offered(self, key):
        """셋업 key에서 '다른 방향'으로 보여 준 변경 {이름: {항목: 값}}"""
        return next((r["sums"]["alts"] for r in self.by.get(tuple(key), ()) if r["sums"].get("alts")), {})

    def offer(self, key, alts):
        """'다른 방향'도 추천이다. 그것을 따라 바꾼 것을 알아보게 그 셋업의 랩에 적어 둔다"""
        new, L_ = {x["name"]: {r["k"]: r["to"] for r in x["picks"]} for x in alts}, self.by.get(tuple(key))
        if L_ and new != self.offered(key):
            for r in L_:
                if r is L_[0] or "alts" in r["sums"]:
                    r["sums"]["alts"] = new if r is L_[0] else {}
                    try:
                        self.store.mark(r["id"], dict(alts=r["sums"]["alts"]))
                    except sqlite3.Error:
                        pass

    @staticmethod
    def was(p, picks):
        """같은 셋업에서 먼저 권했다가(p) 이번에는(picks) 빠진 것: [(항목, 값, 되돌리기였는지)]"""
        now, L_ = {(r["k"], r["to"]) for r in picks}, [*map(tuple, p.get("was", ())), *((r["k"], r["to"], bool(r.get("back"))) for r in p["picks"])]
        return [list(x) for x in dict.fromkeys(L_) if x[:2] not in now]

    def asks(self, k):
        """셋업 k에서 권한 것(퀄리 화면이든 레이스 화면이든): [(항목, 여기서부터, 여기까지)]. 추천한 값까지 가는 길에 있으면 추천을 따른 것이고, 먼저 권했다가 빠진 것과 '다른 방향'은 그 값 그대로일 때만 그렇다.
        '다른 방향'이라도 뒤 윙을 낮춘 것은 직접 고른 것으로 본다: 직선을 위해 낮춘 윙을 다시 올리라고 하지 않는다"""
        out, a = [], self.groups[k]["setup"] if k in self.groups else {}
        for p in (p for q in PURPOSE for p in self.plans.get((*k[:2], q), []) if p["skey"] == k[3]):
            a = a or p["setup"]                         # 한 번도 안 달린 셋업
            out += [(i, *sorted((a[i], v))) for i, v in [(r["k"], float(r["to"])) for r in p["picks"]] + [(i, v[1]) for i, v in (p.get("racev") or {}).items()]]
            out += [(i, float(v), float(v)) for i, v, _ in p.get("was", ())]
        return out + [(i, float(v), float(v)) for q in PURPOSE for x in self.offered((*k[:2], q, k[3])).values() for i, v in x.items() if i != "RW" or float(v) > a[i]]

    def own(self, a, setup, key=None, way=False):
        """셋업 a에서 지금 값(setup)으로 올 때 추천과 상관없이 직접 바꾼 항목. key: 지금 셋업. 그 앞에 무효 랩만 달렸거나 아예 안 달린 셋업에서도 느낌을 골랐으면 추천이 나왔을 수 있다.
        그런 셋업을 차례로 따라가며, 그때까지 본 추천을 따른 것인지 본다. way: 그 대신, 그사이에 차에 올린 셋업들 [(때, 셋업, 값)]과 a를 마지막으로 달린 때"""
        s, via, at = self.groups[a]["setup"], [], 0
        to = [(*z, s[z[0]], True) for z in self.asks(a)]      # (항목, 여기서부터, 여기까지, 추천을 받은 셋업의 값, 그때 직접 바꾼 항목이 아니었는지). 나중에 본 추천이 먼저다

        def hand(x):
            led = lambda k: next((ok for q, lo, hi, v, ok in reversed(to) if q == k and lo <= x[k] <= hi and x[k] != v), False)
            return [k for k in KEYS if x[k] != s[k] and not led(k)]      # 직접 바꾼 항목은 추천이 이어서 더 옮겼어도 직접 고른 것이다
        if key is not None:
            t, new = key[:2], key not in self.came
            lo_, hi_, L_ = (self.since.get(t, 0), float("inf"), self.voids.get(t, ())) if new else (*self.gap_[key], self.void[key])
            via, out = [(ts, k, self.groups[k]["setup"]) for k, ts in L_], {a[3], *(k[3] for k, _ in L_)}
            at = max((ts for ts, k, _ in via if k == a), default=lo_)      # a도 무효 랩만 달렸으면 그것을 마지막으로 달린 때
            for q in PURPOSE:                           # 차고에서 추천을 본 셋업: 달린 적이 없는 것, 무효 랩만 달린 것, 다시 불러온 a. 달린 셋업인데 at이 없으면 화면을 켜지 않고 달리기만 한 것이다
                via += [(ts, (*t, q, x["skey"]), x["setup"]) for x in self.plans.get((*t, q), []) for ts in [x.get("at", 0 if x["skey"] in out else x["ts"])]
                        if lo_ < ts <= hi_ and (x["skey"] in out or not any((*t, z, x["skey"]) in self.by for z in PURPOSE))]
        if way:
            return via, at
        for ts, k, x in sorted(via, key=lambda v: v[:2]):
            had = hand(x)
            to += [(q, lo, hi, x[q], q not in had if ts > at else min(lo, x[q]) <= s[q] <= max(hi, x[q])) for q, lo, hi in self.asks(k)]      # a보다 먼저 받은 추천은, a가 그것을 따라 가는 길에 있었을 때만 이어서 따른 것이다
        return hand(setup)

    def undone(self, key, a, sa, sb):
        """앞 셋업 a(값 sa)에서 이 셋업(값 sb)으로 올 때, "이전 값으로 되돌리기"를 따라 되돌린 항목. 달린 셋업은 처음 달린 때에 정해 적어 둔 것(trail)을 쓴다"""
        x = self.side(key, sb)
        if x and x[0] == a:
            return x[2]
        if self.came.get(tuple(key)) == a and any("own" in r["sums"] for r in self.by[tuple(key)]):
            return next((r["sums"]["back"] for r in self.by[tuple(key)] if "back" in r["sums"]), ())
        return self.took(a, sa, sb)

    def thru(self, key, a, sa, sb):
        """앞 셋업 a(값 sa)에서 되돌리라고 한 값으로 차고에서 되돌려 놓고, 달리기 전에 그 셋업에서 받은 추천을 따라 더 옮긴 항목 {항목: 되돌렸던 값}. 달린 셋업은 처음 달린 때에 적어 둔 것을 쓴다"""
        key = tuple(key)
        if any("own" in r["sums"] for r in self.by.get(key, ())):
            return next((r["sums"]["thru"] for r in self.by[key] if "thru" in r["sums"]), {}) if self.came.get(key) == a else {}
        P = [p for q in PURPOSE for p in self.plans.get((*a[:2], q), []) if p["skey"] == a[3]]
        reach = {}                                      # 항목마다 [(여기서부터, 여기까지, 되돌렸던 값)]: 되돌린 값에서 추천을 따라 갈 수 있는 값
        for k, v in [(r["k"], float(r["to"])) for p in P if p["state"] == "revert" for r in p["picks"] if r.get("back")] + [(k, float(v)) for p in P for k, v, back in p.get("was", ()) if back]:
            reach.setdefault(k, []).append((v, v, v))
        via, at = self.own(a, sb, key, way=True) if reach else ((), 0)
        for ts, q, x in sorted(via, key=lambda v: v[:2]):
            for k, lo, hi in self.asks(q) if ts > at else ():
                reach[k] = reach.get(k, []) + [(lo, hi, o) for l, h, o in reach.get(k, ()) if l <= x[k] <= h]
        return {k: o for k, L_ in reach.items() if sa[k] != sb[k] for o in [next((o for l, h, o in L_ if l <= sb[k] <= h and o != sb[k]), None)] if o is not None}

    def took(self, a, sa, sb):
        """셋업 a(값 sa)에서 되돌리라고 한 값 그대로인 항목"""
        P = [p for q in PURPOSE for p in self.plans.get((*a[:2], q), []) if p["skey"] == a[3]]
        L_ = [(r["k"], r["to"]) for p in P if p["state"] == "revert" for r in p["picks"] if r.get("back")] + [(k, v) for p in P for k, v, back in p.get("was", ()) if back]
        return [k for k in KEYS if sa[k] != sb[k] and (k, fmt(k, sb[k])) in L_]

    def mine(self, key, a, x, setup):
        """같은 용도의 앞 셋업 a에서 직접 바꾼 항목. 그사이에 다른 용도로 달린 셋업 x에서 추천을 따라 바꾼 것은 뺀다"""
        ks = self.own(a, setup, key)
        if ks and x and x[2] != key[2]:
            by, base = self.own(x, setup, key), self.home(x, self.groups[x]["setup"])[0]
            ks = [k for k in ks if k in by or base[k] == setup[k]]
        return ks

    def aside(self, key, setup):
        """같은 용도에서 바로 앞에 달린 셋업보다 직접 바꾼 것이 적은(그것이 같으면, 같은 용도에서 깨끗이 달린 것 가운데 지금 값과 더 비슷한) 앞 셋업: 다른 용도로 바로 앞에 달린 것이거나, 그사이에 차고에서 불러와 추천을 본 것. [용도, 셋업, 직접 바꾼 항목, 되돌린 항목] 또는 None"""
        new, t = key not in self.came, key[:2]
        a, x = (self.final.get(key[:3]), self.ends.get(t)) if new else (self.came[key], self.past_[key])
        lo, hi = (self.since.get(t, 0), float("inf")) if new else self.gap_[key]
        twin = lambda k: next((o for o in [(*t, "race" if k[2] == "quali" else "quali", k[3])] if not self.before(k, key) and (self.groups.get(o) or {}).get("n")), k)      # 다른 용도로만 달린 셋업을 불러와 본 추천은 그 주행으로 계산한 것이다: 그 달린 셋업이 앞 셋업이다
        L_ = [x] + [twin((*t, q, p["skey"])) for q in PURPOSE for p in self.plans.get((*t, q), []) if lo < p["ts"] <= hi]
        L_ = [(len(ks), i, k, ks) for i, k in enumerate(dict.fromkeys(L_)) if k != a and self.before(k, key) for ks in [self.own(k, setup, key)]]
        n, _, k, ks = min(L_, default=(99, 0, None, ()))
        far = lambda q: sum(self.groups[q]["setup"][i] != setup[i] for i in KEYS) if k[2] == key[2] and self.groups[k]["n"] else 0
        return [k[2], k[3], ks, list(self.took(k, self.groups[k]["setup"], setup))] if n <= LONG and (not a or (n, far(k)) < (len(self.own(a, setup, key)), far(a))) else None

    def before(self, a, key):
        """셋업 a가 셋업 key보다 먼저 처음 달린 것인지"""
        return a in self.by and a != key and (key not in self.by or self.by[a][0]["id"] < self.by[key][0]["id"])

    def side(self, key, setup):
        """aside를 (앞 셋업, 직접 바꾼 항목, 되돌린 항목)으로. 달린 셋업은 처음 달린 때에 정해 적어 둔 것을 쓴다. 그 앞 셋업을 기록에서 지웠으면 None"""
        key = tuple(key); L_ = [r["sums"]["side"] for r in self.by.get(key, ()) if "side" in r["sums"]]
        x = L_[0] if L_ else self.aside(key, setup)
        a = x and (*key[:2], *x[:2])
        return (a, x[2], x[3]) if x and self.before(a, key) else None

    def trail(self):
        """셋업마다, 바로 앞에 달린 셋업에서 직접 바꾼 항목(own)과 추천을 따라 되돌린 항목(back), 직접 바꾼 것이 많으면 그전에 달린 것 가운데 이어받은 셋업과 거기서 바꾼 항목(stem).
        처음 달린 때에 정해 랩에 적어 둔다: 나중에 앞 셋업의 추천이 달라져도 번호와 내가 고른 값이 바뀌지 않는다"""
        for k, L_ in self.by.items():
            own, a = next((r["sums"]["own"] for r in L_ if "own" in r["sums"]), None), self.came[k]
            back = self.undone(k, a, self.groups[a]["setup"], L_[0]["setup"]) if a else ()
            thru = self.thru(k, a, self.groups[a]["setup"], L_[0]["setup"]) if a and own is None else {}
            if own is None:
                own = self.mine(k, a, self.past_[k], L_[0]["setup"]) if a else []
            new = dict(own=own, **({"back": back} if back else {}), **({"thru": thru} if thru else {}))
            new["side"] = next((r["sums"]["side"] for r in L_ if "side" in r["sums"]), 0)
            if new["side"] == 0:
                new["side"] = self.aside(k, L_[0]["setup"])
            if len(own) > TUNE:
                new["stem"] = next((r["sums"]["stem"] for r in L_ if "stem" in r["sums"]), None)
                if not new["stem"]:
                    gs = self.chains[k[:3]]
                    a, ks = self.like(k, L_[0]["setup"], gs[:next(i for i, g in enumerate(gs) if g["key"] == k)])
                    new["stem"] = [a and a[3], list(ks)]
            for r in L_:
                if new.keys() - r["sums"].keys():
                    r["sums"].update(new)
                    try:
                        self.store.mark(r["id"], new)
                    except sqlite3.Error:               # 디스크가 가득 차서 못 적었어도 켜지게 한다. 다음에 켤 때 다시 적는다
                        pass

    def hand(self, k):
        """셋업 k에서 앞 셋업과 달리 직접 바꾼 항목"""
        return next((r["sums"]["own"] for r in self.by[k] if "own" in r["sums"]), ())

    def like(self, key, setup, gs):
        """gs 가운데 이 셋업과 가장 비슷한 것과, 거기서 직접 바꾼 항목. 그것도 TUNE보다 많이 다르면 (None, ())"""
        far = lambda x: sum(x["setup"][k] != setup[k] for k in KEYS)
        x = min(reversed(gs), key=far, default=None)    # 똑같이 비슷하면 나중에 처음 달린 것. 마지막으로 달린 때로 고르면 앞 셋업을 다시 달릴 때 번호가 바뀐다
        return (x["key"], self.own(x["key"], setup, key)) if x and far(x) <= TUNE else (None, ())

    def stem(self, key, setup, gs):
        """이 셋업이 이어받은 앞 셋업과, 거기서 직접 바꾼 항목. 바로 앞에 달린 셋업에서 직접 바꾼 것이 TUNE보다 많으면 그전에 달린 것(gs) 가운데 가장 비슷한 것이다.
        그것도 그만큼 다르면 처음부터 새로 고른 셋업이다(None)"""
        x = self.side(key, setup)
        if x and x[0][2] == key[2] and len(x[1]) <= TUNE and any(g["key"] == x[0] for g in gs):      # 차고에서 불러온 예전 셋업에서 이어 왔다
            return x[:2]
        new = key not in self.came                      # 아직 안 달린 셋업
        a = self.final.get(key[:3]) if new else self.came[key]
        ks = () if not a else self.mine(key, a, self.ends.get(key[:2]), setup) if new else self.hand(key)
        if len(ks) > TUNE:
            sk, ks = next((r["sums"]["stem"] for r in self.by.get(key, ()) if "stem" in r["sums"]), ("", ()))
            a = sk and (*key[:3], sk)
            if a is not None and all(g["key"] != a for g in gs):      # 아직 안 달렸거나, 이어받은 셋업을 기록에서 지웠다(그 뒤에 다시 달렸으면 이제는 이 셋업보다 뒤다)
                a, ks = self.like(key, setup, gs)
        return a, ks

    def line(self, key, setup):
        """이어받은 앞 셋업들을 가까운 것부터: [(앞 셋업, 그 값, 다음 셋업의 값, 거기서 직접 바꾼 항목)]. 퀄리에서 달리던 셋업으로 레이스를 달렸으면(또는 거꾸로) 그쪽에서 달린 것으로 이어진다"""
        key, out = tuple(key), []
        while True:
            gs = self.chains.get(key[:3], [])
            a, ks = self.stem(key, setup, gs[:next((i for i, g in enumerate(gs) if g["key"] == key), len(gs))])
            x = self.side(key, setup)
            if x and len(x[1]) <= TUNE:
                a, ks = x[:2]
            if not a:
                return out
            out.append((a, self.groups[a]["setup"], setup, ks))
            key, setup = a, self.groups[a]["setup"]

    def picked(self, a, also=None):
        """셋업 a에서 고른 느낌. also: 이 용도의 화면에서 고른 것도 함께(다른 용도의 주행으로 계산하는 화면)"""
        return self.feel_of(a) | (self.feel_of((*a[:2], also, a[3])) if also else set())

    def kept(self, key, setup, also=None):
        """이어받은 앞 셋업들에서 고른 느낌. 한 번 고친 것을 다시 키우지 않게 기억한다. 그 뒤에 '안정적인데 랩타임이 느림'을 골랐으면 뒤가 불안하던 것은 풀린 것으로 본다"""
        out, calm = set(), False
        for a, *_ in self.line(key, setup):
            f = self.picked(a, also)
            out |= {x for x in f if felt_metrics({x}) - (STABLE if calm else set())}
            calm = calm or "slow" in f
        return out

    @staticmethod
    def shift(E, m, done, x):
        """done만큼 옮긴 셋업에서 x만큼 더 옮겼을 때의 변화. 추천을 고를 때처럼, 트랙션 컨트롤 없이 탈출할 때 시험에서 잰 몫도 더한다"""
        d = E.move(done, x)
        return Advisor.exits(E, m, x, d, dict.fromkeys(d, 0.0))[0]

    def spare(self, E, m, src, key, setup, kept, now, also=None):
        """앞 셋업들에서 고른 문제(kept)마다, 다시 커져도 되는 양: 그 문제를 고른 뒤로 가장 많이 줄였을 때의 절반이 남는 데까지(계산으로).
        뒤 윙을 직접 낮추는 것처럼 그 뒤로 셋업이 많이 달라졌는데도 예전 느낌 때문에 지금 문제를 못 고치지 않게 한다. now: 지금 셋업에서 고른 문제(조금도 더 커지면 안 된다)"""
        out, low, left = dict.fromkeys(kept, 0.0), dict.fromkeys(kept, 0.0), set(kept) - now
        for a, s, *_ in self.line(key, setup) if E else ():
            d, f = self.shift(E, m, delta(src, setup), delta(setup, s)), felt_metrics(self.picked(a, also))      # 그 셋업의 값에서 지금 값을 뺀 것
            for q in left & d.keys():
                if q in f:
                    out[q] = max(0.0, .5 * (d[q] + low[q]))
                low[q] = min(low[q], d[q])
            left -= f
        return out

    def turn(self, E, m, src, key, setup, felt, also=None):
        """여러 문제를 골랐는데 지난 추천이 손대지 못한 것. 이번에는 그것부터 고친다(한 번에 하나씩 바꾸면 늘 같은 문제만 고치게 된다)"""
        L_ = self.line(key, setup)[:1] if E and len(felt) > 1 else ()
        d = self.shift(E, m, delta(src, setup), delta(setup, L_[0][1])) if L_ else {}      # 앞 셋업의 값에서 지금 값을 뺀 것
        return {q for q in felt & d.keys() & felt_metrics(self.picked(L_[0][0], also)) if d[q] < (LITTLE if q in effect.WHERE else SMALL[q])} if L_ else set()

    def home(self, key, setup):
        """(항목마다 내가 고른 값, 뒤 윙을 직접 바꾼 것 가운데 마지막이 낮춘 것이면 그 (전, 후)). 이어받은 셋업을 처음 것부터 따라오며, 추천과 상관없이 바꾼 항목만 옮긴다"""
        way, s0, a, ks = self.head(key, setup)
        out, cut, had = dict(s0), None, []              # had: 지나온 셋업마다 (그 값, 그때 내가 고른 값, 그때의 cut)
        if a:                                           # 여러 항목을 함께 바꿔 새 번호가 됐어도 뒤 윙을 직접 낮춘 것은 낮춘 것이고, 전에 낮춘 채로 두었으면 그것도 그렇다
            had = [self.homed(a)]
            if s0["RW"] <= had[0][0]["RW"]:
                cut = (had[0][0]["RW"], s0["RW"]) if "RW" in ks else had[0][2]
        had.append((s0, dict(out), cut))
        for (k0, a, b, ks), kb in zip(reversed(way), [x[0] for x in reversed(way[:-1])] + [key]):
            out.update({k: b[k] for k in ks})
            if "RW" in ks and a["RW"] != b["RW"]:       # 추천으로 더 내렸어도 직접 낮춘 값은 기억한다
                cut = (a["RW"], b["RW"]) if b["RW"] < a["RW"] else next((c for x, _, c in reversed(had) if x["RW"] == b["RW"]), None)      # 더 낮췄다가 앞의 값으로 되돌렸으면 그때대로
            L_, far = self.undone(kb, k0, a, b), ()
            T_ = {k: v for k, v in self.thru(kb, k0, a, b).items() if k not in L_}      # 되돌려 놓은 셋업에서 받은 추천을 달리기 전에 이어 따랐어도 되돌린 것이다
            for k in [*L_, *T_]:                        # 더 나빠서 되돌리라고 한 것을 따랐으면, 내가 고른 값도 그 값으로 달리던 때로 돌아간다
                v = T_.get(k, b[k])
                x = next((x for x in reversed(had) if x[0][k] == v), None)
                if not x and out[k] == a[k]:            # 이어받은 셋업들 밖의 셋업으로 되돌렸다
                    far = far or [self.chosen(kb, dict(b, **T_), [*L_, *T_])]
                    x = far[0]
                if x or out[k] == a[k]:
                    out[k] = x[1][k] if x else v
                    cut = cut if k != "RW" else x and x[2]
            had.append((b, dict(out), cut))
        return out, cut

    def chosen(self, key, setup, ks):
        """key 앞에 달린 것 가운데 항목 ks의 값이 setup과 같은 셋업의 (값, 거기서 내가 고른 값, 직접 낮춘 뒤 윙). 여럿이면 setup과 가장 비슷한 것, 그것도 같으면 나중에 처음 달린 것. 없으면 None"""
        L_ = [g for g in self.groups.values() if g["key"][:2] == key[:2] and self.before(g["key"], key) and all(g["setup"][k] == setup[k] for k in ks)]
        g = min(reversed(L_), key=lambda g: sum(g["setup"][k] != setup[k] for k in KEYS), default=None)
        return g and self.homed(g["key"])

    def head(self, key, setup):
        """(이어받은 셋업들, 그 처음 것의 값, 거기로 넘어오기 바로 앞의 셋업(없거나 전혀 다른 셋업이면 None), 그때 직접 바꾼 항목)"""
        way = self.line(key, setup)
        k0, s0 = way[-1][:2] if way else (tuple(key), setup)
        new = k0 not in self.came
        a = self.final.get(k0[:3]) if new else self.came[k0]
        ks, x = () if not a else self.mine(k0, a, self.ends.get(k0[:2]), s0) if new else self.hand(k0), self.side(k0, s0)
        if x:
            a, ks = x[:2]
        return way, s0, a if len(ks) <= LONG else None, ks

    def homed(self, k):
        """달린 셋업 k의 (값, 거기서 내가 고른 값, 직접 낮춘 뒤 윙). 처음 달린 때에 정해 적어 둔 것만 보므로 한 번만 구한다. 번호가 아주 많아도 깊이 들어가지 않게 앞 번호부터 차례로 구한다"""
        L_ = [k]
        while L_[-1] and L_[-1] not in self.homes:
            L_.append(self.head(L_[-1], self.groups[L_[-1]]["setup"])[2])
        for q in reversed(L_[:-1]):
            self.homes[q] = self.groups[q]["setup"], *self.home(q, self.groups[q]["setup"])
        return self.homes[k]

    def envelope(self, track, setup, car, home=None):
        """추천이 지나치게 멀리 가지 않게 하는 범위: 흔히 쓰는 범위(뒤 윙은 내가 고른 값 근처)와, '좋음'을 누른 셋업"""
        c, L_, w = self.spec(car), [g for k, g in self.groups.items() if k[:2] == (track, car)], (home or setup)["RW"]
        env = {**USUAL, **(c.P.get("usual", {}) if c else {}), "RW": (w - WING, w + WING)}
        for g in L_:
            if "good" in self.feel_of(g["key"]):
                env = {k: (min(a, g["setup"][k]), max(b, g["setup"][k])) for k, (a, b) in env.items()}
        return env

    def reference(self, track, car, purpose, now):
        """비교할 최고 기록: 같은 차로 now와 같은 타이어, 같은 트랙션 컨트롤로 달린 기록"""
        L_ = [g for k, g in self.groups.items() if k[:3] == (track, car, purpose) and g["n"] and k != now["key"]]
        if now["n"]:
            L_ = [self.only(g, kit(now)) for g in L_ if kit(now) in g["kits"]]
        return min(L_, key=lambda g: g["pace"], default=None)

    def source(self, key, setup):
        """이 화면을 계산할 주행: (셋업 묶음, 다른 용도의 주행인지, 알릴 말)"""
        g, other = self.groups.get(key), "race" if key[2] == "quali" else "quali"
        if g and g["n"]:
            return g, False, []
        alt = self.groups.get((*key[:2], other, key[3]))
        if alt and alt["n"]:
            return alt, True, [f"{PURPOSE[other]} 주행으로 계산했습니다."]
        near = [x for k, x in self.groups.items() if k[:2] == key[:2] and x["n"] and self.base_match(x["setup"], setup)] if key[2] == "race" else []      # 레이스 셋업이 퀄리 셋업에서 갈라진 경우
        if near:
            return max(near, key=lambda x: x["last"]), True, ["레이스 때 바꿀 수 있는 항목만 다른 셋업의 주행으로 계산했습니다."]
        return g, False, []

    def quota(self, g):
        """새로 권하기 전에 이 셋업으로 달려야 하는 깨끗한 랩 수"""
        return 1 if self.by_id[g["ids"][-1]]["stype"] in SHOT else NEW[g["key"][2]]

    def lent(self, g):
        """이 용도로는 랩이 모자란 셋업 g의 화면을 대신 계산할, 같은 셋업의 넉넉한 다른 용도 랩. '퀄리만'이면 퀄리 랩이 생긴 뒤로는 레이스 랩을 쓰지 않는다"""
        t, c, p, sk = g["key"]
        x = self.groups.get((t, c, "race" if p == "quali" else "quali", sk))
        return x if x and x["n"] and x["n"] >= self.quota(x) and (p == "race" or self.prefs.get("race") or not g["n"]) else None

    def basis(self, key, setup, usual=True, bias=None):
        """이 화면을 계산할 주행과, 이 셋업을 앞의 셋업에 견준 것: (셋업 묶음, 다른 용도의 주행인지, 알릴 말, 앞 셋업, 견준 결과). bias: 지난 변경을 따질 때의 저울 자리

        이 용도로는 아직 모자라고 같은 셋업의 다른 용도 랩은 넉넉하면 그 랩으로 계산한다. 한 랩을 더 달렸다고 있던 추천이 없어지면 안 된다.
        앞 셋업보다 나빠졌으면 제 랩으로 되돌리라고 한다"""
        (g, est, note), prev, ver = self.source(key, setup), None, None
        if g and g["n"] and not est:
            prev, ver = self.prior(self.early(g), g, self.adv(key[1]), key[2], self.past(key[2]) if bias is None else bias)
            alt = self.lent(g) if usual and g["n"] < self.quota(g) and not (ver and ver["state"] == "bad") else None
            if alt:
                g, est, note = alt, True, [f"{PURPOSE[alt['key'][2]]} 주행으로 계산했습니다."]
        return g, est, note, prev, ver

    def advice(self, track, car, purpose, setup, bias=None, count=None, went=False, low=None, ghost=False):
        """추천의 핵심. 화면용 사전을 돌려준다. went: 느낌을 골랐어도 더 나빠진 셋업이면 먼저 되돌린다(차고에서 이미 되돌려 놓았을 때). low: 차고에서 직접 낮춰 놓은 뒤 윙(아직 안 달림)"""
        adv = self.adv(car)
        lev, usual = adv.lev, bias is None
        parc = self.prefs["method"] == "parc"
        bias, old = (self.bias(purpose, car), self.past(purpose)) if usual else (bias, bias)      # old: 지난 변경을 따질 때
        count = int(count or self.prefs["count"])
        key = (track, car, purpose, skey(setup))
        other = "race" if purpose == "quali" else "quali"
        g, est, note, prev, ver = self.basis(key, setup, usual, old)
        out = dict(state="wait", picks=[], note=note, n=g["n"] if g else 0, est=est, feels=sorted(self.feel_of(key)),
                   skips=sorted(self.store.skips(track, car)), made=[*g["key"][2:]] if g and g["n"] else None)      # made: 어떤 랩으로 계산했는지 [용도, 셋업]
        if low is not None:
            out["low"] = low
        blind = False
        if not g or not g["n"]:
            ch = [x for x in self.chains.get(key[:3], []) if x["n"]]
            out["before"] = self.brief(ch[-1]) if ch else None
            if not ghost and not self.feel_of(key) - {"good"}:      # ghost: 고른 느낌이 없어도 계산한다(앞으로의 길을 미리 볼 때, road.py)
                return out
            # 아직 안 달린 셋업이라도 느낌을 고르면: 마지막 셋업의 측정값에 셋업 차이만큼의 예상 변화를 더해서 계산한다
            blind = out["est"] = est = True
            wet = any("젖은 노면" in r["why"] for r in self.by.get(key, ()))
            note.append("달리기 전 예상입니다. " + ("젖은 노면의 랩은 계산에 쓰지 않습니다. 마른 노면에서 달리면" if wet else "달리면") + " 더 정확해집니다.")
            if ch:
                m0 = adv.after(self.model.car(car), ch[-1]["m"], delta(ch[-1]["setup"], setup), self.effect(ch[-1]), delta(setup, setup))[0]
            else:
                m0 = {k: v[0] * .8 for k, v in lev.items()}
            g = dict(key=key, setup=setup, n=0, m=m0, best=None, pace=None, spread=None)
        feels = self.lit(key, g, est) - ({"good"} if went else set())      # 되돌려 놓고 누른 '좋음'은 나빴던 셋업을 두고 한 말이 아니다
        felt = felt_metrics(feels)
        m = apply_feel(g["m"] if blind else self.fair(g), feels, lev)
        ref = self.reference(track, car, purpose, g)
        gap, anchor, gname, real = 0.0, None, None, None
        h = g if blind else self.only(g, kit(g))
        if not blind and ref and ref["pace"] < h["pace"]:
            gap, anchor, gname = h["pace"] - ref["pace"], ref["setup"], "이 차 최고 기록"
            real, d = gap, lapdiff(ref, h, self.sways.get(h["key"][:3]))[0]
            # 운전 때문에 느린 만큼은 셋업으로 쫓지 않는다: 이어서 달린 랩끼리 견준 차이와, 코너마다 가장 빨랐던 통과끼리의 차이까지만
            gap = max(0.0, min(x for x in (gap, d or 0.0, self.pure(ref, h)) if x is not None))
        slack = slackness(m, lev)
        if "slow" in feels:
            gap, slack = max(gap, .35), max(slack, .5)
        gap = min(gap, .6)
        if feels == {"good"}:
            gap = 0.0
        also = purpose if est and not blind else None      # 다른 용도의 주행으로 계산하는 화면: 느낌은 이 화면에서 고른 것도 보고, 결과는 그 주행들로 따진다
        ch = [x for x in self.chains.get(g["key"][:3] if also else key[:3], []) if x["n"]]
        rules, back = self.worse(ch, adv, purpose, old, g["key"])
        home, cut = self.home(g["key"], setup)
        cut0 = cut
        if low is not None and (not cut or low < cut[1]):      # 차고에서 낮춰 놓은 뒤 윙도 직접 낮춘 것이다
            cut = setup["RW"], low
        base, revert, part = g, False, {}               # part: 직접 낮춘 뒤 윙은 두고, 함께 바꾼 것 가운데 되돌릴 항목 {항목: 앞 셋업의 값}
        mine = lambda x: self.home(x["key"], x["setup"])[0]["RW"]
        # 직선을 위해 직접 낮춘 뒤 윙이 다시 올라가는 셋업. 낮췄다가 조금 올린 것도, 그 셋업에서 내가 고른 값보다 낮으면 그렇다
        above = lambda x, c=cut: x["setup"]["RW"] > max(c[1] if c else home["RW"], setup["RW"]) and (c or mine(x) > home["RW"])
        if also and g["key"][3] == key[3]:              # 그 주행에서 지난 변경이 더 나빴으면 이 화면에서도 알려 준다
            x, v = self.prior(self.early(g), g, adv, purpose, old)
            if x and v["state"] == "bad" and v["n"][1] >= 2 and not self.driver(x, g, v):
                note.append(f"{PURPOSE[other]} 주행에서는 셋업 {self.numbers().get(x['key'])}보다 " + (f"{v['dlap']:.2f}초 느려졌습니다" if (v["dlap"] or 0) >= .01 else "나빠졌습니다") + (f". '{PURPOSE[other]}' 화면의 추천을 먼저 보세요." if other == "quali" or self.prefs.get("race") else "."))      # '퀄리만'이면 레이스 화면이 없다
        if prev:
            ver["ref"], ver["met"] = self.numbers().get(prev["key"]), prev["last"] > self.groups[key]["first"]      # met: 이 셋업을 달린 뒤에 앞 셋업도 다시 달렸다
            if ver.get("apart"):
                note.append(f"앞 셋업과 {ver['apart']} 달라 비교하지 않았습니다.")
            elif ver.get("on"):
                note.append(f"같은 조건({ver['on']})으로 달린 랩끼리 비교했습니다." + (" 이 셋업의 그런 랩이 1개라 덜 정확합니다." if ver["n"][1] < 2 else ""))
            if ver.get("odd"):                         # 기록 화면(app.js)에도 같은 말을 적는다
                note.append(f"{ver['odd']} 앞 셋업과 비교하지 않았습니다.")
            if ver.get("luck") and ver["n"][1] >= 2 and (ver["dlap"] or 0) > 0:
                note.append(f"셋업 {ver['ref']}보다 느린 것은 운전 차이로 보입니다." if ver["p"] >= .5 else
                            f"셋업 {ver['ref']}보다 느리지만 운전 차이일 수도 있습니다.")
            if ver["state"] == "bad" and ver["n"][1] >= 2 and (went or not feels) and len(ver["changes"]) <= LONG:
                if self.driver(prev, g, ver):
                    if (ver["dlap"] or 0) >= .1:        # 랩타임은 거의 같은데 움직임이 나빠진 것이면 운전 이야기를 하지 않는다
                        note.append(f"셋업 {ver['ref']}보다 느린 것은 운전 차이로 보입니다.")
                elif above(prev):                       # 함께 바꾼 것 가운데 되돌리면 계산상 나아지는 것만 되돌린다
                    cut = cut or (mine(prev), home["RW"])
                    F, x = self.effect(g), delta(setup, prev["setup"])
                    up = {k: adv.gain(car, purpose, bias, m, [x[IDX[k]] * (z == k) for z in KEYS], F) for k in KEYS if F and k != "RW" and x[IDX[k]]}
                    part = {k: prev["setup"][k] for k, v in up.items() if v > 0} if sum(max(0.0, v) for v in up.values()) >= LEAST else {}
                    if not above(prev, cut0):           # 모두 되돌리라고 하던 중에 윙을 낮춰 놓았다: 윙만 빼고 그대로 되돌린다
                        part = {k: prev["setup"][k] for k in KEYS if k != "RW" and prev["setup"][k] != setup[k]}
                    base, revert = (prev, True) if part else (g, False)
                    note.append(f"직접 낮춘 리어 윙({cut[0]}→{cut[1]})은 그대로 둡니다." if part else
                                f"셋업 {ver['ref']}보다 나빠졌지만, 직접 낮춘 리어 윙({cut[0]}→{cut[1]})은 다시 올리라고 하지 않습니다.")
                else:
                    base, revert = prev, True
                    # 앞 셋업도 그 전보다 나빴으면 더 나았던 셋업까지 되돌린다
                    while base["key"] in back and sum(back[base["key"]]["setup"][k] != setup[k] for k in KEYS) <= LONG and not above(back[base["key"]]):
                        base = back[base["key"]]
            elif ver["state"] == "bad" and ver["n"][1] >= 2 and feels - {"good"} and len(ver["changes"]) <= LONG and not self.driver(prev, g, ver) and not above(prev):
                note.append(f"셋업 {ver['ref']}보다 " + (f"{ver['dlap']:.2f}초 느립니다" if (ver["dlap"] or 0) >= .01 else "나빠졌습니다") + ". 고른 느낌을 끄면 되돌릴 값이 나옵니다.")
        if not revert and not est:                      # 바꿨다가 더 나빠서 이 셋업으로 돌아왔으면 그렇게 적는다
            last = max((x for x in ch if x["key"] != g["key"] and g["first"] < x["last"] < g["last"]), key=lambda x: x["last"], default=None)
            if last and back.get(last["key"], {}).get("key") == g["key"]:
                v = self.prior(self.early(last), last, adv, purpose, old)[1]
                L_ = [k for k in KEYS if last["setup"][k] != setup[k]]
                why = f"({', '.join(f'{NAME[k]} {fmt(k, last['setup'][k])}' for k in L_)})" if len(L_) <= 4 else ""
                note.append(f"셋업 {self.numbers().get(last['key'])}{why}보다 " + (f"{v['dlap']:.2f}초 빨라서" if (v["dlap"] or 0) >= .01 else "나아서") + " 돌아온 셋업입니다.")
        out["verdict"] = ver
        bm = apply_feel(self.fair(base), self.feel_of(base["key"]) | feels, lev) if revert else m
        bs = dict(setup, **part) if part else base["setup"] if revert else setup
        keys = RACE_KEYS if parc and purpose == "race" else KEYS
        race_m = race_E = None
        if parc and purpose == "quali":
            r = [x for k, x in self.groups.items() if k[:3] == (track, car, "race") and x["n"] and self.base_match(x["setup"], bs)]
            if r:
                r = max(r, key=lambda x: x["last"])
                race_m, race_E = apply_feel(r["m"], feels & {"slow"}, lev), self.effect(r)      # 안정적인데 느리다고 했으면 레이스에서 잰 뒤의 문제도 접어 둔다
                if r["key"] != g["key"]:
                    note.append("레이스 주행도 함께 봤습니다.")
        skip = self.store.skips(track, car)
        src = (ch[-1] if ch else None) if blind else base      # 계산의 바탕이 되는 랩들의 셋업
        E = self.effect(src)
        left = self.behind(track, car)
        if left or not E and self.pending(src):         # 지난 랩이나 방금 달린 랩을 계산하는 중
            out.update(state="calc", left=left, note=[], verdict=None if left else ver)
            return out
        done = delta(src["setup"], bs) if src else None
        if part:                                        # 앞 셋업에서 잰 값에, 남겨 두는 변경의 계산을 더한다
            bm = apply_feel(adv.after(self.model.car(car), self.fair(base), done, E, delta(bs, bs))[0], self.feel_of(base["key"]) | feels, lev)
        moved = {k for k in KEYS if setup[k] != bs[k]}   # 되돌릴 항목. 덤으로 하나 더 고를 때 이 가운데서 고르면 그 항목이 되돌리는 목록에서 빠진다
        # 파크페르메의 퀄리 화면: 퀄리 뒤에 못 바꾸는 값은 레이스 기준으로 먼저 정하고, 바꿀 수 있는 값은 레이스 값과 퀄리 때만 쓸 값을 따로 고른다
        two = parc and purpose == "quali" and not revert
        # 지난 추천에서 퀄리 때만 쓰기로 한 값이 차에 있으면 그 항목의 레이스 값. 그 값으로 이미 레이스를 달렸으면 레이스 화면은 그 랩으로 계산한다
        keep = self.race_values(track, car, bs) if parc and not revert and (purpose == "quali" or est) else {}
        give = lambda p, b: self.room(p, b, usual)
        if two:                                         # 레이스 값을 모든 항목에서 먼저 고르고, 남는 개수만큼 퀄리 때만 쓸 값을 고른다
            rb = self.bias("race", car) if usual else bias
            plan = [("race", rb, [k for k in KEYS if k not in keep], count, "race"), ("quali", bias, RACE_KEYS, 2, "quali")]
        elif keep and purpose == "race":                # 레이스 화면: 다른 것을 고르기 전에 먼저 레이스 값으로 되돌린다
            plan = []
        else:
            keep, plan = {}, [(purpose, bias, keys, 1 if revert else count, None)]
        # 새로 권하는 것은 몇 랩을 달린 뒤부터다: 첫 랩의 추천은 다음 랩에 절반 넘게 달라졌다. 고른 느낌이 있거나 이미 권한 것이 있으면 기다리지 않는다
        ask = self.choice(self.asked(dict(feels=sorted(feels | self.feel_of(key)), skips=sorted(skip))), purpose)
        cards = self.cards(key[:3], key[3])             # 느낌이나 설정을 바꿨다가 도로 되돌리면 그때 권한 것을 다시 보여 준다
        said = min((p for p in cards if p["state"] == "go" and p.get("ver") == CALC and self.choice(p.get("asked"), purpose) == ask and p.get("low") in (None, low) and not any(r.get("back") for r in p["picks"])),
                   key=lambda p: p.get("low") != low, default=None) \
            if usual and plan and not (ghost or revert) else None
        need = 1 if blind else self.quota(g)
        few = usual and bool(plan) and not (ghost or blind or revert or feels) and g["n"] < need
        had = usual and any(p["state"] == "go" and p.get("ver") == CALC and self.plain(p) for p in cards)      # 느낌 없이 이미 권한 적이 있는 셋업: 항목을 빼거나 설정을 바꾸면 기다리지 않고 다시 고른다
        lost = g["key"][2] == "race" and not self.prefs.get("race")      # 전에 달린 레이스 랩으로 계산하지만, 지금은 레이스 랩을 받지 않는 설정이다. 그 랩을 더 달리라고 하지 않는다
        short = dict(state="more", more=NEW[purpose] if lost else need - g["n"], by=purpose if lost else g["key"][2], own=NEW[purpose])
        if few and not said and not had:
            out.update(short)
            return out
        down = lambda k, n: k == "FW" and n < 0         # 프론트 윙을 내리는 변경인지
        if part:
            was = self.home(base["key"], base["setup"])[0]
            home = dict(home, **{k: was[k] for k in part})
        elif revert:                                    # 되돌리면서 하나 더 고를 때도, 코너별 변경에서도 지금 셋업에서 직접 낮춘 뒤 윙보다 올리지 않는다
            now_, (home, cut) = cut, self.home(base["key"], bs)
            cut = min((x for x in (now_, cut) if x), key=lambda x: x[1], default=None)
        # 앞 셋업들에서 고른 문제를 기억한다. 저울을 바꿔 보는 것(다른 방향)과 '안정적인데 랩타임이 느림'은 속도를 원하는 것이라 따지지 않는다
        old_feels = self.kept(base["key"], bs) | self.feel_of(base["key"]) if revert else self.kept(g["key"], setup, also)
        kept = None if not usual or "slow" in feels else felt_metrics(old_feels) - felt
        if kept is not None:
            kept = self.spare(E, bm, src["setup"] if src else bs, base["key"] if revert else g["key"], bs, kept, felt_metrics(self.feel_of(base["key"])) if revert else set(), also)
        turn = self.turn(E, bm, src["setup"] if src else bs, g["key"], bs, felt, also) if usual and not revert else set()
        # 추천을 따라오며 이미 내준 랩타임: 항목마다 내가 고른 값에서 지금 셋업까지 추천으로 바뀐 것을 한꺼번에 계산한 것
        # 예전 버전의 추천으로 쓰던 값에서 멀리 간 뒤 윙(far)이 잃는 것은 따로 적고, 다른 항목을 못 권하게 하지는 않는다
        far = bs["RW"] - home["RW"] if abs(bs["RW"] - home["RW"]) > WING else 0
        led = lambda F, a, b: F.move(delta(src["setup"], a), delta(a, b)) if F and src and a != b else dict(lap=0.0, st=0.0, loss=0.0)
        near = dict(home, RW=bs["RW"]) if far else home
        way = led(E, near, bs)
        # 이미 잃은 것은 코너에서 번 것으로 지우지 않고 센다: 모두 합쳐 조금 빨라졌어도 직선에서 내준 것은 남아 있다
        st = dict(setup=bs, m=bm, rm=race_m, done=done, lost=max(0.0, drain(way)), lost_r=max(0.0, drain(led(race_E, near, bs))))
        paid, lim, env = st["lost"], self.limits(rules, bs), self.envelope(track, bs, car, home)
        lock = {("RW", True, cut[1])} if cut else set()      # 직접 낮춘 뒤 윙은 그 값보다 올리라고 하지 않고 다른 항목으로 고친다
        out["tried"] = {k + "-+"[up]: v[0] for (k, up), v in lim.items() if v[0] is not None}      # 바꿨더니 더 나빴던 쪽: 이 값 너머로는 코너별 변경에서도 권하지 않는다
        for k, near_, v in (("RW+", min, home["RW"] + WING), ("RW-", max, home["RW"] - WING), *(("RW+", min, x[2]) for x in lock)):      # 뒤 윙의 한계도 그렇다
            out["tried"][k] = near_(v, out["tried"].get(k, v))
        if kept is not None and not felt:               # 추천으로 옮긴 값을 되돌리는 것도 그렇다
            out["tried"].update({k + "-+"[home[k] > bs[k]]: bs[k] for k in KEYS if home[k] != bs[k] and not (k == "RW" and abs(bs[k] - home[k]) > WING)})

        def choose(aim, b, s, ks, n, lf, quali=False, ban=(), cont=None, only=None):
            # 퀄리 때만 쓰는 값은 레이스에서 빼므로 레이스 주행으로는 따지지 않는다. 지난 추천과 앞에서 내준 랩타임은 이어서 센다
            return adv.pick(car, aim, s["setup"], s["m"], b, 0 if revert else gap, 0 if revert else slack, anchor, ks, skip | moved, n,
                            None if quali else s["rm"], lim, env, felt, E, s["done"], None if quali else race_E, lf,
                            (s["lost"], 0.0 if quali else s["lost_r"]), lock | set(ban), give(aim, b), cont, home, bs, felt - felt_metrics(old_feels), kept, turn, only)

        def fill(stick=None):
            """카드 하나를 고른다: (고른 것 [(변경, 기준, 저울, 레이스 값인지 퀄리 값인지)], 전에 나빠서 뺀 항목, 그나마 나은 것, 랩타임을 잃어서 뺀 것, 못 고친 문제, 다시 커지는 앞 문제, 내준 랩타임 때문에 뺐는지, 프론트 윙을 두느라 남은 문제).
            stick: 이미 권한 변경 {레이스 값인지 퀄리 값인지: [(항목, 칸)]}. 주면 그것만 지금 수치로 다시 계산하고, 하나라도 이제 권할 수 없으면 None"""
            at, picks, held, second, costly, rest, grant, again, full = st, [], set(), None, None, None, {}, {}, False
            fwkept = set()                              # 프론트 윙을 내리면 나아질 수 있지만 권하지 않은 고른 문제
            for aim, b, ks, n, part in plan:
                only = None if stick is None else stick.get(part, [])
                if only == []:
                    continue
                if two and part == "quali" and not only:    # 정해 둔 개수는 항목 수로 센다. 다 썼으면 레이스 값을 바꾸는 항목의 퀄리 값만 더 본다
                    free = count - len({p[0] for p, *_ in picks})
                    ks = ks if free > 0 else [k for k in ks if any(p[0] == k for p, *_ in picks)]
                    n = min(n, free if free > 0 else len(ks))
                    if n <= 0:
                        break
                ban, lead = set(), picks[0][0][2] if picks else None      # lead: 레이스 값으로 처음 고른 것의 점수
                while True:
                    got = choose(aim, b, at, ks, n, rest, part == "quali", ban, only=only)
                    if only and len(got) < len(only):
                        return None
                    sec, cos, end, lf, hd, ag, fk = adv.second, adv.costly, adv.end, adv.left, adv.held, adv.again, adv.fwkept
                    full = full or adv.full
                    # 레이스 기준으로 이어서 고르거나, 레이스 값으로 달린 뒤 같은 느낌을 또 골랐을 때 뽑힐 변경은 퀄리 때만 쓰는 값이 아니다
                    # (레이스 쪽은 한 항목을 한 번에 옮기는 폭이 정해져 있어 덜 간 것일 뿐이다). 빼고 다시 고른다. 다음 주행 뒤에 레이스 기준으로 나온다
                    nxt = dict(at, m=apply_feel(at["m"], feels, lev))
                    more = {(p[0], p[1] > 0) for p in got if part == "quali" and p[0] not in keep and not only
                            and any(t[1] * p[1] > 0 for s_, lf_, c_ in ((at, rest, lead), (nxt, None, None)) for t in choose("race", rb, s_, [p[0]], 1, lf_, cont=c_))}
                    if got and part == "quali" and not more and not only and all(fmt(k, end["setup"][k]) == fmt(k, setup[k]) for k in KEYS):
                        more = {(p[0], p[1] > 0) for p in got}      # 레이스 값을 도로 지금 값으로 돌리기만 하면 퀄리에서 바뀌는 것이 없고, 달려도 같은 카드가 되풀이된다
                    if not more:
                        break
                    ban |= more
                second, costly = second or sec and (sec, at["setup"]), costly or cos and (cos, at["setup"], aim, give(aim, b))
                picks += [(p, aim, b, part) for p in got]
                grant.update({(part, p[0]): x for p, x in zip(got, end["grants"])})
                at, rest, held = end, lf, held | hd
                again.update({(part, k): q for k, q in ag.items()})
                fwkept |= fk
            if E and picks:                                 # 하나씩은 느려지지 않아도 모두 바꾼 것을 한꺼번에 계산하면 느릴 수 있다. 그러면 뒤에서부터 뺀다
                def lap(P):
                    x = [0.0] * len(KEYS)
                    for p, *_ in P:
                        x[IDX[p[0]]] += p[1]
                    return E.move(done, x) if any(x) else dict(lap=0.0, loss=0.0)
                spent = lambda P: sum(max(0.0, toll(x[0][3])) for x in P if grant.get((x[3], x[0][0])))      # 하나씩 볼 때 안정을 위해 내주기로 한 랩타임
                R, Q = [x for x in picks if x[3] != "quali"], [x for x in picks if x[3] == "quali"]
                # 한꺼번에 계산한 값은 하나씩 계산한 값의 합과 조금 다르다. 그래서 내주기로 한 양이 아니라 내줘도 된다고 본 양과 견준다(느려지지 않는 것만 골랐으면 0)
                ok = lambda P: max([spent(P)] + [grant.get((x[3], x[0][0]), 0.0) for x in P])
                cap = give("race", rb) if two else give(purpose, bias)          # 내줄 수 있는 양을 넘지 않는다. 지난 추천으로 이미 내준 것(paid)도 센다
                while R and (lap(R)["lap"] > max(EPS, ok(R) + NEAR) or toll(lap(R)) > 0 and paid + toll(lap(R)) > max(EPS, cap + NEAR)):
                    R.pop()
                r0 = paid + max(0.0, toll(lap(R)))          # 퀄리 셋업은 레이스 기준에서 내준 것까지 합쳐서 본다
                extra = lambda f: f(lap(R + Q)) - f(lap(R))
                while Q and (extra(lambda d: d["lap"]) > max(EPS, ok(Q) + NEAR) or extra(toll) > 0 and r0 + extra(toll) > max(EPS, give("quali", bias) + NEAR)):
                    Q.pop()
                if stick is not None and len(R + Q) < len(picks):
                    return None
                picks = R + Q
            if any(p[0] == "FW" for p, *_ in picks):        # 프론트 윙을 올리는 카드에서는 "내리지 않습니다"라고 적지 않는다
                fwkept = set()
            return picks, held, second, costly, rest, again, full, fwkept

        def value(P):
            """카드 P의 (점수, 오차). 레이스 값은 레이스 기준으로, 퀄리 때만 쓰는 값은 그 위에서 퀄리 기준으로 센다"""
            g_, e_, m_, x0 = 0.0, 0.0, bm, done
            for q in (False, True):
                L_ = [y for y in P if (y[3] == "quali") == q]
                if L_:
                    x = [float(sum(y[0][1] for y in L_ if y[0][0] == k)) for k in KEYS]
                    a, b, m_ = adv.value(car, L_[0][1], L_[0][2], m_, x, E, x0, felt)
                    g_, e_, x0 = g_ + a, e_ + b, [u + v for u, v in zip(x0, x)] if x0 else x0
            return g_, e_
        fresh, stays = None if few and said else fill(), False
        if said:                                        # 이 셋업에서 이미 권한 카드: 지금 랩으로도 이득이 있고, 새로 고른 것이 오차를 넘게 낫지 않으면 그대로 둔다. 랩마다 다른 것을 권하면 아무것도 따라 할 수 없다
            stick = {}
            for r in said["picks"]:
                stick.setdefault(r.get("part"), []).append((r["k"], round((float(r["to"]) - float(r["frm"])) / STEP[r["k"]])))
            same = fill(stick)
            if same:
                (v0, _), (v1, e1) = value(same[0]), value(fresh[0]) if fresh else (0.0, 0.0)
                if v0 > 0 and v1 - v0 <= e1:
                    if said.get("low") is None:         # 뒤 윙을 낮추기 전에 권한 그대로다: 낮춘 동안에만 쓰는 카드로 따로 적지 않는다
                        out.pop("low", None)
                    fresh, stays = (*same[:7], same[7] | (fresh[7] if fresh and not any(p[0] == "FW" for p, *_ in same[0]) else set())), True      # 프론트 윙을 두느라 남은 문제는 새로 고를 때 알게 된다
        if not fresh:
            out.update(short)
            return out
        picks, held, second, costly, rest, again, full, fwkept = fresh
        cost = lambda d, n=2: f"랩타임 {signed(d['lap'], n)}초" + (f", 직선 {signed(d['st'])}초" if abs(d.get("st", 0.0)) >= .005 else "")
        total = f"{'리어 윙을 빼고 ' if far else ''}지금까지 따른 추천을 모두 합치면 계산상 " + (f"{abs(way['lap']):.2f}초 {'느려' if way['lap'] > 0 else '빨라'}졌습니다" if abs(way["lap"]) >= .005 else "랩타임은 그대로입니다") \
            + (f"(직선 {signed(way['st'])}초)." if abs(way["st"]) >= .005 else ".")
        stop = f"{'리어 윙을 빼고 ' if far else ''}지금까지 따른 추천으로 잃은 시간이 계산상 {paid:.2f}초라서(코너에서 번 시간은 넣지 않음), 더 느려지는 변경은 권하지 않습니다."
        if picks and usual and not revert and paid >= EPS:      # 하나하나는 작아서 0으로 보여도 쌓이면 느려진다
            note.append(total)
        nobrk = bool(E) and "brk" in felt and (g["m"] if blind else self.fair(base)).get("brk") is None      # 브레이크를 끝까지 밟은 곳이 적어서 제동 거리를 재지 못했다
        if felt and not picks and plan:
            # 저속 탈출은 가속을 10% 덜 할 때가 뒤 윙을 15 올릴 때보다 두세 배 더 줄었다
            show = lambda k, n, d, s0: f"{NAME[k]} {fmt(k, s0[k])}→{fmt(k, round(s0[k] + n * STEP[k], 1))}"
            fix = lambda q, v: "{} {}{}".format(told(q, v)[0], signed(told(q, v)[1]), UNIT[q])
            seen = lambda q: LITTLE if q in effect.WHERE else SMALL.get(q, 0)
            if held:
                note.append(f"줄일 수 있는 변경({', '.join(NAME[k] for k in KEYS if k in held)})은 지난번에 바꿨을 때 더 나빠져서 다시 권하지 않습니다.")
            elif costly:                                # 줄일 수는 있지만 계산상 랩타임을 잃는다
                (k, n, d, s, _), s0, aim_c, cap_c = costly
                q = min((q for q in felt if q in d), key=lambda q: d[q] / max(1e-6, s[q]))
                note.append((stop if paid + toll(d) > cap_c + NEAR and paid > EPS else "고른 문제를 줄이려면 랩타임을 잃습니다.")
                            + (f" 그나마 나은 것: {show(k, n, d, s0)} ({fix(q, d[q])}, {cost(d, 2 if d['lap'] >= .005 else 3)})"
                               + (f" 설정에서 {PURPOSE[aim_c]} 성향을 안정 쪽으로 옮기면 권합니다." if paid + toll(d) <= GIVE and q in STABLE else "") if d[q] <= -seen(q) and not down(k, n) else ""))
            elif second or not fwkept:                  # 프론트 윙을 내리면 나아질 수 있는데 "바꿔도 거의 줄지 않습니다"라고 하지 않는다. 아래에서 그 까닭을 적는다
                note.append(NOBRK if nobrk and felt == {"brk"} else "계산으로는 셋업을 바꿔도 거의 줄지 않습니다." + (" 가속을 조금 늦추는 쪽이 더 효과가 있습니다." if "rear_slow" in feels else "")
                            if E and not second else "줄어드는 양이 작고 확실하지 않아 권하지 않습니다." if E and second[0][4] >= .5 else "고른 문제를 고치면 다른 쪽이 더 나빠져 권하지 않습니다." if E
                            else "고른 문제를 눈에 띄게 줄일 만한 변경이 없거나, 있어도 다른 쪽이 더 나빠져 권하지 않습니다.")
            if E and second and not (costly and not held):      # 무엇을 얼마에 바꾸는 일인지는 알려 준다
                (k, n, d, s, _), s0 = second
                q = min((q for q in felt if q in d), key=lambda q: d[q] / max(1e-6, s[q]))
                if q in SCALE and d[q] <= -seen(q) and not down(k, n):
                    note.append(f"그나마 나은 것: {show(k, n, d, s0)} ({fix(q, d[q])}, {cost(d)})")
            if fwkept:
                note.append(FWKEEP)
        elif not (picks or revert or feels):
            if held:
                note.append(f"더 나을 것 같은 변경({', '.join(NAME[k] for k in KEYS if k in held)})은 지난번에 바꿨을 때 더 나빠져서 다시 권하지 않습니다.")
            if full and usual and paid >= EPS:
                note.append(stop)
        if nobrk and plan and NOBRK not in note:
            note.append(NOBRK)
        if plan and not (picks or revert) and usual and paid >= EPS and not any(t.startswith(stop) for t in note):      # 더 권할 것이 없는 때가 합이 가장 크다
            note.append(total)
        if lock and bs["RW"] >= cut[1] and felt & STABLE and not any("리어 윙" in t for t in note):
            note.append(f"직접 낮춘 리어 윙({cut[0]}→{cut[1]})은 " + ("그대로 두고 다른 항목으로 고칩니다." if picks else "다시 올리라고 하지 않습니다."))
        if far and usual and plan and not revert:
            if any(p[0] == "RW" and p[1] * far < 0 for p, *_ in picks):
                note.append(f"예전 버전의 추천으로 쓰던 값({home['RW']})에서 멀어진 리어 윙을 조금씩 되돌립니다.")
            elif far > 0 and "top" not in feels and "RW" not in skip:
                st_ = led(E, home, near)["st"]
                note.append(f"리어 윙이 쓰던 값({home['RW']})보다 {far}칸 높습니다" + (f"(계산상 직선 {signed(st_)}초)" if st_ >= .005 else "") + ". 직선이 느리면 '직선 속도 올리기'를 골라 보세요.")
        faint = {q for q in felt if E and q in SMALL and q not in effect.WHERE and sum(p[3].get(q, 0.0) for p, *_ in picks) > -SMALL[q]}      # 모두 바꿔도 줄어드는지 알 수 없는 문제
        grow = {}
        if felt and picks:
            z = E.move(done, [sum(p[1] for p, *_ in picks if p[0] == k) for k in KEYS]) if E else {}
            # 계산이 없는 차는 보통 차의 효과로 어림한 값이라 크기를 적지 않는다. 레이스는 레이스 값으로 달리므로 그것만 더한 것도 본다. 잠김과 온도, 마모는 줄마다 적는 문턱처럼 심한 정도로 보고, 온도와 마모는 한 문제이므로 더해서 본다
            nets = [z] if E else [{q: sum(p[3].get(q, 0.0) for p, *_ in x) for q in felt} for x in (picks, [y for y in picks if y[3] != "quali"])]
            m_ = capped(bm, lev)
            rise = lambda q, w: severity(q, m_[q] + w[q], lev, {**m_, q: m_[q] + w[q]}) - severity(q, m_[q], lev, m_) if not E and q not in SCALE and q in m_ and w.get(q) else 0.0
            bad_ = lambda f, w: any(w.get(q, 0) > (LITTLE if E and q in effect.WHERE else SMALL.get(q, .05) + 1e-9) for q in FEEL[f][1] if q in SCALE) or sum(rise(q, w) for q in FEEL[f][1]) > .06
            grow = {f: FEEL[f][1][0] for f in sorted(feels) if any(bad_(f, w) for w in nets)}
            if grow and not E:
                note.append(f"고른 문제 가운데 이번에 나빠질 수 있는 것: {', '.join(FEEL[f][0] for f in grow)}")
            elif grow:                                    # 앞뒤 문제를 함께 고르면 하나를 줄이는 변경이 다른 것을 키울 수 있다
                note.append(f"고른 문제 가운데 이번에 조금 나빠지는 것: {', '.join(f'{FEEL[f][0]} {signed(told(q, z[q])[1])}{UNIT[q]}' for f, q in grow.items())}")
            if not E:                                   # 계산이 없는 차에서 덤으로 고른 줄이라도, 그 문제를 줄인다고 적히는 줄이 있으면 "못 넣은 것"이 아니다
                at, eased = dict(bm), set()             # eased: 어느 줄에 줄어든다고 적히는 고른 문제. 모두 합쳐서 줄어들면(눈에 띄게 줄어들면 적히지 않았어도) 그것도 뺀다
                for p, aim, b, _ in picks:
                    e = adv.explain(car, aim, bs, at, p, b, slack, gap, anchor, real, felt)
                    rest = rest - {e["metric"]}
                    eased |= {q for q in felt if any(x["good"] and x["name"] == told(q, 0.0)[0] for x in e["eff"])}
                    at = {q: v + p[3].get(q, 0.0) for q, v in at.items()}
                rest = rest - {q for q in felt & at.keys() if at[q] - bm[q] <= -SMALL.get(q, .05) or q in eased and at[q] < bm[q]}
            miss = [f for f in sorted(feels) if f not in grow and FEEL[f][1] and set(FEEL[f][1]) & set(bm) and not set(FEEL[f][1]) - rest - faint]
            if miss:
                note.append(f"이번에 못 넣은 것: {', '.join(FEEL[f][0] for f in miss)}")
            if fwkept & rest & felt_metrics(miss if E else [*miss, *grow]):      # 그 가운데 프론트 윙을 내리면 나아질 수 있는 것
                note.append(FWKEEP)
            if "rear_slow" in feels and -.05 < z.get("out_slow", 0) <= -.005:      # 화면에는 −0.01°처럼 작게 나온다. 왜 그런지, 무엇이 더 나은지 적는다
                note.append(f"저속 탈출은 셋업으로 조금만 줄어듭니다(계산상 {signed(z['out_slow'])}°). 가속을 조금 늦추는 쪽이 더 효과가 있습니다.")
            sore = {q for p, _, _, part in picks for q in again.get((part, p[0]), ())}
            names = [FEEL[f][0] for f in sorted(old_feels) if f != "top" and felt_metrics({f}) & sore]
            if names:
                note.append(f"이전 셋업에서 고른 문제({', '.join(names)})가 다시 조금 커질 수 있습니다. 모두 불편하면 느낌을 함께 골라 주세요.")
            if "top" in sore:
                note.append("이전 셋업에서 '직선 속도 올리기'를 골랐지만, 이 변경은 최고 속도를 조금 낮춥니다.")
            # 고른 문제를 줄이는 줄인지. 내 최고 기록 쪽으로 돌아가는 줄은 아닐 수 있다
            cures = lambda p, aim, b: any(p[3].get(q, 0.0) <= (-LITTLE if q in SCALE else -.005) for q in felt) or adv.explain(car, aim, bs, bm, p, b, slack, gap, anchor, real, felt - faint, E)["metric"] in felt
            undone = list(dict.fromkeys(NAME[p[0]] for p, aim, b, part in picks if kept is not None and (bs[p[0]] - home[p[0]]) * p[1] < 0 and not again.get((part, p[0])) and not (p[0] == "RW" and abs(bs["RW"] - home["RW"]) > WING) and cures(p, aim, b)))
            if undone:
                note.append(f"고른 문제를 줄이려고, 전에 추천한 {', '.join(undone)} 변경을 되돌립니다.")
        if {"rear_slow", "rear_mid"} & set(feels) and g.get("ids") and self.by_hand(self.by_id[g["ids"][-1]]):
            note.append("한 단 높은 기어로 나가 보세요. 시험에서는 셋업을 바꿀 때보다 덜 미끄러졌습니다(트랙션 컨트롤 없이, 시속 130km 코너).")
        rows, cur, mm, tgt, tgt_race = [], dict(bs), dict(bm), dict(bs), None
        for p, aim, b, part in picks:
            if part == "quali" and tgt_race is None:
                tgt_race = dict(tgt)
            e = adv.explain(car, aim, cur, mm, p, b, slack, gap, anchor, real, felt - faint, E)
            if e["metric"] == "top" and purpose == "race" and part != "quali":
                e.update(short="직선 속도 올리기", why="최고 속도를 올려 봅니다. 레이스에서는 앞차의 바람에 따라 크게 달라져서, 결과에 최고 속도를 적지 않습니다.")
            if part:
                e["part"] = part
            e["conf"], e["conf_why"] = self.sure(e, E, g["n"], blind, bool(E) and abs(p[3]["lap"]) < E.sd([float(p[1] * (k == p[0])) for k in KEYS])["lap"])
            tgt[p[0]] = round(tgt[p[0]] + p[1] * STEP[p[0]], 1)
            for q, dv in p[3].items():
                if q in mm:
                    mm[q] += dv
            cur = dict(tgt)
            if E and e["metric"] == "lap":              # 어느 코너에서 빨라지는지(많이 빨라지는 곳부터). 직선에서 빨라지는 것이면 적지 않는다
                L_ = sorted((c["t"] - c["st"], c["n"]) for c in E.corners([float(p[1] * (k == p[0])) for k in KEYS])) if p[3]["st"] > .5 * p[3]["lap"] else []
                e["at"] = [n for y, n in L_ if y <= min(-.002, .5 * L_[0][0])][:3]
            elif E and e["metric"] in E.at:             # 실제로 줄어드는 코너. 문제가 있던 코너라도 거기서는 거의 안 줄면 적지 않는다
                L_ = E.where(e["metric"], [float(p[1] * (k == p[0])) for k in KEYS])
                e["at"] = [n for y, n in L_ if y <= min(-LITTLE, .5 * L_[0][0])][:3]
            else:
                e["at"] = [] if blind else [x["n"] for x in self.cause(base)["setup"] if e["metric"] in x["keys"]]
            rows.append(e)
        for f in () if E else grow:                     # "나빠질 수 있는 것"이라고 적은 문제가 어느 줄에도 없으면, 그것을 가장 많이 키우는 줄에 적는다
            if not any(not x["good"] and x["name"] == told(q, 0.0)[0] for q in FEEL[f][1] for e in rows for x in e["eff"]):
                y, i, q = max((p[3].get(q, 0.0) / SCALE[q] if q in SCALE else rise(q, p[3]), i, q) for i, (p, *_) in enumerate(picks) for q in FEEL[f][1])
                if y > 0:
                    rows[i]["eff"].append(dict(zip(("name", "d"), told(q, round(picks[i][0][3][q], 2))), unit=UNIT[q], good=False))
        if revert:
            back = [dict(k=k, name=NAME[k], frm=fmt(k, setup[k]), to=fmt(k, bs[k]), why="바꾼 뒤 더 나빠져서 이전 값으로 되돌립니다.", short="이전 값으로 되돌리기", src="방금 결과", eff=[], back=True)
                    for k in KEYS if setup[k] != bs[k] and (tgt[k] == bs[k])]
            for e in rows:
                e["frm"] = fmt(e["k"], setup[e["k"]])
            rows = back + [e for e in rows if e["frm"] != e["to"]]
        if usual and not (revert or feels or gap > .1) and -sum(e.get("lap", 0) for e in rows) < LEAVE * (EASE if stays else 1):      # 얻을 랩타임이 작으면 셋업을 바꾸게 하지 않는다. 한 칸씩 바꾸라는 카드가 끝없이 이어지지 않게
            c = None if blind else self.cause(g)
            if c and not c["need"] and c["drive"] and not c["setup"]:      # 셋업 문제가 안 보이고 운전에서 잃는 시간만 있다
                hold = "drive"
            elif E and rows and (all(e["metric"] in ("lap", "top", None) for e in rows)      # 랩타임만 보고 고른 것이거나, 랩이 넉넉한데 셋업 문제로 보인 코너를 고치는 것이 아니다
                                 or c and not c["need"] and not any(e["metric"] in x["keys"] for x in c["setup"] for e in rows)):
                hold = "small"
            else:
                hold = None
            if hold:
                rows, tgt, tgt_race, out["hold"] = [], dict(setup), None, hold
        forced = bool(keep) and purpose == "race" and self.feel_of(key) != {"good"}      # 레이스 화면에서 직접 좋다고 했으면 그 값을 레이스 값으로 본다
        liked = feels == {"good"} and not forced
        if liked:                                      # 마음에 든다고 한 셋업은 더 건드리지 않는다
            rows, tgt, tgt_race, revert = [], dict(setup), None, False
        if forced:                                      # 퀄리 때만 쓰기로 한 값이 차에 남아 있다. 레이스 값으로 되돌린다
            rows = [dict(k=k, name=NAME[k], frm=fmt(k, setup[k]), to=fmt(k, keep[k]), why="지난 추천에서 퀄리 때만 쓰기로 한 값입니다. 레이스에서는 레이스 값으로 되돌립니다.",
                         short="레이스 값으로 되돌리기", src="지난 추천", eff=[], back=True) for k in RACE_KEYS if k in keep]
            tgt = dict(setup, **keep)
            out.pop("hold", None)
        tgt_race = tgt_race or dict(tgt)                # 레이스 셋업(tgt_race)과, 거기서 퀄리 때만 바꾼 셋업(tgt)
        if two:
            race = dict(tgt_race, **keep)               # 퀄리 때만 쓰는 값이 차에 있으면 그 항목은 기억해 둔 레이스 값
            diff = [k for k in RACE_KEYS if fmt(k, race[k]) != fmt(k, tgt[k])]
            if rows or diff:
                out.update(two=True, raceTarget=tidy(race), raceBy=g["key"][2])      # 옆에 적는 랩타임을 어느 주행으로 계산했는지
            out.update(racev={k: [tgt[k], race[k]] for k in diff}, racek={k: [bs[k], v] for k, v in keep.items()})
            if diff:                                    # 레이스 때 되돌릴 값. 다음 추천에서도 잊지 않게 추천과 함께 기억한다
                out["raceBack"] = [dict(k=k, name=NAME[k], frm=fmt(k, tgt[k]), to=fmt(k, race[k])) for k in diff]
        if E and rows and not revert and not forced:
            x = delta(bs, tgt_race if two else tgt)
            out["lap"] = self.gap(E, done, x)
            if two and tgt != tgt_race:                 # 퀄리 때만 바꾸는 값이 레이스 셋업보다 얼마나 빠른지
                out["qlap"] = self.gap(E, [a + b for a, b in zip(done, x)], delta(tgt_race, tgt))
            if usual:                                   # 다 바꾸면 코너마다 어떻게 달라지는지
                out["spots"] = [dict(n=c["n"], t=round(c["t"], 3), **{k: round(c[k], 2) for k in effect.SLIP}) for c in E.corners(delta(bs, tgt), done)]
            if usual and len(rows) > 1 and not any(done):      # 권하는 셋업 그대로도 계산해 둔다
                self.goals[src["key"]] = [tidy(tgt)] + ([tidy(tgt_race)] if two else [])
                self.queue([src["key"]])
        out.update(state="good" if liked else "revert" if revert else "go" if rows else "ok", picks=rows, target=tidy(tgt), slack=round(slack, 2),
                   gap=round(gap, 3), real=round(real, 3) if real is not None else None, gapname=gname, feels=sorted(feels | self.feel_of(key)), skips=sorted(skip))
        if not blind and g["n"] < NEW[g["key"][2]]:
            note.append(f"랩이 {g['n']}개라 아직 덜 정확합니다.")
        if g["spread"] and g["spread"] > g["best"] * .008:
            note.append("랩마다 차이가 커서 덜 정확합니다.")
        if parc and purpose == "race" and not rows:
            left = [x["name"] for x in adv.symptoms(bm, None, [], purpose, bias, felt) if x["sev"] > .3 and (x["felt"] or not felt)][:2]
            note.append("레이스 때 바꿀 값은 지금이 좋습니다." if not left else f"남은 문제({', '.join(left)})는 레이스 때 못 고칩니다. 퀄리 전에 바꿀 값이 있는지는 위의 '퀄리'에서 볼 수 있습니다."
                        if felt else f"남은 문제({', '.join(left)})가 불편하면 느낌에서 고르거나, 위에서 '퀄리'를 눌러 보세요.")
        return out

    @staticmethod
    def gap(E, done, x):
        """화면에 적을 랩타임 변화: d 모두, st 그 가운데 직선에서 달라지는 것, sd 오차"""
        d = E.move(done, x)
        return dict(d=round(d["lap"], 5), st=round(d["st"], 5), sd=round(E.sd(x)["lap"], 5))

    @staticmethod
    def sure(e, E, n, blind, thin=False):
        """추천 하나를 얼마나 믿을 만한지: 2 높음, 1 보통, 0 낮음과 그 이유. thin: 예상 랩타임 변화가 그 오차보다 작다"""
        lv = 2 if e["p"] >= .85 else 1 if e["p"] >= .7 else 0
        if E:
            if blind:
                return min(lv, 1), "아직 안 달린 셋업이라 계산으로만 본 값입니다."
            if n < 2:
                return min(lv, 1), "한 랩으로 계산했습니다. 더 달리면 정확해집니다."
            if lv == 2 and e["metric"] in CHOSEN:           # 최고 속도와 제동 거리는 바꿔 보고 배운다. 줄의 이름도 '시험'이다
                return 1, "계산한 방향이 맞는지 달려서 확인하는 변경입니다."
            if lv == 2 and e["metric"] == "lap" and thin:
                return 1, "예상한 이득이 계산의 오차보다 작습니다."
            if lv == 2 and e["metric"] in effect.WHERE and not any(x["name"] == LABEL[e["metric"]] and abs(x["d"]) >= SMALL[e["metric"]] for x in e["eff"]):
                lv = 1                                      # 조금씩 바꾸므로 한 번의 변화는 랩마다의 차이보다 작다
            if e["k"] in ("FRH", "RRH") and lv == 2:        # 프로 셋업과 실제 랩타임으로 확인한 다른 항목보다 근거가 적다
                return 1, "차고의 효과는 실제 랩타임으로 덜 확인했습니다."
            return lv, ("게임에서 잰 차의 숫자로 내 랩을 다시 계산한 결과입니다.", "방향은 맞을 가능성이 크지만 효과가 작습니다.",
                        "효과가 작아서 랩마다의 차이에 묻힐 수 있습니다.")[2 - lv]
        if e["src"].startswith("이 차로"):
            return lv, "이 차로 바꿔 본 결과에서 배운 값입니다."
        return min(lv, 1), "일반적인 경향이라 직접 달려 봐야 압니다."

    def brief(self, g):
        return dict(track=g["track"], trackName=TRACKS.get(g["track"], f"트랙 {g['track']}"), car=g["car"], carName=car_name(g["car"]), purpose=g["purpose"],
                    setup=g["setup"], skey=g["skey"], n=g["n"], all=g["all"], best=g["best"], pace=g["pace"], ts=g["last"], first=g["first"], uid=g["uid"],
                    m={k: g["m"].get(k) for k in ("out_slow", "out_mid", "out_fast", "in_rear", "in_us", "mid_us_slow", "mid_us_mid", "mid_us_fast", "wearF", "wearR", "vmax", "brk")},
                    feels=[FEEL[f][0] for f in sorted(self.feel_of(g["key"])) if f in FEEL], tyre=TYRES.get(g["tyre"], ""))

    # ---- 추천 기억: 셋업을 바꾸는 동안에도 추천이 남아 있게 한다
    def race_values(self, track, car, setup):
        """지난 파크페르메 추천에서 퀄리 때만 쓰기로 한 값이 지금 차에 있으면 그 항목의 레이스 값 {항목: 값}.

        추천마다 세 셋업을 안다: 추천을 받은 셋업(racek), 추천한 셋업(racev), 그 레이스 셋업. 항목마다, 지금 셋업과 가깝고(세 항목까지 다른) 그 항목의
        값이 같은 가장 최근 것이 그 값을 퀄리 값이라고 했으면 그때의 레이스 값을 쓴다. 다른 셋업을 불러왔으면 쓰지 않는다.
        그 추천 뒤에 레이스를 달렸거나 다른 추천을 그대로 달려 봤으면 그때의 레이스 값이 지금의 레이스 값이다. 지금 값 그대로 레이스를 달렸거나,
        추천한 셋업보다 지금 셋업에 더 가까운 셋업으로 이미 레이스를 달린 값이거나, 그 뒤에 레이스 화면이 바로 지금 값을 권했으면 되돌릴 것이 없다."""
        out, todo = {}, set(RACE_KEYS)
        far = lambda s, ks=KEYS: sum(fmt(k, setup[k]) != fmt(k, s[k]) for k in ks)
        near = lambda s: far(s, [k for k in KEYS if k not in RACE_KEYS]) <= 3
        raced = [g for g in self.chains.get((track, car, "race"), []) if g["n"] and near(g["setup"])]
        L_ = [(p, dict(p["target"], **{k: v[1] for k, v in p["racev"].items()})) for p in self.plans.get((track, car, "quali"), []) if p.get("racev") is not None and p.get("target")]
        ran = {g["skey"]: g["last"] for g in self.chains.get((track, car, "quali"), []) if g["n"]}
        news = [(g["last"], g["setup"]) for g in raced] + [(p["ts"], race) for p, race in L_ if max(ran.get(skey(p["target"]), 0), ran.get(skey(race), 0)) > p["ts"] and near(race)]
        def born(p, k, v):                             # 이 레이스 값을 처음 말한 추천의 때(이 셋업을 권한 추천에서 물려받은 값이면 그 추천의 때)
            while (p.get("racek") or {}).get(k, (0, None))[1] == v:
                q = next((q for q, race in L_ if q["ts"] < p["ts"] and skey(p["setup"]) in (skey(q["target"]), skey(race)) and q["racev"].get(k, (0, None))[1] == v), None)
                if not q:
                    break
                p = q
            return p["ts"]
        news.sort(key=lambda x: -x[0])                 # (때, 레이스 셋업) 최근 것부터: 레이스로 달린 것과, 그대로 달려 본 추천이 말한 것
        aims = [(p["ts"], {r["k"]: r["to"] for r in p["picks"]}) for p in self.plans.get((track, car, "race"), []) if p["state"] == "go" and near(p["setup"])]      # 레이스 화면의 추천
        for p, race in L_:
            for s, rv in sorted(((p["setup"], p.get("racek") or {}), (p["target"], p["racev"]), (race, {})), key=lambda x: far(x[0])):
                if far(s) > 3:
                    continue
                for k in [k for k in todo if fmt(k, setup[k]) == fmt(k, s[k])]:
                    todo.discard(k)
                    if k in rv and fmt(k, rv[k][0]) != fmt(k, rv[k][1]):
                        t0 = born(p, k, rv[k][1]); t0, v = next(((t, x[k]) for t, x in news if t > t0), (t0, rv[k][1])); aim = next((to[k] for t, to in aims if t > t0 and k in to), None)
                        if fmt(k, setup[k]) not in (fmt(k, v), aim) and not any(fmt(k, g["setup"][k]) == fmt(k, setup[k]) and far(g["setup"]) < far(s) for g in raced):
                            out[k] = v
        return {k: out[k] for k in RACE_KEYS if k in out}

    @staticmethod
    def back_rows(setup, race):
        return [dict(k=k, name=NAME[k], frm=fmt(k, setup[k]), to=fmt(k, v)) for k, v in race.items()]

    def card(self, track, car, p, setup, a, g, E):
        """레이스 셋업과 퀄리 셋업을 한자리에 보여 줄 때 쓰는 것. 화면에만 쓴다: 추천(a)에는 아무것도 적지 않으므로 기억하는 추천과 보내는 자료는 그대로다.

        now 지금 차의 값, quali 추천한 셋업(권할 것이 없으면 지금 셋업), race 그 레이스 셋업(파크페르메가 아니면 None), qonly 퀄리 때만 바꾸라고 한 항목,
        basis 어떤 주행으로 계산했는지, trim 퀄리 뒤에도 바꿀 수 있는 항목마다 레이스 셋업에서 한 랩이 가장 빨라지는 변경(추천이 아니다), best 그 가운데 가장 빨라지는 것.
        계산하는 중이거나 보여 줄 셋업이 없으면 None"""
        if a["state"] == "calc" or not a.get("target") and a["state"] not in ("ok", "good"):
            return None
        parc, quali = self.prefs["method"] == "parc", tidy(a.get("target") or setup)
        race = tidy(a.get("raceTarget") or dict(quali, **self.race_values(track, car, quali))) if parc else None
        out = dict(parc=parc, now=tidy(setup), race=race, quali=quali, qonly=[r["k"] for r in (a["plan"]["rows"] if a["state"] == "plan" else a["picks"]) if r.get("part") == "quali"],
                   basis=dict(views.basis([self.by_id[i] for i in g.get("ids", ())]), by=g["key"][2]), trim=[], best=None)
        if parc and E:                                  # 추천이 넘지 않으려는 범위 안에서만 본다
            env = self.envelope(track, race, car)
            lo, hi = ({k: f(LIMIT[k][i], env[k][i]) for k in RACE_KEYS} for i, f in enumerate((max, min)))
            out["trim"] = [dict(x, name=NAME[x["k"]]) for x in views.trim(E, delta(g["setup"], race), race, lo, hi, RACE_KEYS, MOVES, STEP)]
            out["best"] = min(({q: x[q] for q in ("name", "n", "lap", "sd")} for x in out["trim"]), key=lambda x: x["lap"], default=None)
        return out

    def put(self, f, *a):
        """기록에 적는다. 디스크가 가득 찼거나 기록이 잠겨 있어도 화면은 그대로 보여 준다"""
        try:
            f(*a)
        except sqlite3.Error:
            pass

    def remember(self, key, setup, a, ts=None, here=False, seen=True):
        """이 셋업에서 한 추천을 남긴다. ts: 따라 하는 중에 다시 계산한 것이면 처음 권한 때(권하는 셋업이 그대로일 때만 쓴다). here: 지금 차에 있는 셋업인지. 그때를 함께 적어 둔다(at).
        seen: 차에 이 셋업이 그대로 있는 것을 보았는지. 못 보았으면(게임 신호가 아직 없다, 기록 화면이다) 예전 버전이 권한 것은 권할 것이 없어졌어도 거두지 않는다:
        차고에서 이미 따라 했을 수 있고, 퀄리 때만 쓰기로 한 값의 레이스 값도 거기에 있다"""
        sk, L_ = skey(setup), self.plans.get(tuple(key), [])
        old = next((x for x in L_ if x["skey"] == sk), None)
        had = [x for x in self.cards(key, sk) if x.get("ver") == CALC and x.get("asked")]
        mine = lambda x: (self.choice(x["asked"], key[2]), x.get("low"))
        now = self.choice(self.asked(a), key[2]), a.get("low")
        rest = sorted((x for x in had if mine(x) != now), key=lambda x: "low" in x)[:8]      # 다른 느낌이나 설정에서 권한 것. 차고에서 뒤 윙을 낮춰 놓은 동안에만 쓴 것은 뒤로 미룬다
        if a.get("state") == "ok" and (not old or seen or old.get("ver") == CALC):      # 랩이 늘거나 계산이 나아져 이제 권할 것이 없으면 이 셋업의 지난 추천은 거둔다. 다른 느낌이나 설정에서 권한 것은 옆에 치워 두었다가 도로 되돌리면 다시 보여 준다
            self.drop(key, sk)
            if rest:
                self.shelf[(*key, sk)] = rest
        if a.get("state") not in ("go", "revert") or not a["picks"]:
            if self.tell and a.get("state") in ("ok", "good"):      # 권할 것이 없다는 것도 적는다
                self.tell.plan(key, dict(skey=sk, setup=setup, state="ok", picks=[], n=a["n"], asked=self.asked(a)), self.sizes.get(key[1]))
            return
        L_ = self.plans.setdefault(tuple(key), L_)
        g = self.groups.get((*key, sk))
        p = dict(ts=time.time(), skey=sk, setup=setup, state=a["state"], picks=a["picks"], n=a["n"], best=g["best"] if g else None, ver=CALC)
        p["asked"] = self.asked(a)
        p["plain"] = not p["asked"][0] or any(self.plain(x) for x in had)
        p["made"] = a.get("made")
        if rest:
            p["others"] = rest
        self.shelf.pop((*key, sk), None)
        if "low" in a:
            p["low"] = a["low"]
        if old and self.was(old, p["picks"]):           # 느낌을 더 골라서 빠진 추천도, 이미 바꿔 놓았으면 직접 고른 값이 아니다
            p["was"] = self.was(old, p["picks"])
        if "racev" in a:                                # 파크페르메: 퀄리 때만 쓰는 값과 그 항목의 레이스 값을 함께 기억한다
            p.update(racev=a["racev"], racek=a["racek"], target=a["target"])
            if ts and old and old is L_[0] and old.get("target") == a["target"]:      # 레이스와 퀄리의 구분만 달라졌다: 그사이에 달린 레이스가 이 추천보다 나중이다
                p["ts"] = ts
        if here or old and "at" in old:
            p["at"] = p["ts"] if here else old["at"]
        late = here and old and old.get("at", old["ts"]) < self.tip.get((key[0], key[1]), 0) <= p["ts"]      # 그 뒤에 랩을 더 달리고 다시 불러온 셋업이다: 지금 다시 권한 것으로 적는다
        if L_ and old is L_[0] and not late:
            if old["n"] == p["n"] and [(r["k"], r["to"]) for r in old["picks"]] == [(r["k"], r["to"]) for r in p["picks"]] and all(old.get(q) == p.get(q) for q in ("racev", "racek")):
                if old.get("ver") != CALC or old.get("asked") != p["asked"] or old.get("made") != p["made"] or "low" in old and old["low"] != p.get("low"):
                    [old.pop(k, None) for k in ("others", "low")]
                    old.update({k: p[k] for k in ("picks", "ver", "asked", "plain", "made", "others", "low") if k in p})
                    self.put(self.store.set_plan, key, old)
                if self.tell:
                    self.tell.plan(key, p, self.sizes.get(key[1]))
                return
        if old:
            L_.remove(old)
        L_.insert(0, p)
        del L_[60:]
        self.put(self.store.set_plan, key, p)
        if self.tell:
            self.tell.plan(key, p, self.sizes.get(key[1]))

    @staticmethod
    def plain(p):
        """이 셋업에서 느낌 없이 권한 적이 있는지"""
        return p.get("plain", not (p.get("asked") or [[1]])[0])

    def cards(self, key, sk):
        """셋업 sk에서 권한 카드 모두: 지금 것, 느낌이나 설정을 바꾸기 전에 권한 것(others), 그 가운데 지금은 권할 것이 없어서 옆에 치워 둔 것(shelf)"""
        return [{k: v for k, v in x.items() if k != "others"} for p in self.plans.get(tuple(key), ()) if p["skey"] == sk for x in (p, *p.get("others", ()))] + self.shelf.get((*key, sk), [])

    def drop(self, key, sk):
        """셋업 sk에서 한 추천을 거둔다"""
        self.shelf.pop((*key, sk), None)
        L_ = self.plans.get(tuple(key), [])
        for x in [x for x in L_ if x["skey"] == sk]:
            L_.remove(x)
            self.put(self.store.drop_plan, key, sk)

    def asked(self, a):
        """추천을 바꾸는 것 가운데 사람이 고른 것: 느낌, 뺀 항목, 설정"""
        return [sorted(a["feels"]), sorted(a["skips"]), {k: self.prefs.get(k) for k in ("method", "count", "auto_quali", "auto_race", "bias_quali", "bias_race")}]

    @staticmethod
    def choice(asked, p):
        """asked 가운데 용도 p의 화면에서 추천을 바꾸는 것만(견줄 때 쓴다): 저울은 이 화면이 쓰는 것만 보고, 자동이면 손으로 옮겨 둔 자리는 보지 않는다"""
        if not asked or len(asked) < 3 or not isinstance(asked[2], dict):
            return None
        feels, skips, d = asked
        return feels, skips, d.get("method"), d.get("count"), [d.get("bias_" + q) if d.get("auto_" + q) is False else "auto" for q in PURPOSE if q == p or p == "quali" and d.get("method") == "parc"]

    @staticmethod
    def made(p, x):
        """용도 p의 화면에서 권한 x를 계산한 랩의 [용도, 셋업]. 느낌만으로 권한 것이면 None. 1.5.2까지는 적어 두지 않았지만, 제 랩이 있는 화면에서 권한 것에만 best가 있다"""
        return x["made"] if "made" in x else [p if x.get("best") is not None else "race" if p == "quali" else "quali", x["skey"]] if x.get("n") else None

    def forget(self, gone):
        """계산한 랩을 기록에서 지운 추천(gone(자리, 추천))을 잊는다. 그 셋업을 다시 달리면 처음부터 고른다.
        퀄리 때만 쓰기로 한 값이 차에 있으면 그 레이스 값은 알려 주어야 하니, 버리지 않고 asked를 None으로 적어 표시만 한다"""
        for k in self.shelf:
            self.shelf[k] = [x for x in self.shelf[k] if not gone(k[:3], x)]
        for k, x in ((k, x) for k, L_ in self.plans.items() for x in L_):
            bad, had = x.get("asked", 0) is not None and gone(k, x), x.pop("others", [])
            rest = [y for y in had if not gone(k, y)]
            if rest:
                x["others"] = rest
            if bad:
                x.update(asked=None, plain=False)
            if bad or len(rest) < len(had):
                self.put(self.store.set_plan, k, x)

    def lost(self):
        """켤 때 한 번: 1.5.2까지는 랩을 지워도 그 랩으로 계산한 추천을 그대로 두었다. 어느 용도의 랩이었는지 알 수 있게, 용도를 다시 나누기(rekey) 전에 본다"""
        cut, have = self.store.erased(), {}
        for r in self.rows:
            if r["clean"]:
                have.setdefault((r["track"], r["car"], r["purpose"], r["skey"]), []).append(r["ts"] or 0)

        def gone(k, x):
            m = self.made(k[2], x)
            some = lambda L_: m and any("made" in x or ts <= x["ts"] for ts in L_.get((*k[:2], *m), ()))      # made가 없는 것은 권하기 전에 달린 랩만 본다
            return some(cut) and not some(have)
        self.plans, self.shelf = self.store.plans() if cut else {}, {}
        self.forget(gone)

    def unlit(self, key, p):
        """느낌을 골라서 권한 추천인데 그 느낌을 껐고, 느낌 없이 권하기에는 그 셋업의 랩이 모자란지"""
        if not {*(p.get("asked") or [()])[0]} - {"good"} or self.plain(p):
            return False
        k = (*key, p["skey"])
        g, est, _ = self.source(k, p["setup"])
        if g and g["n"] and (g["n"] >= self.quota(g) or not est and self.lent(g)):
            return False
        return not (self.lit(k, g, est) if g and g["n"] else self.feel_of(k)) - {"good"}

    def given(self, key, setup=None):
        """key에서 권한 것들, 나중 것부터. 계산한 랩을 기록에서 지운 것(forget)과 느낌을 꺼서 거둔 것(unlit)은 뺀다.
        setup: 지금 차의 셋업. 거둔 추천대로 바꾼 값이 차에 남아 있으면 그 추천은 둔다: 도로 빼라고 해야 한다"""
        def left(p):
            v = setup and self.plan_view(dict(p, picks=[], was=self.was(p, ())), setup, (), key)
            return v and v["rows"] and v["same"]
        return [p for p in self.plans.get(tuple(key), ()) if p.get("asked", 0) is not None and (not self.unlit(key, p) or left(p))]

    @staticmethod
    def got(r, setup):
        """권한 변경 r을 했는지. 뒤 윙은 내리라는 것보다 더 낮춰 놓았어도 한 것이다: 도로 올리라고 하지 않는다"""
        return fmt(r["k"], setup[r["k"]]) == r["to"] or r["k"] == "RW" and setup["RW"] < float(r["to"]) < float(r["frm"])

    def plan_view(self, p, setup, also=(), key=None):
        """추천 하나와 지금 차의 값. also: 추천에 있던 것으로 볼 (항목, 값)들. key: 그 추천의 (트랙, 차, 용도). 주면 '다른 방향'에서 고른 것도 알아본다. 기억해 둔 레이스 값으로 바꾼 것도 추천에 없던 변경이 아니다"""
        rows, q = [], {r["k"] for r in p["picks"] if r.get("part") == "quali"}
        known = {(k, fmt(k, v[1])) for m in (p.get("racek"), p.get("racev")) for k, v in (m or {}).items()} | set(also)
        for r in p["picks"]:
            now = fmt(r["k"], setup[r["k"]])
            later = r.get("part") == "race" and r["k"] in q      # 레이스 때 쓸 값. 지금은 같은 항목의 퀄리 값으로 맞춘다
            rows.append(dict(r, now=None if later else now, done=not later and self.got(r, setup), later=later))
        L_ = [k for k in KEYS if setup[k] != p["setup"][k] and k not in {r["k"] for r in p["picks"]} and (k, fmt(k, setup[k])) not in known]
        was, alts = {(k, v) for k, v, _ in p.get("was", ())}, self.offered((*key, p["skey"])) if key else {}
        for k in L_:
            if (k, fmt(k, setup[k])) in was:            # 먼저 권해서 바꿔 놓았는데 지금 추천에는 없는 것
                rows.append(dict(k=k, name=NAME[k], frm=fmt(k, setup[k]), to=fmt(k, p["setup"][k]), now=fmt(k, setup[k]), done=False, later=False, back=True, eff=[], src="지금 추천에는 없음",
                                 short="앞서 권한 변경 빼기", why="앞서 권했지만 지금 추천에는 없습니다. 달리기 전에 원래 값으로 돌려놓아 주세요."))
        diff = {k: fmt(k, setup[k]) for k in KEYS if setup[k] != p["setup"][k]}
        side = [k for k in L_ if (k, fmt(k, setup[k])) not in was and any(x.get(k) == fmt(k, setup[k]) for x in alts.values())]      # '다른 방향'에서 고른 것
        row = lambda k: dict(name=NAME[k], frm=fmt(k, p["setup"][k]), now=fmt(k, setup[k]))
        other = [row(k) for k in L_ if (k, fmt(k, setup[k])) not in was and k not in side]
        return dict(skey=p["skey"], ts=p["ts"], best=p["best"], rows=rows, over=any(r["done"] and r["now"] != r["to"] for r in rows), done=sum(r["done"] for r in rows), need=sum(not r["later"] for r in rows), other=other,
                    side=[row(k) for k in side], alt=next((n for n, x in alts.items() if diff and x == diff), None), same=len(other) <= 2)

    def follow(self, key, setup):
        """추천을 보고 값을 바꾸는 중이면(아직 안 달림) 그 추천을 진행 상황과 함께 계속 보여 준다."""
        L_, sk = self.given(key, setup), skey(setup)
        if not L_ or L_[0]["skey"] == sk or self.feel_of((*key, sk)):
            return None
        if any((self.groups.get((key[0], key[1], p, sk)) or {}).get("n") for p in ("quali", "race")):
            return None
        # 레이스 화면은 퀄리 주행으로도 계산하므로, 그 뒤에 다른 셋업으로 퀄리를 달렸으면 그 추천도 지난 것이다
        p, ch = L_[0], [x for q in {key[2], "quali"} for x in self.chains.get((key[0], key[1], q), []) if x["n"]]
        last = max(ch, key=lambda x: x["last"], default=None)
        kept = self.race_values(key[0], key[1], setup) if self.prefs.get("method") == "parc" else {}
        also = {(k, fmt(k, setup[k])) for k in kept}    # 지난번에 퀄리 때만 쓰기로 한 값을 다시 올린 것과, 레이스 화면이면 지금 따라 하고 있는 퀄리 화면의 추천에 있는 값
        for x in self.given((key[0], key[1], "quali"), setup)[:1] if key[2] == "race" else ():
            on = {k: {fmt(k, v) for v in (x["setup"][k], x["target"][k], (x.get("racev") or {}).get(k, (0, x["target"][k]))[1])} for k in KEYS} if x.get("target") else {}
            to = {r["k"]: r["to"] for r in p["picks"]}      # 이 레이스 추천을 받은 셋업이나 권한 셋업이 그 퀄리 추천을 따라 가는 길에 있을 때만
            if on and all({fmt(k, p["setup"][k]), to.get(k)} & on[k] for k in KEYS) and self.plan_view(x, setup)["same"]:
                also |= {(k, fmt(k, v)) for m in (x["target"], {k: v[1] for k, v in (x.get("racev") or {}).items()}) for k, v in m.items()}
        if key[2] == "quali" and self.prefs.get("method") == "parc":      # 퀄리 화면이면 같은 셋업에 레이스 화면이 권한 값
            also |= {(r["k"], r["to"]) for x in self.given((key[0], key[1], "race"), setup)[:1] if x["skey"] == p["skey"] for r in x["picks"]}
        if last and last["skey"] != p["skey"] and last["last"] > p["ts"] or not self.plan_view(p, setup, also, key)["same"]:
            return None
        went = p["state"] == "revert" and any(r.get("back") and self.got(r, setup) for r in p["picks"])      # 되돌리라는 것을 이미 따르는 중이다
        low = setup["RW"] if setup["RW"] < p["setup"]["RW"] and not any(k == "RW" and x <= setup["RW"] <= y for k, x, y in self.asks((*key, p["skey"]))) else None      # 차고에서 뒤 윙을 직접 낮춰 놓았다
        a, old = self.advice(*key, p["setup"], went=went, low=low), self.plan_view(p, setup, also, key)      # 느낌이나 빼기를 누르면 바로 반영되게 다시 계산한다
        if a["state"] == "more" and p.get("ver") != CALC:
            return None
        few = a["state"] == "more" and self.choice(p.get("asked"), key[2]) != self.choice(self.asked(a), key[2])      # 랩이 모자라 새로 고르지 않는데, 남은 카드는 지금 고른 것으로 만든 것이 아니다: 바꿔 놓은 값만 도로 빼라고 한다
        if a["state"] in ("calc", "more") and p.get("ver") != CALC:      # 예전 버전이 권한 것은 보여 주지 않는다. 지난 랩의 계산이 끝나면 새로 권한다
            return a
        if a["state"] not in ("calc", "more") and p.get("ver") == CALC and self.choice(p.get("asked"), key[2]) == self.choice(self.asked(a), key[2]) and 0 < old["need"] == old["done"] and not old["other"] and not old["side"] \
                and {(r["k"], r["to"], r.get("part")) for r in a["picks"]} != {(r["k"], r["to"], r.get("part")) for r in p["picks"]}:      # 이미 그대로 바꿨다: 다른 트랙에서 배운 것 때문에 추천을 바꾸지 않는다
            rv = p.get("racev") or {}
            a = {k: v for k, v in a.items() if k not in ("lap", "qlap", "spots", "raceBack")}
            a.update(state=p["state"], picks=p["picks"], target=dict(setup), raceTarget=dict(setup, **{k: v[1] for k, v in rv.items()}))
            if "racev" in p:                             # 다시 계산해서 권할 것이 없어졌어도 전체 셋업에 레이스 열을 보여 준다
                a["two"] = True
            if rv:
                a["raceBack"] = [dict(k=k, name=NAME[k], frm=fmt(k, v[0]), to=fmt(k, v[1])) for k, v in rv.items()]
        elif a["state"] != "ok":                        # 바꾸는 중에는 권할 것이 없어져도 이 추천을 놓지 않는다
            self.remember(key, p["setup"], a, p["ts"])
        # 레이스 때 되돌릴 값: 이미 레이스 값으로 바꿔 놓은 항목(퀄리 값으로 바꾸라고 하는 중이면 그대로)과, 추천을 받은 뒤 그 값으로 레이스를 달린 항목은 뺀다
        rv = self.race_values(key[0], key[1], a["target"]) if a.get("raceBack") else {}
        back = [dict(r, to=fmt(r["k"], rv[r["k"]])) for r in a.get("raceBack", ()) if r["k"] in rv and (fmt(r["k"], setup[r["k"]]) == r["frm"] or any(x["k"] == r["k"] and x.get("part") == "quali" for x in a["picks"]))]
        back += [r for r in self.back_rows(setup, kept) if r["k"] not in {x["k"] for x in back + a["picks"]}]
        view = self.plan_view(p if a["state"] in ("calc", "more") and not few else dict(p, picks=a["picks"], was=self.was(p, a["picks"])), setup, also, key)
        if a["state"] in ("go", "revert") and not view["same"]:      # 방금 다시 고른 추천으로 보면 직접 바꾼 항목이 더 많다. 다음에 물으면 놓을 추천이니 지금 놓는다
            return None
        if a["state"] == "wait" and p.get("n") or (few or a["state"] == "wait") and not view["rows"]:      # 이 추천을 계산한 랩을 기록에서 지웠거나, 느낌을 골라 권했는데 그 느낌을 껐다: 따라 할 것이 없다
            return None
        if view["over"] or low is not None and not any(r["k"] == "RW" for r in view["rows"]):      # 더 낮춰 놓은 뒤 윙은 전체 셋업에서도 그대로 둔다
            a.update({t: dict(a[t], RW=setup["RW"]) for t in ("target", "raceTarget") if t in a})
        return dict(state="plan", base=a["state"], picks=[], note=a["note"], n=a["n"], est=a["est"], feels=a["feels"], skips=a["skips"], raceBack=back,
                    **{k: a[k] for k in ("lap", "qlap", "raceBy", "spots", "tried", "two", "target", "raceTarget") if k in a and (a["picks"] or k not in ("target", "raceTarget"))},      # 권할 것이 없으면 전체 셋업은 바꾸기 전의 것이라 주지 않는다
                    plan=view)

    def brake_note(self, feels, setup):
        """브레이크 압력은 추천 항목에 없어서(모든 셋업이 같은 값) 말로 알려 준다."""
        bp = (self.rec.s.setup or {}).get("bp") if self.rec.s else None
        if bp is None:
            bp = next((r["sums"].get("bp") for r in reversed(self.rows) if r["sums"].get("bp")), None)
        if not bp:
            return []
        if "brake" in feels and bp < 100:
            return [f"브레이크 압력(Brake Pressure)이 {bp}%입니다. 먼저 100%로 올려 보세요."]
        if "brake" in feels:
            return ["브레이크 압력은 이미 100%입니다."]
        if {"lock", "lockR"} & set(feels) and bp > 85:
            return [f"계속 잠기면 브레이크 압력(지금 {bp}%)을 2~3% 내려 보세요."]
        return []

    def game_note(self, g):
        """이 셋업의 랩이 다른 버전의 게임에서 달린 것이면 두 랩을 새로 달릴 때까지 알린다. 예전 랩에는 버전이 없다"""
        now, v = self.rec.s and self.rec.s.game, [self.by_id[i]["sums"].get("game") for i in g["ids"]]
        return ["게임이 업데이트되어 차가 달라졌을 수 있습니다. 몇 랩 새로 달리면 더 정확해집니다."] if now and v.count(now) < 2 and set(v) - {now, None} else []

    def symptoms(self, g, p):
        adv, f = self.adv(g["car"]), self.feel_of(g["key"])
        out = adv.symptoms(apply_feel(g["m"], f, adv.lev), g["agg"], self.map_for(g["track"]) or [], p, self.bias(p, g["car"]), felt_metrics(f))
        for x in out:                                   # 화면의 숫자는 느낌으로 올린 값이 아니라 실제로 잰 값
            x["v"] = None if x["k"] in CHOSEN or x["k"] not in g["m"] else round(g["m"][x["k"]], 2)
        return out

    def safe(self, f, *a):
        """화면에만 쓰는 계산(코칭 줄거리, 효과 그림, 셋업 카드)을 부른다. 실패해도 추천 화면은 멈추지 않는다: 그것만 None으로 두고, 같은 오류는 한 번만 적는다(화면이 매초 묻는다)"""
        try:
            return f(*a)
        except Exception as x:
            seen = self.__dict__.setdefault("oops", set())
            if (f.__name__, repr(x)) not in seen and len(seen) < 200:      # 오류 글이 매번 달라도 끝없이 쌓지 않는다
                seen.add((f.__name__, repr(x)))
                try:                                # 창 없이 켠 프로그램은 아래에서 적는 글을 볼 곳이 없다. 기록 폴더의 오류.txt에도 남긴다(main.py와 같은 꼴. 서로 다른 오류 20개까지만)
                    if len(seen) <= 20:
                        with open(os.path.join(self.dir, "오류.txt"), "a", encoding="utf-8", errors="backslashreplace") as h:
                            h.write(time.strftime("%Y-%m-%d %H:%M:%S\n") + traceback.format_exc() + "\n")
                except Exception:                   # 적다가 나는 오류 때문에 화면이 멈추면 안 된다
                    pass
                traceback.print_exc()
            return None

    def state(self, purpose=None):
        with self.lock:
            c = self.current()
            o = dict(ver=self.ver, hz=self.rec.hz, prefs=self.prefs, params=[dict(k=p[0], name=p[1], en=p[2], step=p[5], race=p[0] in RACE_KEYS) for p in PARAMS],
                     feels=[dict(name=g, items=[dict(k=k, name=n) for k, n, _ in L]) for g, L in FEEL_GROUPS], total=len(self.rows))
            o["scale"] = self.scale(is_eq(c["car"]) if c else is_eq(self.rows[-1]["car"]) if self.rows else True)
            if not c:
                return o
            p = purpose if purpose in ("quali", "race") and self.prefs.get("race") else c["purpose"]
            if not self.prefs.get("race"):
                p = "quali"
            track, car, setup = c["track"], c["car"], c["setup"]
            sk = skey(setup) if setup else ""
            o["view"] = dict(track=track, trackName=TRACKS.get(track, f"트랙 {track}"), car=car, carName=car_name(car), purpose=p, purposeName=PURPOSE[p],
                             auto=c["purpose"], stype=SESSIONS.get(c["stype"], ""), live=c["live"], off=bool(c.get("off")), setup=setup, skey=sk, long=L.HEAVY if c.get("off") and c["stype"] not in L.RACE else None,      # long: 기름을 이보다(kg) 많이 실은 연습이라 레이스로 본다
                             fuel=(self.rec.s.setup or {}).get("fuel") if self.rec.s and c["live"] else None)
            if self.rec.s and c["live"]:
                lv = self.rec.live
                o["live"] = dict(lv, pct=max(0, min(1, lv.get("ld", 0) / c["length"])) if c["length"] else 0)
            key = (track, car, p)
            if len(self.rows) and not any(r["track"] == track and not r["hidden"] for r in self.rows):
                o["view"]["fresh"] = True               # 이 트랙은 처음: 추천을 새로 시작한다
            full = ["랩을 저장하지 못했습니다. 이 프로그램을 켜 둔 채 디스크 공간을 늘려 주세요."] if self.unsaved else []
            if not setup:
                o["advice"] = dict(state="wait", picks=[], note=full, n=0, est=False, feels=[], skips=[])
                return o
            o["view"]["num"] = self.numbers().get((*key, sk))      # 이미 달린 셋업이면 그 번호
            a = self.follow(key, setup) or self.advice(track, car, p, setup)
            tried = a.pop("tried", None)
            own = self.rec.s.setup if self.rec.s and c["live"] and self.rec.s.team is not None else None      # 세션 신호만 왔거나 추천에 쓰지 않는 레이스이면 화면의 셋업은 차의 것이 아니라 마지막 기록의 것이다
            self.remember(key, setup, a, here=True, seen=bool(own) and skey(tidy(own)) == sk)
            a.pop("made", None)
            o["advice"] = a
            if a["state"] == "wait":                    # 전혀 다른 셋업을 불러왔을 때도 지난 추천을 같이 보여 준다
                q = next(((k, x) for k in (p, "race" if p == "quali" else "quali") for x in self.given((track, car, k), setup)[:1]), None)
                f, f2 = (self.feel_of((track, car, k, q[1]["skey"])) for k in ((q[0], "race" if q[0] == "quali" else "quali"))) if q else ((), ())
                if q and q[1].get("ver") == CALC and (q[1].get("asked") or [[]])[0] in (sorted(f), sorted({*f, *f2})) and not o["view"].get("fresh"):      # 이 트랙의 기록을 모두 지웠으면 그때의 추천도 보여 주지 않는다
                    a["plan"] = dict(self.plan_view(dict(q[1], was=()), setup), purpose=PURPOSE[q[0]])
                a["top"], a["ahead"] = self.top(track, car, p, setup), self.ahead(track, car, p, setup)
            if a["state"] in ("wait", "more"):
                if self.prefs.get("method") == "parc":      # 이 셋업의 깨끗한 랩이 아직 없거나 모자라도 퀄리 때만 쓰는 값이 차에 있으면 알려 준다
                    a["raceBack"] = self.back_rows(setup, self.race_values(track, car, setup))
            elif a["state"] == "plan" and (a["plan"]["other"] or a["plan"]["side"] or a["plan"]["over"]):      # 추천에 없던 것까지 바꾸면 추천의 예상은 맞지 않는다
                a["ahead"] = self.ahead(track, car, p, setup)
            if any(r["k"] == "FW" for r in (*a["picks"], *(a.get("plan") or {}).get("rows", ()), *a.get("raceBack", ()))):      # 앞서 권한 프론트 윙 올리기를 빼거나 이전 값, 레이스 값으로 되돌리라는 화면에서도 "내리지 않습니다"라고 적지 않는다
                a["note"] = [n for n in a["note"] if n != FWKEEP]
            a["note"] = full + a["note"] + self.brake_note(a.get("feels", []), setup)
            shown = {a["plan"]["skey"]} if a.get("plan") else {sk}
            here = sk
            if a["state"] == "plan":                    # 바꾸는 중에는 방금 탄 셋업의 상태를 보여 준다
                sk = a["plan"]["skey"]
            o["past"] = [dict(ts=x["ts"], best=x["best"], n=x["n"], picks=[dict(name=r["name"], frm=r["frm"], to=r["to"]) for r in x["picks"]])
                         for x in self.given(key) if x["skey"] not in shown][:5]
            g = self.groups.get((track, car, p, sk))
            if a.get("est"):                            # 추천을 다른 용도의 랩으로 계산했으면 나머지도 그 랩의 것을 보여 준다
                g = self.groups.get((track, car, "race" if p == "quali" else "quali", sk)) or g
            a["note"] += self.game_note(g) if g else []
            of = {p, g["purpose"]} if g and g["n"] else {*PURPOSE}      # 이 화면의 랩과, 추천을 계산한 랩. here: 바꾼 셋업으로 달렸지만 세지 않은 랩(출발 랩, 젖은 노면, 트랙 이탈)도 이유와 함께 보여 준다
            rows = [r for r in self.rows if not r["hidden"] and r["track"] == track and r["car"] == car and (r["skey"] == sk and r["purpose"] in of or r["skey"] == here != sk)]
            new = [r["id"] for r in rows if r["skey"] != sk][-9:]      # 추천을 계산한 랩이 밀려나지 않게, 바꾼 셋업의 세지 않은 랩은 아홉까지
            rows = [r for r in rows if r["skey"] == sk or r["id"] in new]
            best = {q: min((r["ms"] for r in rows if r["clean"] and r["purpose"] == q and (not g or q != g["purpose"] or r["id"] in g["ids"])), default=None) for q in PURPOSE}
            top = [r for r in rows[:-14] if g and r["id"] in g["ids"] and r["ms"] == best[g["purpose"]]][-1:]      # 최고 랩은 오래된 것이라도 남긴다
            o["laps"] = [dict(id=r["id"], num=r["num"], ms=r["ms"], clean=r["clean"], why=r["why"], tyre=TYRES.get(r["tyre"], ""), age=r["age"],
                              d=round((r["ms"] - best[r["purpose"]]) / 1000, 3) if best[r["purpose"]] else None, purpose=PURPOSE[r["purpose"]]) for r in reversed(top + rows[-14:][len(top):])]
            o["drill"] = self.safe(self.drill_brief, track, car, p)
            if g and g["n"]:
                o["symptoms"], o["cause"] = self.symptoms(g, p), dict(self.cause(g), gears=self.gears(g))
                if a.get("est") and o["cause"]["need"]:      # by: 다른 용도의 랩으로 세고 있으면 어느 랩이 더 필요한지
                    lost = g["key"][2] == "race" and not self.prefs.get("race")
                    o["cause"].update(need=cause.MIN if lost else o["cause"]["need"], by="" if lost else PURPOSE[g["key"][2]])
                E = self.effect(g)
                if E:                                   # 추천 항목마다 어디가 덜, 어디가 더 미끄러지는지(화면의 작은 그림)
                    o["fx"] = self.safe(views.fx, E, a["plan"]["rows"] if a["state"] == "plan" else a["picks"])
                o["card"] = self.safe(self.card, track, car, p, setup, a, g, E)
                if E and tried is not None:             # 예전 랩을 다시 계산하는 동안에는 무엇이 더 나빴는지 아직 모른다
                    o["cause"]["cures"] = self.cures(g, E, [k for k in (RACE_KEYS if self.prefs["method"] == "parc" and p == "race" else KEYS) if k not in a["skips"]], tried)
                    for n, y in list(o["cause"]["cures"].items()):
                        how = self.beside(y, a["plan"]["rows"] if a["state"] == "plan" else a["picks"])
                        if how < 0:
                            y["against"] = True
                        elif how > 0:
                            del o["cause"]["cures"][n]
                o["run"] = dict(n=g["n"], best=g["best"], spread=g["spread"], vmax=g["m"].get("vmax"), wearF=g["m"].get("wearF"), wearR=g["m"].get("wearR"), brk=g["m"].get("brk"),
                                purpose=PURPOSE[g["purpose"]])
                alts = []
                if a["state"] in ("go", "ok") and not a["est"]:
                    main = lambda L_: [r for r in L_ if r.get("part") != "quali"]      # 다른 방향은 레이스 기준의 변경만 견준다
                    now = [{r["k"]: r["to"] for r in L_} for L_ in (main(a["picks"]), a["picks"])]      # 퀄리 때만 권한 변경과 같은 것도 다른 방향이 아니다
                    for nm, bi in (("더 안정적으로", -.9), ("더 빠르게", .9)):
                        x = self.advice(track, car, p, setup, bias=bi)
                        d = x.get("lap") or {}
                        y = {r["k"]: r["to"] for r in main(x["picks"])}
                        if x["state"] == "go" and y and y not in now and not (bi > 0 and d.get("d", -1) > -EPS) and not (a.get("hold") and -LEAVE < d.get("d", -LEAVE) < 0):      # 그대로 두라고 한 까닭이 된 작은 이득은 권하지 않는다
                            now.append(y)
                            alts.append(dict(name=nm, lap=d.get("d"), st=d.get("st"), picks=[dict(k=r["k"], name=r["name"], frm=r["frm"], to=r["to"]) for r in main(x["picks"])]))
                o["alts"] = alts
                if a["state"] in ("go", "ok") and not a["est"]:
                    self.offer(g["key"], alts)
            return o

    @staticmethod
    def beside(y, rows):
        """코너 하나만 볼 때의 변경(y)을 추천(rows)과 견준 것. -1: 반대로 간다, 1: 추천이 이미 그 항목을 같은 쪽으로 더 많이 바꾼다(따로 말할 것이 없다), 0: 그 밖.
        레이스 때 쓸 값과 퀄리 때만 쓸 값이 함께 있으면 둘 다 지금 값과 견준다"""
        R = [r for r in rows if r["k"] == y.get("k")]
        v = [(float(r["to"]) - float(R[0]["frm"])) / (float(y["to"]) - float(y["frm"])) for r in R]
        return 0 if not v else -1 if min(v) < 0 else int(min(v) > 1.001)

    def cures(self, g, E, keys, tried={}):
        """셋업 문제가 있는 코너마다, 그 코너만 볼 때 가장 잘 듣는 변경 하나(한 번에 권하는 폭까지)와 랩타임 변화. 느려지지 않는 것이 먼저고, 없으면 조금(MID까지) 느려지는 것까지 본다.
        탈출은 추천과 같이 트랙션 컨트롤 없이 시험한 비율(part, %)도 함께 보고 고른다.
        눈에 띄게 줄이는 것이 없으면 이름 없이 준다(slow: 랩타임을 더 잃으면 줄일 수 있다). 지금 바꿀 수 없거나(파크페르메), 뺐거나, 바꿨더니 더 나빴던 쪽(tried)만
        들으면 아무 말도 하지 않는다. 프론트 윙을 내리는 것도 그렇게 본다(웬만하면 건드리지 않는다).
        휠스핀과 바퀴 잠김은 코너별 계산이 없어서 넣지 않는다"""
        out, moves, S0, at = {}, [], g["setup"], {c["n"]: i for i, c in enumerate(self.map_for(g["track"]) or [])}
        for k in KEYS:
            for n in MOVES[k]:
                if LIMIT[k][0] <= S0[k] + n * STEP[k] <= LIMIT[k][1] and not (k == "FRH" and n < 0 and not E.sure):
                    x = [float(n * (z == k)) for z in KEYS]
                    far = tried.get(k + "-+"[n > 0])
                    moves.append((k, n, E.vector(x), E.delta(x), k in keys and not (k == "FW" and n < 0) and (far is None or (S0[k] + n * STEP[k] - far) * n <= 0)))
        for y in self.cause(g)["setup"]:
            say, hush = None, False
            for q in (q for q in y["keys"] if q in effect.WHERE):      # 한 코너에 문제가 여럿이면 줄일 수 있는 첫 번째 것
                i, f, best, no = effect.W * at[y["n"]] + effect.WHERE[q][0], effect.SLIP[effect.WHERE[q][0]], None, set()
                now = (g["agg"][at[y["n"]]] or {}).get(f) or 0.0
                for k, n, v, d, free in moves:
                    v = round(v[i], 2)      # 화면의 "추천대로면"과 같은 자리에서 반올림해야 두 줄이 어긋나지 않는다
                    part = n * E.exit.get(k, 0.0) if q in SPIN else 0.0
                    z, lost = v + SPIN.get(q, 0.0) * part * now, toll(d)
                    if z <= -SEEN and (not free or lost > MID + NEAR):
                        no.add(lost > MID + NEAR)
                    elif z <= -SEEN and (not best or (lost > EPS, z) < best[0]):
                        best = (lost > EPS, z), k, n, v, d, part
                if best:
                    (_, z), k, n, v, d, part = best
                    say, hush = dict(f=f, slow=False, d=v, lap=round(d["lap"], 5), st=round(d["st"], 5), k=k, name=NAME[k], frm=fmt(k, S0[k]), to=fmt(k, round(S0[k] + n * STEP[k], 1))), False
                    if z - v < v and q != "out_slow":   # 계산보다 시험에서 잰 것이 더 큰 까닭이다. 2단 코너에서는 시험해도 달라지지 않아서 말하지 않는다
                        say["part"] = round(100 * part)
                    break
                say, hush = say or dict(f=f, slow=True in no), hush or False in no
            if say and not hush:
                out[y["n"]] = say
        return out

    def ahead(self, track, car, p, setup):
        """아직 안 달린 셋업이 마지막으로 달린 셋업에 견주어 어떻게 달라질지. 계산할 수 있는 랩이 없거나 바꾼 항목이 없으면 None"""
        g = max((g for g in self.chains.get((track, car, p), []) if g["n"]), key=lambda g: g["last"], default=None)
        E, x = self.effect(g), delta(g["setup"], setup) if g else ()
        if not E or not any(x) or self.behind(track, car) or self.pending(g):
            return None
        d, s = E.delta(x), E.sd(x)
        rows = [dict(name=LABEL[q], d=round(d[q], 2), unit=UNIT[q], good=d[q] < 0) for q in effect.WHERE if q in d and abs(d[q]) >= .05 and chance(abs(d[q]), s[q]) >= CLEAR]
        return dict(ref=self.numbers()[g["key"]], rows=sorted(rows, key=lambda r: (not r["good"], -abs(r["d"]))), lap=self.gap(E, [0.0] * len(KEYS), x))

    def road(self, purpose=None):
        """앞으로의 길(road.roadmap): 화면의 추천을 계속 따랐을 때의 예상. 이미 달린 셋업에 추천이 있을 때만 주고, 그 밖에는 None.
        화면(state)과 같은 추천을 다시 계산할 뿐, 기억하거나 적지 않는다. 계산이 무거워서(추천을 두 번 더 계산한다) 화면이 따로 묻고, 같은 물음에는 구해 둔 것을 준다"""
        with self.lock:
            c = self.current()
            if not c or not c["setup"]:
                return None
            p = purpose if purpose in ("quali", "race") and self.prefs.get("race") else c["purpose"]
            if not self.prefs.get("race"):
                p = "quali"
            track, car, setup = c["track"], c["car"], c["setup"]
            key, sk = (track, car, p), skey(setup)
            g = self.groups.get((*key, sk))
            if not g or not g["n"]:                     # 안 달린 셋업(따라 하는 중이거나 달리기 전 예상)에는 길을 그리지 않는다. 달린 셋업이면 follow()는 늘 None이라 부르지 않는다
                return None
            a = self.advice(track, car, p, setup)
            if a["state"] != "go" or a["est"]:
                return None
            stamp = (g["last"], tuple((r["k"], r["to"], r.get("part")) for r in a["picks"]), tuple(a["feels"]), tuple(a["skips"]), self.prefs["method"], self.prefs["count"], bool(self.prefs.get("race")),
                     tuple(self.bias(q, car) for q in PURPOSE), len(self.plans.get(key, [])), tuple(sorted((k, v[1]) for k, v in (a.get("racek") or {}).items())))
            old = self.routes.get((*key, sk))
            if not old or old[0] != stamp:
                old = self.routes[(*key, sk)] = stamp, road.roadmap(self, track, car, p, setup, a)
            return old[1]

    def top(self, track, car, p, setup):
        """이 트랙에서 같은 차로 가장 빨랐던 셋업과, 지금 셋업에서 다른 항목. 같은 용도로 달린 것이 없으면 다른 용도에서 찾는다"""
        for q in (p, "race" if p == "quali" else "quali"):
            g = min((g for g in self.chains.get((track, car, q), []) if g["n"] and g["best"]), key=lambda g: g["best"], default=None)
            if g:
                return dict(num=self.numbers()[g["key"]], best=g["best"], ts=g["last"], purpose=PURPOSE[q],
                            rows=[dict(name=NAME[k], frm=fmt(k, setup[k]), to=fmt(k, g["setup"][k])) for k in KEYS if fmt(k, setup[k]) != fmt(k, g["setup"][k])])

    # ---- 코칭: 셋업을 가리지 않고 모은 랩으로 본 운전(drill.py). 지금 연습할 코너(drilled)만 저장한다
    DRILL_T = ("t", "v", "th", "br")                    # 랩의 5m 기록 가운데 drill.where가 읽는 것. 이것만 남겨 둔다
    DRILL_V = ("lift", "bk", "pk", "rel", "trail", "vmin", "full", "vex", "fix", "thmin")      # 방금 랩에서 보여 줄 수치(drill.plan의 vals와 같은 것)
    # 지금 셋업의 셋업 문제(cause.FIELD의 이름)가 있는 코너에서는 그 미끄러짐의 결과인 수치를 운전으로 고치라고 하지 않는다
    DRILL_DROP = (({"us_in", "us_mid"}, {"vmin"}), ({"rs_out", "spin"}, {"full", "vex"}), ({"rs_in", "lockF", "lockR"}, {"lift", "bk", "pk", "rel", "trail"}))

    def drill_rows(self, track, car, purpose):
        """코칭에 모을 랩(달린 순서): 이 트랙·차·용도의 깨끗한 랩 가운데 가장 최근 것과 같은 타이어·트랙션 컨트롤로 달린 것. 셋업은 가리지 않는다.
        최고 기록의 4% 안(레이스는 보통 기록의 5% 안. group과 같은 규칙)에서 최근 drill.MOST랩"""
        rows = [r for r in self.rows if r["clean"] and not r["hidden"] and (r["track"], r["car"], r["purpose"]) == (track, car, purpose)]
        rows, race = [r for r in rows if (r["tyre"], self.tc(r)) == (rows[-1]["tyre"], self.tc(rows[-1]))], purpose == "race"
        ref = (A.median([r["ms"] for r in rows]) if race else min(r["ms"] for r in rows)) if rows else 0
        return [r for r in rows if r["ms"] <= ref * (1.05 if race else 1.04)][-drill.MOST:]

    def drill(self, purpose=None, track=None, car=None):
        """코칭 화면의 전부: drill.plan의 결과에 트랙·용도, 방금 랩(last), 바꾼 셋업을 아직 달리지 않았는지(testing)를 더한 것.
        트랙·차·용도를 주지 않으면 state()가 고르는 것. 한 번 계산한 것은 랩·셋업 문제·testing이 같은 동안 그대로 준다(받은 쪽에서 고치면 안 된다)"""
        with self.lock:
            c = self.current()
            p = purpose if purpose in PURPOSE and self.prefs.get("race") else c["purpose"] if c and self.prefs.get("race") else "quali"
            if track is None:
                track = c["track"] if c else None
            if car is None:                             # 지금 트랙이면 지금 차, 다른 트랙이면 거기서 마지막으로 달린 차
                car = c["car"] if c and c["track"] == track else next((r["car"] for r in reversed(self.rows) if not r["hidden"] and r["track"] == track), None)
            key, cm = (track, car, p), self.map_for(track) or [] if track is not None else []
            L_ = self.drill_rows(*key) if cm else []
            last = next((r for r in reversed(self.rows) if not r["hidden"] and (r["track"], r["car"], r["purpose"]) == key), None) if cm else None
            sk = skey(c["setup"]) if c and c["setup"] and (c["track"], c["car"]) == (track, car) else None      # 지금 차에 있는 셋업(이 트랙과 차를 보고 있을 때만)
            Q = self.given(key, c["setup"]) if sk else []
            # 추천을 받은 뒤 차의 값을 바꿨고 그 셋업으로는 아직 깨끗한 랩이 없다(follow가 '바꾸는 중'으로 보는 조건의 앞부분. 추천을 다시 계산하지 않고 안다)
            testing = bool(sk and Q and Q[0]["skey"] != sk and not self.feel_of((*key, sk)) and not any((self.groups.get((track, car, q, sk)) or {}).get("n") for q in PURPOSE))
            now = bool(last and c and not c.get("off") and c["purpose"] == p and c.get("uid") == last["uid"])      # 마지막 랩이 지금 세션의 랩이고, 지금 이 용도로 달리는 중인가(같은 세션이어도 추천에 쓰지 않는 레이스 주행 중이거나 다른 용도로 달리는 중이면 아니다). 화면은 그럴 때만 "방금 랩"이라고 적는다
            g = self.groups.get((*key, sk))
            if not (g and g["n"]) and L_:               # 지금 셋업으로 아직 안 달렸으면(다른 트랙을 볼 때도) 마지막으로 달린 셋업의 셋업 문제로 본다
                g = self.groups.get((*key, L_[-1]["skey"]))
            flags = {x["n"]: [{k: y[k] for k in ("f", "name", "hit", "of")} for y in x["setup"]] for x in self.cause(g).get("spots", ()) if x["setup"]} if g and g["n"] else {}
            sig = (tuple(r["id"] for r in L_), last and last["id"], tuple((n, y["f"], y["hit"], y["of"]) for n, v in flags.items() for y in v), testing, now)
            hit = self.drills.get(key)
            if hit and hit[0] == sig:
                return hit[1]
            o = dict(n=0, sets=0, best=None, best_id=None, median=None, ideal=None, goal=None, corners=[], top=[], sum=None, free=None, last=None)
            try:
                o.update(self.drill_plan(L_, last, cm, p, flags, key))
            except Exception:                           # 이상한 랩 때문에 추천 화면까지 멈추지 않게 한다. 랩이 바뀔 때까지는 다시 해 보지 않는다
                traceback.print_exc()
            o.update(track=track, trackName=TRACKS.get(track, f"트랙 {track}") if track is not None else "", car=car, purpose=p, purposeName=PURPOSE[p], testing=testing, now=now,
                     race=p == "race", need=max(0, drill.MIN - o["n"]))
            self.drills[key] = (sig, o)
            return o

    def drill_plan(self, L_, last, cm, p, flags, key=None):
        """drill()의 계산: 모은 랩 L_의 계획(drill.plan)과, 그 계획에 견준 방금 랩 last.
        랩마다 5m 기록에서 뽑은 것은 self.marks에 남겨 두므로, 새 랩이 오면 그 랩의 기록 하나만 읽는다"""
        M, T = {}, {}
        for r in L_ + ([last] if last and last["clean"] and last not in L_ else []):      # 깨끗하지만 너무 느려서 모으지 않은 방금 랩도 견줘 보여 준다
            m = self.marks.pop(r["id"], None)           # 꺼냈다 다시 넣는다: 요즘 쓴 것이 뒤로 가서, 넘칠 때 오래 안 쓴 것부터 버린다
            if m is None:
                try:
                    tr = self.trace(r["id"])
                    m = (drill.marks(tr, cm), {k: tr[k] for k in self.DRILL_T}) if tr and all(tr.get(k) for k in self.DRILL_T) else (None, None)      # 읽을 수 없거나 조작 기록이 없는 랩은 뺀다
                except (KeyError, IndexError, TypeError, ValueError):      # 이상한 기록도 한 번만 읽어 보고 그 랩을 뺀다
                    traceback.print_exc()
                    m = (None, None)
            self.marks[r["id"]] = m
            if m[0]:
                M[r["id"]], T[r["id"]] = m
        for i in list(self.marks)[:-60]:
            del self.marks[i]
        L_ = [r for r in L_ if r["id"] in M]
        hz = {i: self.low(self.by_id[i])[1] for i in M}      # 드문 신호로는 핸들을 고쳐 잡은 횟수가 적게 세어진다(10Hz면 넷에 하나쯤). 10Hz, 20·30Hz, 60Hz가 섞여 있으면 랩이 가장 많은 쪽의 횟수만 쓴다
        way = [(x > 30) + (x >= 15) for x in hz.values()]
        for i, w in zip(hz, way):
            if w != max(way, key=lambda x: (way.count(x), x)):
                M[i] = [m and dict(m, fix=None) for m in M[i]]
        t, race = self.timer(p, L_), p == "race"
        o = drill.plan(L_, T, M, cm, t, flags, self.drilled.get(key, ()))
        if key and o["n"] >= drill.MIN and o["top"] != list(self.drilled.get(key, ())):      # 다른 타이어로 바꿔 랩이 모자랄 때는 연습하던 코너를 잊지 않는다
            self.drilled[key] = o["top"]
            self.put(self.store.set_pref, "drilled", {json.dumps(k): v for k, v in self.drilled.items()})
        for x in o["corners"]:
            f = {y["f"] for y in x["setup"]}
            no = {k for on, ks in self.DRILL_DROP if on & f for k in ks}
            x["cn"] = A.CLASS_NAME[x["cls"]]
            if "tell" in x:                             # 레이스는 앞차와 타이어가 섞여 있어 무엇을 바꾸라고는 하지 않는다
                x["tell"] = [] if race else [y for y in x["tell"] if y["k"] not in no]
        if race and o["n"]:                             # 기름을 뺀 시간이라 랩타임으로 보여 줄 수 없다(cause와 같다)
            o["ideal"] = o["goal"] = None
        m = M.get(last["id"]) if last and last["clean"] else None
        return dict(o, last=dict(id=last["id"], clean=bool(last["clean"]), why=last["why"] or "", check=drill.check(o, last, M, cm, t) if m else [],
                                 vals={k["n"]: {q: m[i].get(q) for q in self.DRILL_V} for i, k in enumerate(cm) if m[i]} if m else {}) if last else None)

    def drill_brief(self, track, car, p):
        """추천 화면에 쓸 코칭의 줄거리: 연습할 코너(셋까지)와 거기서 보통 잃는 시간, 코너마다 잃는 시간(통과가 drill.MIN번 넘는 코너). 모은 랩이 없으면 None"""
        d = self.drill(p, track, car)
        if not d["n"]:
            return None
        C = {x["n"]: x for x in d["corners"]}
        top = [dict(n=n, to=C[n].get("to"), cn=C[n]["cn"], lose=C[n].get("tot", C[n]["lose"])) for n in d["top"]]
        return dict(n=d["n"], sets=d["sets"], best=d["best"], median=d["median"], sum=d["sum"], need=d["need"], now=d["now"], top=top, big=any(x.get("big") for x in d["corners"]), free=d["free"],
                    lose={x["n"]: x["lose"] for x in d["corners"] if x["of"] >= drill.MIN and not x.get("one") and not x.get("skip") and not (x.get("flat") and x.get("big"))})      # 셋업 차이나 직선 탓일 수 있는 코너는 운전 줄에 싣지 않는다

    def shape(self, track):
        """트랙 지도: 10m마다의 자리(x, z)와 코너가 있는 자리. 자리가 저장된 가장 빠른 랩으로 그린다. 한 번 만들면 끌 때까지 쓴다"""
        with self.lock:
            if track not in self.shapes:
                cm = self.map_for(track)
                for r in sorted((r for r in self.rows if r["track"] == track and r["clean"]), key=lambda r: r["ms"])[:8] if cm else ():
                    t = self.trace(r["id"])
                    if t and any(t.get("x") or ()) and any(t.get("z") or ()):
                        at, n = lambda c: min(n - 1, int(c["p"] / t["step"])), len(t["x"])
                        self.shapes[track] = dict(track=track, x=[round(v, 1) for v in t["x"][::2]], z=[round(v, 1) for v in t["z"][::2]],
                                                  corners=[dict(n=c["n"], cn=A.CLASS_NAME[c["c"]], x=round(t["x"][at(c)], 1), z=round(t["z"][at(c)], 1)) for c in cm])
                        break
            return self.shapes.get(track, {})

    # ---- 다른 화면
    def lap_view(self, r, best=None, sec=None):
        """화면에 보낼 랩 하나. best: 견줄 기록(ms), sec: 구간마다 가장 빠른 기록"""
        w, z, s = r["wear"], r["sums"] or {}, sectors(r)
        return dict(id=r["id"], ts=r["ts"], ms=r["ms"], clean=r["clean"], why=r["why"], tyre=TYRES.get(r["tyre"], ""), age=r["age"], sec=s,
                    top=[bool(s and sec and r["clean"] and a <= b) for a, b in zip(s or (0, 0, 0), sec or (0, 0, 0))],
                    d=round((r["ms"] - best) / 1000, 3) if best else None, vmax=z.get("vmax"), brk=z.get("brk"), tc=z.get("tc"),
                    wearF=round((w[2] + w[3]) / 2, 1) if w else None, wearR=round((w[0] + w[1]) / 2, 1) if w else None)

    def numbers(self):
        """셋업 번호: 같은 트랙·차·용도에서 처음 쓴 순서. 추천을 따르거나 몇 항목(TUNE)만 직접 바꾼 것은 앞의 번호를 잇는다: 1 → 1-1 → 1-2"""
        if self.names is None:
            self.names = {}
            for gs in self.chains.values():
                own, n = {}, {}                          # 셋업마다 묶음 번호, 묶음마다 마지막으로 붙인 숫자
                for i, g in enumerate(gs):
                    a, _ = self.stem(g["key"], g["setup"], gs[:i])
                    f = own[g["key"]] = own[a] if a else len(n) + 1
                    n[f] = n.get(f, -1) + 1
                    self.names[g["key"]] = f"{f}-{n[f]}" if n[f] else str(f)
        return self.names

    def compare(self, lap=None, ref=None, track=None, purpose=None):
        """랩 두 개를 코너마다 비교한다. 고르지 않으면 마지막 랩과 그 차의 최고 랩."""
        with self.lock:
            rows = [r for r in self.rows if not r["hidden"]]
            me = next((r for r in rows if r["id"] == lap), None)
            if not me:
                if track is None:
                    c = self.current()
                    track = c and c["track"]
                L_ = [r for r in rows if r["track"] == track]
                me = next((r for r in reversed(L_) if r["purpose"] == (purpose or r["purpose"])), L_[-1] if L_ else None)
                if not me:
                    return {}
                lap = None
            L_ = [r for r in rows if r["track"] == me["track"]]
            rest = [r for r in L_ if r is not me]
            rr, how = next((r for r in rest if r["id"] == ref), None), ""
            if not rr:
                ref = None
                fast = lambda x: min((r for r in rest if r["clean"] and x(r)), key=lambda r: r["ms"], default=None)
                mine = lambda r: (r["car"], r["purpose"]) == (me["car"], me["purpose"])
                rr, how = fast(mine), "내 최고 랩"
                if rr and me["clean"] and rr["ms"] >= me["ms"]:     # 고른 랩이 이미 최고 랩
                    o = fast(lambda r: mine(r) and r["skey"] != me["skey"])
                    rr, how = (o, "다른 셋업의 최고 랩") if o else (rr, "두 번째로 빠른 랩")
                if not rr:
                    rr = fast(lambda r: True)
                    how = "다른 차나 용도의 최고 랩" if rr else ""
            cm, lev, num = self.map_for(me["track"]) or [], self.adv(me["car"]).lev, self.numbers()
            brake = [A.brake_points(t["br"], cm, t["step"]) if t else [None] * len(cm) for t in (self.trace(r["id"]) if r else None for r in (me, rr))]
            out = []
            for i, k in enumerate(cm):
                a = me["corners"][i] if i < len(me["corners"]) else None
                b = rr["corners"][i] if rr and i < len(rr["corners"]) else None
                if not a:
                    continue
                gap = lambda n, q=0: round(a[n] - b[n], q) if b and a.get(n) is not None and b.get(n) is not None else None
                b0, b1 = brake[0][i], brake[1][i]
                x = dict(n=k["n"], p=k["p"], a=k["a"], b=k["b"], cn=A.CLASS_NAME[k["c"]], dt=round((a["tt"] - b["tt"]) / 1000, 3) if b else None, brake=b0,
                         brake2=b1, dbrake=b0 - b1 if b0 and b1 else None, vmin=a["vmin"], dv=gap("vmin"), vex=a["vex"], dvex=gap("vex"), thr=a["thr"], dthr=gap("thr"), sev={})
                for nm, f, key in (("in", "rs_in", "in_rear"), ("us", "us_in", "in_us"), ("mid", "us_mid", "mid_us_" + k["c"]), ("out", "rs_out", "out_" + k["c"])):
                    v, (ok, bad) = a.get(f), lev[key]
                    x["sev"][nm] = None if v is None else dict(v=round(v, 1), d=gap(f, 1), s=round(max(0, min(1.6, (v - ok) / (bad - ok))), 2))
                x["why"] = cause.lost(a, b, x) if b else []
                out.append(x)
            sets = {}
            for r in reversed(L_):
                k = (r["track"], r["car"], r["purpose"], r["skey"])
                g = sets.setdefault(k, dict(n=num.get(k), car=car_name(r["car"]), purpose=PURPOSE[r["purpose"]], laps=[]))
                g["laps"].append(dict(id=r["id"], ts=r["ts"], ms=r["ms"], why=r["why"]))
            side = lambda r: dict(self.lap_view(r), n=num.get((r["track"], r["car"], r["purpose"], r["skey"])), car=car_name(r["car"]), purpose=PURPOSE[r["purpose"]], tc=self.tc(r))
            return dict(track=me["track"], trackName=TRACKS.get(me["track"], f"트랙 {me['track']}"), rows=out, a=side(me), b=side(rr) if rr else None, how=how, lap=lap, ref=ref, odd=because(apart({self.low(me), self.low(rr)}), {self.low(me)}, {self.low(rr)}, False) if rr else "",
                        sets=list(sets.values()),
                        diff=[dict(name=NAME[k], a=fmt(k, me["setup"][k]), b=fmt(k, rr["setup"][k])) for k in KEYS if rr and me["setup"][k] != rr["setup"][k]])

    def history(self, track=None, car=None):
        """셋업별 기록과, 트랙마다의 요약"""
        with self.lock:
            out, laps, maps, best, sec, num = [], {}, {}, {}, {}, self.numbers()
            for r in self.rows:
                if r["hidden"]:
                    continue
                key = (r["track"], r["car"], r["purpose"])
                laps.setdefault((*key, r["skey"]), []).append(r)
                m = maps.setdefault(r["track"], dict(track=r["track"], trackName=TRACKS.get(r["track"], f"트랙 {r['track']}"), laps=0, best=None, sets=set()))
                m["laps"] += 1
                m["ts"] = r["ts"]
                m["sets"].add((r["car"], r["skey"]))
                if r["clean"]:
                    if r["purpose"] == "quali" and (m["best"] is None or r["ms"] < m["best"]):
                        m["best"] = r["ms"]
                    best[key] = min(best.get(key, r["ms"]), r["ms"])
                    s = sectors(r)
                    if s:
                        sec[key] = [min(a, b) for a, b in zip(sec.get(key, s), s)]
            kids = {}                                   # 셋업마다, 그다음에 달린 셋업들
            for k, a in self.came.items():
                kids.setdefault(a, []).append(self.groups[k]["setup"])
            for key, gs in self.chains.items():
                if track is not None and key[0] != track or car is not None and key[1] != car:
                    continue
                adv = self.adv(key[1])
                rec, high = {x["skey"]: x for x in self.given(key)}, {}      # high: 여정에서 셋업마다의 높이(초)
                g = max((g for g in gs if g["n"]), key=lambda g: g["last"], default=None)
                x = rec.get(g["skey"]) if g else None
                if x and x.get("ver") != CALC:
                    self.remember(key, g["setup"], self.advice(*key, g["setup"]), seen=False)      # 예전 계산으로 마지막 셋업에 남긴 추천은 지금 계산으로 바꾼다
                    rec = {x["skey"]: x for x in self.given(key)}
                for i, g in enumerate(gs):
                    b = dict(self.brief(g), short=(not g["n"] or g["n"] < self.quota(g)) and not self.lent(g))      # short: 랩이 모자라 추천하지 않았다(다른 용도의 랩으로 계산한 화면은 아니다)
                    a, v = self.prior([x for x in gs[:i] if x["n"]], g, adv, key[2], self.past(key[2])) if g["n"] else (None, None)
                    if g["n"]:                          # 견준 셋업의 높이에 잰 차이를 더한다: 잇는 선이 판정의 숫자와 어긋나지 않는다. 견준 것이 없으면 평균 랩(레이스는 pace)
                        t = [x for _, x in steady([(0, r["ms"] / 1000) for r in self.same(g)], self.sways[key])]
                        b["high"] = high[g["key"]] = high[a["key"]] + v["dlap"] if a and v["dlap"] is not None else g["pace"] if key[2] == "race" else sum(t) / len(t)
                    if a:
                        b["verdict"] = dict(state=v["state"], dlap=v["dlap"], changes=v["changes"], clean=v["clean"], rows=[r for r in v["rows"] if r["a"] is not None], ref=num[a["key"]], n=v["n"], few=min(v["used"]) < 2, apart=v.get("apart", ""), on=v.get("on", ""), odd=v.get("odd", ""), brk=v.get("brk", False))
                    if g["n"]:
                        b["sym"], b["cause"] = [x for x in self.symptoms(g, key[2]) if x["sev"] > 0], {k: v for k, v in self.cause(g).items() if k != "spots"}
                    b["num"], b["old"] = num[g["key"]], (rec.get(g["skey"]) or {}).get("ver", CALC) != CALC      # old: 추천이 예전 버전의 것인지
                    b["laps"] = [self.lap_view(r, best.get(key), sec.get(key)) for r in reversed(laps.get(g["key"], []))]
                    x = rec.get(g["skey"])
                    b["picks"] = [dict(k=r["k"], name=r["name"], frm=r["frm"], to=r["to"], short=r.get("short") or r.get("why"), part=r.get("part"),
                                       done=any(fmt(r["k"], s[r["k"]]) == r["to"] for s in kids.get(g["key"], ()))) for r in x["picks"]] if x else []
                    out.append(b)
            out.sort(key=lambda b: -b["ts"])
            return dict(rows=out, maps=sorted((dict(m, sets=len(m["sets"])) for m in maps.values()), key=lambda m: -m["ts"]))

    def learned(self, car=None):
        with self.lock:
            c = self.current()
            car = car or (c["car"] if c else "EQ")
            T = self.model.table(car)
            show = ("out_slow", "out_mid", "out_fast", "in_rear", "in_us", "mid_us_slow", "mid_us_mid", "mid_us_fast", "brk", "top", "lap")
            rows = [dict(k=r["k"], name=NAME[r["k"]], step=fmt(r["k"], STEP[r["k"]]), eff={m: r[m] for m in show}) for r in T]
            g = max((g for g in self.groups.values() if g["car"] == car and g["n"] and self.effect(g)), key=lambda g: g["last"], default=None)
            if g:                                       # 계산이 있는 차: 가장 최근 셋업에서 한 칸 바꿨을 때
                E = self.effect(g)
                for r in rows:
                    if r["k"] in effect.FLAT:           # 게임에서 재 봐도 코너와 랩타임이 거의 같았던 항목
                        r["eff"], r["calc"] = {}, False
                        r["flat"] = True
                        continue
                    x = [float(k == r["k"]) for k in KEYS]
                    d, s = E.delta(x), E.sd(x)
                    r["eff"], r["calc"] = {m: dict(v=round(d[m], 4), sd=round(s[m], 4), src="C", moved=0.0) for m in show if m in d}, True
            cars = sorted({k[1] for k in self.groups})
            tr = []
            for x in (x for x in cars if not is_eq(x)):
                acc = {}
                for (t, ca, p), gs in self.chains.items():
                    if ca != x:
                        continue
                    mine = [g for g in gs if g["n"] >= 2]
                    rest = [g for (t2, c2, p2), g2 in self.chains.items() if t2 == t and p2 == p and c2 != x and not is_eq(c2) for g in g2 if g["n"] >= 2]
                    if not mine or not rest:
                        continue
                    for m in ("out_slow", "out_mid", "out_fast", "in_rear", "in_us", "mid_us_slow", "mid_us_mid", "mid_us_fast", "vmax", "brk", "wearR", "wearF", "pace"):
                        f = (lambda g: g["pace"]) if m == "pace" else (lambda g: g["m"].get(m))
                        a, b = [f(g) for g in mine if f(g) is not None], [f(g) for g in rest if f(g) is not None]
                        if a and b:
                            # 셋업 차이로 설명되는 만큼은 빼고 차 자체의 차이만 본다
                            B = self.model.base.get("lap" if m == "pace" else m)
                            adj = 0.0
                            if B and m != "vmax":
                                adj = sum(B.predict(delta(h["setup"], g["setup"]))[0] for g in mine for h in rest) / (len(mine) * len(rest))
                            acc.setdefault(m, []).append(sum(a) / len(a) - sum(b) / len(b) - adj)
                n = max((len(v) for v in acc.values()), default=0)
                tr.append(dict(car=x, name=car_name(x), n=n, laps=sum(g["n"] for k, g in self.groups.items() if k[1] == x),
                               d={m: round(sum(v) / len(v), 2) for m, v in acc.items()}))
            seen_ = {(*o[:3], o[5]["key"], o[6]["key"]) for o in self.tests}      # 이웃한 셋업 한 쌍이 한 번. 두 빈도로 모두 달린 쌍은 나누어 배우지만(looks) 바꿔 본 것은 한 번이다
            return dict(car=car, carName=car_name(car), cars=[(x, car_name(x)) for x in cars], rows=rows, metrics={m: LABEL.get(m, "랩타임") for m in show},
                        units={m: UNIT[m] for m in show}, traits=tr, obs=sum(1 for o in seen_ if o[1] == car), all=len(seen_),
                        calc=TRACKS.get(g["track"], f"트랙 {g['track']}") if g else None, check=self.check(car) if g else None,
                        lev={k: dict(name=LABEL[k], ok=v[0], bad=v[1], base=self.level(self.spec(car))[k][0], unit=UNIT[k]) for k, v in self.adv(car).lev.items()})

    # ---- 운전 스타일
    def kind(self, eq):
        """이퀄(또는 논이퀄)로 달린 깨끗한 랩과 셋업 묶음"""
        return ([r for r in self.rows if not r["hidden"] and r["clean"] and is_eq(r["car"]) == eq],
                [g for g in self.groups.values() if g["n"] and is_eq(g["car"]) == eq])

    def style(self, eq=None):
        with self.lock:
            c = self.current()
            n = {x: len(self.kind(x)[0]) for x in (True, False)}
            if eq is None:
                eq = is_eq(c["car"]) if c and n[is_eq(c["car"])] else n[True] >= n[False]
            rows, gs = self.kind(eq)
            o = style.summary(rows, gs, self.base)
            o.update(eq=eq, count={"eq": n[True], "ne": n[False]}, scale=self.scale(eq))
            o["spots"] = [dict(trackName=TRACKS.get(t, f"트랙 {t}"), corners=[dict(n=cm[i]["n"], d=d) for i, d in L_ if i < len(cm) and d > .02])
                          for t, L_ in o["spots"].items() for cm in [self.map_for(t) or []]]
            f = {}
            for (t, car, p, s), w in self.feels.items():
                if is_eq(car) == eq:
                    for x in w - {"good"}:
                        f[x] = f.get(x, 0) + 1
            o["feels"] = [dict(name=FEEL[k][0], n=v) for k, v in sorted(f.items(), key=lambda x: (-x[1], x[0])) if k in FEEL][:3]
            best = {}
            for g in gs:                                # 트랙마다 가장 빨랐던 셋업의 평균
                if g["purpose"] == "quali" and (g["track"] not in best or g["pace"] < best[g["track"]]["pace"]):
                    best[g["track"]] = g
            o["setup"] = tidy({k: sum(g["setup"][k] for g in best.values()) / len(best) for k in KEYS}) if best else None
            o["tips"] = style.tips({x["k"]: x["p"] for x in o["axes"] if x["p"] is not None}, o["setup"])
            return o

    # ---- 화면에서 누른 것
    def act(self, a):
        with self.lock:
            t = a.get("do")
            if t == "feel" and a.get("what") in FEEL:
                c = self.current()
                p = a.get("purpose") if a.get("purpose") in PURPOSE else c and c["purpose"]
                if c and c["setup"]:
                    k = (c["track"], c["car"], p)
                    f = self.follow(k, c["setup"])      # 바꾸는 중이면 방금 탄 셋업의 느낌으로 적는다
                    sk = skey(c["setup"]) if not f else f["plan"]["skey"] if "plan" in f else self.given(k, c["setup"])[0]["skey"]      # 업데이트하고 지난 랩을 다시 계산하는 동안에는 추천이 아직 없다
                    if a["what"] == "good" and f and f.get("base") == "revert" and "good" not in f["feels"] and any(r.get("back") and r["done"] for r in f["plan"]["rows"]):
                        sk = skey(c["setup"])           # 더 나빠져서 되돌려 놓은 뒤의 '좋음'은 나빴던 셋업이 아니라 지금 차에 있는 셋업의 것이다
                    su = c["setup"] if sk == skey(c["setup"]) else self.given(k, c["setup"])[0]["setup"]
                    g, est = self.basis((*k, sk), su)[:2]
                    k, on = (*k, sk), a["what"] == "good"
                    had = {x: self.feels.get(x, set()) for x in [k] + ([g["key"]] if est else [])}      # 다른 용도의 주행으로 계산하는 화면에는 거기서 고른 느낌도 켜져 있다
                    new = a["what"] not in self.lit(k, g, est)
                    o = (*k[:2], "race" if p == "quali" else "quali", sk)
                    if new and o not in had and self.feels.get(o):      # 이 주행으로 계산하는 다른 용도의 화면에 켜 둔 것도 '좋음'과 문제가 함께 켜지지 않게 끈다
                        g2, est2 = self.basis(o, su)[:2]
                        if est2 and g2["key"] == k:
                            had[o] = self.feels[o]
                    for x, v in had.items():            # '좋음'과 문제는 같이 고를 수 없다
                        for w in [w for w in v if ((w == "good") != on if new else w == a["what"])]:
                            self.store.feel(*x, w)
                    if new:
                        self.store.feel(*k, a["what"])
                    self.feels = self.store.feels()
                    if sk == skey(c["setup"]) and self.feels.get(k, set()) <= {"good"} and not any((self.groups.get((*k[:2], q, sk)) or {}).get("n") for q in PURPOSE):
                        self.drop(k[:3], sk)            # 안 달린 셋업에서 고른 문제를 모두 뺐다: 그것만으로 권한 것도 거둬서, 그 앞에 따라 하던 추천을 다시 보여 준다
                    for x, v in had.items() if self.tell else ():
                        for w in v ^ self.feels.get(x, set()):
                            self.tell.event("feel", track=x[0], car=x[1], purpose=x[2], skey=x[3], what=w, on=int(w not in v))
            elif t == "skip" and a.get("k") in KEYS:
                c = self.current()
                if c:
                    self.store.skip(c["track"], c["car"], a["k"])
                    if self.tell:
                        self.tell.event("skip", track=c["track"], car=c["car"], item=a["k"], on=int(a["k"] in self.store.skips(c["track"], c["car"])))
            elif t == "pref":
                k, v = a.get("k"), a.get("v")
                if k == "method" and v in ("split", "parc") or k == "count" and v in (1, 2, 3) or \
                        k in ("bias_quali", "bias_race") and isinstance(v, (int, float)) and not isinstance(v, bool) and -1 <= v <= 1 or \
                        k in ("auto_quali", "auto_race") and isinstance(v, bool) or \
                        k == "race" and isinstance(v, bool) or k == "udp" and (v == 0 or valid_port(v)) or k == "asked" and v is True:      # asked: 파크페르메를 쓰는지 물어본 적이 있다(화면의 질문 카드). send.PREFS에 없어 보내지 않는다
                    if k.startswith("auto_") and v is False and self.prefs.get(k, True):      # 자동을 끄면 저울은 자동이 정해 둔 자리에서 시작한다
                        c = self.current()
                        b = self.lean(is_eq(c["car"]) if c else is_eq(self.rows[-1]["car"]) if self.rows else True)["v"]
                        self.prefs["bias_" + k[5:]] = b
                        self.store.set_pref("bias_" + k[5:], b)
                    self.prefs[k] = v
                    self.store.set_pref(k, v)
                    if k.startswith("bias_"):               # 저울을 직접 옮기면 자동은 꺼진다
                        self.prefs["auto_" + k[5:]] = False
                        self.store.set_pref("auto_" + k[5:], False)
                    if self.tell and k != "asked":
                        self.tell.prefs()
                else:
                    return dict(ok=False)
            elif t == "hide":
                rows = [r for r in self.rows if r["track"] == a.get("track") and r["car"] == a.get("car") and r["purpose"] == a.get("purpose")
                        and r["skey"] == a.get("skey")]
                gone = tuple(a.get(k) for k in ("track", "car", "purpose", "skey"))
                kept = lambda k, q: next((r["sums"][q] for r in self.by.get(k, ()) if q in r["sums"]), ())
                heirs = {k: [{*kept(k, q), *kept(gone, q)} for q in ("own", "back")] for k, x in self.came.items() if x == gone}
                self.store.hide([r["id"] for r in rows])      # 적지 못하면 여기서 그만둔다: 화면에서만 빠지고 다음에 켤 때 되살아나지 않게
                for r in rows:
                    r["hidden"] = 1
                if self.tell:
                    self.tell.hide(rows)
                self.rebuild()
                if rows and not any(x["n"] for x in self.chains.get(gone[:3], ())) and self.drilled.pop(gone[:3], None):      # 지운 랩으로 정한 연습할 코너도 잊는다
                    self.put(self.store.set_pref, "drilled", {json.dumps(k): v for k, v in self.drilled.items()})
                if rows:
                    self.forget(lambda k, x: k[:2] == gone[:2] and self.made(k[2], x) == [*gone[2:]])
                for k, (own, back) in heirs.items():    # 지운 셋업에서 이어받은 것은 이제 그 앞의 셋업에서 이어받는다. 지운 셋업에서 직접 바꾼 항목과 되돌린 항목도 잊지 않는다
                    s, x = self.groups[k]["setup"], self.groups[self.came[k]]["setup"] if self.came[k] else self.groups[k]["setup"]
                    new = {q: [y for y in KEYS if y in ks and x[y] != s[y]] for q, ks in (("own", own), ("back", back))}
                    for r in self.by[k]:
                        r["sums"].update(new)
                        self.put(self.store.mark, r["id"], new)
            else:
                return dict(ok=False)
            self.ver += 1
            return dict(ok=True)
