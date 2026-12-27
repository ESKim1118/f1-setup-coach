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
from . import effect
from . import laps as L
from . import physics
from . import style
from .advise import (CHOSEN, CLEAR, EPS, FAR, FEEL, FEEL_GROUPS, GIVE, LABEL, LATE, LEVEL, MID, NEAR, OLD_FEEL, SCALE, SHORT, SMALL, STABLE, UNIT,
                     WEIGHT, Advisor, allow, apply_feel, chance, felt_metrics, judge, lapdiff, race_title, slackness, verdict)
from .const import KEYS, LIMIT, NAME, PARAMS, RACE_KEYS, SESSIONS, STEP, TC, TEAMS, TRACKS, TYRES, car_key, car_name, fmt, is_eq
from .model import CLEAN, IDX, METRICS, NOISE, Model, delta
from .rx import valid_port
from .store import Store
from .version import REPO, VERSION

# race: 레이스 주행도 받을지. auto_*: 추천 저울을 이 PC에서 달린 사람의 주행으로 정할지(끄면 bias_* 값을 쓴다)
DEFAULTS = dict(method="split", count=2, bias_quali=0.0, bias_race=0.0, auto_quali=True, auto_race=True, udp=0, race=False)
USUAL = dict(FW=(20, 50), on=(60, 100), off=(30, 100), FS=(20, 41), RS=(10, 41), FA=(1, 12), RA=(1, 20), FRH=(18, 27), RRH=(40, 47), BB=(54, 60),
             FT=(23, 29.5), RT=(20.5, 25))
AGE = .14                                               # 닳는 타이어를 한 랩 더 탈 때마다 느려지는 시간(초). 레이스 21번(40스틴트)의 평균. 새 타이어의 첫 여섯 랩도 비슷하다
LONG = 6                                                # 이보다 많은 항목이 다르면 한꺼번에 되돌리라고 하지 않는다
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


class Engine:
    def __init__(self, data_dir, res_dir):
        os.makedirs(data_dir, exist_ok=True)
        self.dir = data_dir
        self.lock = threading.RLock()
        self.store = Store(os.path.join(data_dir, "coach.db"))


        def load(n):
            """내 기록 폴더에 있으면 그것을, 없으면 프로그램에 든 것을 읽는다. 시작 셋업과 예전 기록은 배포판에 없다."""
            for d in (data_dir, res_dir):
                try:
                    with open(os.path.join(d, n), encoding="utf-8") as f:
                        return {int(k): v for k, v in json.load(f).items()}
                except OSError:
                    pass
            return {}
        self.official, self.starts, self.mybest = load("corners.json"), load("starts.json"), load("mybest.json")
        saved = self.store.prefs()
        self.prefs = {**DEFAULTS, **saved}
        for p in PURPOSE:                               # 1.1까지는 저울을 직접 정했다. 그때 옮겨 둔 값은 그대로 쓴다
            if "bias_" + p in saved and "auto_" + p not in saved:
                self.prefs["auto_" + p] = False
        self.leans = {}
        self.seen = self.prefs.pop("seen", None)        # 마지막으로 들어간 트랙(랩이 없어도 화면이 이전 트랙으로 돌아가지 않게)
        self.rec = L.Recorder(self.on_lap, self.on_setup)
        self.rows = [r for r in self.store.laps() if r["setup"] and all(k in r["setup"] for k in KEYS)]      # 셋업 항목이 빠진 랩은 쓰지 않는다
        self.store.rename_feels(OLD_FEEL)
        self.feels = self.store.feels()
        self.maps = {}
        self.rekey()
        for r in self.rows:                             # 예전 버전이 저장한 랩에 제동 거리를 채운다
            if "brk" not in r["sums"]:
                tr = self.store.trace(r["id"])
                r["sums"]["brk"] = A.braking(tr["v"], tr["br"]) if tr else None
                self.store.set_sums(r["id"], r["sums"])
            if "st" not in r["sums"]:                   # 예전 랩의 운전 습관
                r["sums"]["st"] = style.measure(self.store.trace(r["id"]))
                self.store.set_sums(r["id"], r["sums"])
            if "ends" not in r["sums"]:                 # 예전 랩의 첫 코너와 마지막 코너 시간
                tr, cm = self.store.trace(r["id"]), self.map_for(r["track"])
                r["sums"]["ends"] = int(bool(tr and cm))
                if tr and cm:
                    A.true_ends(r["corners"], tr["t"], cm, r["ms"], tr["step"])
                self.store.set_sums(r["id"], r["sums"], r["corners"])
            if "bk" not in r["sums"]:                   # 예전 랩의 코너별 브레이크 시작
                tr, cm = self.store.trace(r["id"]), self.map_for(r["track"])
                r["sums"]["bk"] = 1
                self.brakes(r["corners"], tr["br"] if tr else [], cm or [])
                self.store.set_sums(r["id"], r["sums"], r["corners"])
            if "cut" not in r["sums"]:                  # 예전 랩에서 앞 코너에 붙어 있는 코너의 미끄럼
                tr, r["sums"]["cut"] = self.store.trace(r["id"]), 1
                A.part_slips(r["corners"], tr, self.map_for(r["track"]), tr["step"] if tr else 5)
                self.store.set_sums(r["id"], r["sums"], r["corners"])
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
                if v[:-1] == self.stamp(r) and (not b or "to" in b) and not (v[-1] == "n" and r["track"] in self.roads):
                    if b:                               # 다른 셋업으로 달리게 하지 못했던 것은 켤 때 한 번 더 해 본다
                        b["to"] = {k: x for k, x in b["to"].items() if x}
                    self.phys[r["id"]], self.tail[r["id"]] = b, v[-1]
                else:
                    self.todo.append(r["id"])
        self.cache, self.causes, self.shapes, self.tc0 = {}, {}, {}, 0
        self.model, self.sizes = Model(), {}
        self.ver = 1
        self.live_key = None
        self.live_at = self.info_at = 0.0
        self.plans = {}
        self.rebuild()
        self.plans = self.store.plans()
        for r in (r for L_ in self.plans.values() for p in L_ for r in p.get("picks", [])):
            if not r.get("short"):                       # 1.0에서 저장한 추천에는 짧은 말이 없다
                r["short"] = "이전 값으로 되돌리기" if r.get("back") else SHORT.get(r.get("metric")) or r.get("why", "")
        for k, gs in self.chains.items():
            gs = [g for g in gs if g["n"]]
            if gs and k not in self.plans:
                self.remember(k, gs[-1]["setup"], self.advice(*k, gs[-1]["setup"]))
        if self.cars:
            sys.setswitchinterval(.0005)                 # 계산하는 동안에도 게임 신호를 제때 받는다. 기본값(5ms)이면 신호가 밀려 그때 달린 랩을 잃는다
            threading.Thread(target=self.work, daemon=True).start()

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
        for *_, a, b in self.tests:                     # 같은 조건의 랩끼리만 견주는 셋업은 그 랩들도
            for g in (a, b):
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
        """예전 버전은 시즌이 다른 이퀄 차를 하나로 묶었다. 랩의 차를 바로잡고, 그 셋업의 느낌·추천과 빼 둔 항목도 함께 옮긴다"""
        key, moved, L_ = lambda r: (r["track"], r["car"], r["purpose"], r["skey"]), {}, []
        for r in self.rows:
            if r["equal"] and r["team"] is not None and r["car"] != car_key(r["team"], True):
                k = key(r)
                moved[k] = r["car"] = car_key(r["team"], True)
                L_.append(r)
        if moved:
            self.store.move_marks(moved, {key(r) for r in self.rows})      # 랩보다 먼저 옮긴다: 중간에 꺼져도 다음에 켤 때 이어서 한다
            for r in L_:
                self.store.set_car(r["id"], r["car"])
            self.feels = self.store.feels()
            z, r = self.seen, self.rows[-1]
            if z and (z["car"], r["car"]) in {(k[1], c) for k, c in moved.items()}:      # 마지막으로 달린 차가 옮겨졌으면 화면도 그 차로 둔다
                z["car"] = r["car"]
                self.store.set_pref("seen", z)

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
                                                   self.sizes.get(g["car"], (1.0, effect.REL))) if L_ and c else None
        return self.effects[g["at"]]

    def gain(self, car, c):
        """계산한 미끄럼이 내 랩에서 나타나는 크기. 이퀄과 논이퀄은 따로 배운다"""
        k = is_eq(car), c.id
        if k not in self.gains:
            T = {}
            for r in reversed(self.rows):
                b, L_ = self.phys.get(r["id"]), T.setdefault((r["track"], r["tyre"], self.tc(r)), [])      # 타이어가 다르면 같은 트랙이어도 따로 배운다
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
        self.store.set_pref("seen", self.seen)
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
        self.maps[track] = cm
        self.store.set_track(track, length, cm)
        return cm

    @staticmethod
    def brakes(cs, br, cm):
        for c, b in zip(cs, A.brake_points(br, cm) if br else []):
            if c:
                c["bk"] = b

    def on_lap(self, s, lap, ms):
        i = s.info
        if s.team is None or i.get("track", -1) < 0 or i.get("spectating"):
            return
        if self.off(s):                                 # 레이스는 받지 않는다(교통·마모·기름이 퀄리 추천에 섞이지 않게)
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
        if self.map_for(i["track"]) is None and A.spun(g):      # 코너 지도는 처음 달린 랩으로 한 번만 만든다. 스핀한 랩으로 만들면 계속 틀리므로 다음 랩부터 받는다
            return
        cm = self.map_for(i["track"], n, g)
        tc = max(lap.tc, key=lap.tc.get) if lap.tc else None
        cs = A.corners(raw, cm, A.HELD if tc else A.SPIN)
        if i.get("gearbox") == 3:                       # 자동 변속이면 기어는 운전자가 고른 것이 아니다
            for c in cs:
                c and c.pop("gear", None)
        sums = A.summarize(raw, cs, cm)
        sums["brk"], sums["bp"] = A.braking(g["v"], g["br"]), lap.setup.get("bp")
        sums["hz"], sums["game"] = round(len(raw["d"]) / (ms / 1000)), s.game
        sums["tc"], sums["box"] = tc, i.get("gearbox")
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
        purpose = L.purpose(i, s.stat.get("fuel_laps"))
        if purpose == "race" and i["stype"] in (15, 16, 17) and lap.num == 1:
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
        trace["dirt"] = sorted({round(d / 5) for d, x in zip(raw["d"], raw["dirt"]) if x})      # 바퀴가 풀이나 자갈을 밟은 칸. 아직 쓰지 않는다
        sums["st"], sums["ends"] = style.measure(trace), 1
        A.true_ends(cs, trace["t"], cm, ms)
        self.brakes(cs, trace["br"], cm)
        sums["bk"] = sums["cut"] = 1
        row["id"] = self.store.add_lap(row, trace)
        row["hidden"] = 0
        self.rows.append(row)
        if row["id"] % 200 == 0:
            self.store.thin()
        self.rebuild()
        if self.counts(row):                            # 추천은 계산이 끝난 뒤에(0.3초쯤)
            self.todo.append(row["id"])
            self.fresh.add(row["id"])
            self.idle.clear()
            self.wake.set()
            self.ver += 1
        else:
            k = (row["track"], row["car"], purpose)
            self.remember(k, setup, self.advice(*k, setup))

    # ---- 묶음과 학습
    def group(self, key, rows, only=None):
        """같은 트랙·차·용도·셋업의 랩을 합친 결과. only: 이 조건(kit)으로 달린 랩만"""
        rows, at = [r for r in rows if only in (None, (r["tyre"], self.tc(r)))], key if only is None else (key, only)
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
                 agg=None, best_id=None, spread=None, tyre=None, tc=0)
        if ok:
            cm = self.map_for(key[0]) or []
            b = min(ok, key=lambda r: r["ms"])
            ks, al = ([(r["tyre"], self.tc(r)) for r in L_] for L_ in (ok, near))
            g["kits"] = {k: min(15, al.count(k)) for k in al}      # 요즘 랩이 모두 다른 타이어여도, 전에 같은 조건으로 달린 랩은 견줄 수 있다
            g["tyre"], g["tc"] = max(ks[::-1], key=ks.count)      # 가장 많이 달린 조건(kit). 같으면 나중에 달린 쪽
            g["best"], g["best_id"] = b["ms"] / 1000, b["id"]
            # 견줄 때는 기름(1kg에 0.03초)과 닳은 타이어의 몫을 뺀다. 퀄리의 기록(pace)은 달린 그대로
            age = lambda r: (r.get("age") or 0) if sum(r["wear"] or [0]) > .4 else 0      # 타임 트라이얼의 타이어는 닳지 않는다
            sec = lambda r: r["ms"] / 1000 - .03 * (r["fuel0"] or 0) - AGE * age(r)
            v = sorted(map(sec, ok) if race else (r["ms"] / 1000 for r in ok))
            g["pace"] = A.median(v) if race else sum(v[:2]) / len(v[:2])
            g["laps"] = [(r["ts"], sec(r), age(r)) for r in near if (r["tyre"], self.tc(r)) == kit(g)]      # 두 셋업을 견줄 때는 서로 가까이 달린 랩끼리(lapdiff)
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

    def fastest(self, gs):
        """가장 빨랐던 셋업. 마지막에 달린 셋업과 같은 조건으로 달린 랩만 본다"""
        k = kit(max(gs, key=lambda g: g["last"]))
        return min((self.only(g, k) for g in gs if k in g["kits"]), key=lambda g: g["pace"])

    def tc(self, r):
        """이 랩의 트랙션 컨트롤. 1.2까지의 랩에는 없으므로 그 뒤 처음 달린 다섯 랩에서 가장 자주 쓴 것과 같았다고 본다"""
        x = r["sums"].get("tc")
        return self.tc0 if x is None else x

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
        chains = {}
        for g in sorted(self.groups.values(), key=lambda g: g["first"]):
            chains.setdefault(g["key"][:3], []).append(g)
        self.chains = chains
        obs, self.tests, S = [], [], {}                # tests: 무엇을 바꿨더니 어떻게 됐는지(분석 자료용), S: 계산한 변화와 잰 변화
        for (t, car, p), gs in chains.items():
            gs = [g for g in gs if g["n"]]
            for a, b in zip(gs, gs[1:]):
                x, (a, b) = delta(a["setup"], b["setup"]), self.pair(a, b)
                if unlike(a, b) or not any(x):
                    continue
                sc = min(1.8, max(.6, ((1 / a["n"] + 1 / b["n"]) / (2 / 3)) ** .5))
                if min(a["n"], b["n"]) < 2:
                    sc *= 1.6                          # 한 랩끼리의 비교는 운전 차이가 훨씬 크게 섞인다
                many = 1 + .12 * max(0, sum(1 for v in x if v) - 3)      # 한꺼번에 많이 바꾸면 무엇 때문인지 알기 어렵다
                sc *= many
                if b["first"] - a["last"] > 86400 * 2:
                    sc *= 1.4                          # 며칠 지나면 운전도 달라진다
                dy = {k: b["m"][k] - a["m"][k] for k in METRICS if k in a["m"] and k in b["m"]}
                dy["lap"], e = lapdiff(a, b)
                miss, pair = self.missed(a, b, x, dy["lap"])
                dy.update(miss)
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

    def missed(self, a, b, x, dlap):
        """셋업 a → b(x칸)에서 (계산이 놓친 앞뒤 그립(로그)과 랩타임, {미끄럼 수치: (계산한 변화, 운전 차이를 뺀 잰 변화)}).

        그립과 미끄럼은 실제로 달린 속도로 계산하므로 운전 차이가 거의 빠진다"""
        u, v = self.effect(a), self.effect(b)
        if not u or not v:
            return {}, {}
        d = u.both(v, x)
        out, pair = dict(lapr=dlap - d["lap"]), {k: (d[k], y) for k, y in u.compare(v, x).items()}
        p, q = u.alike(v)
        if p and q:
            out.update(gF=q[0][0] - p[0][0], gR=q[0][1] - p[0][1])
        return out, pair

    def check(self, car):
        """계산이 실제와 맞았는지. 셋업을 바꿔서 잡음보다 크게 변한 미끄럼 수치(운전 차이를 뺀 것)의 (개수, 계산한 방향이 맞은 개수). 배운 보정은 빼고 본다"""
        n = hit = 0
        for _, c, _, x, _, a, b in self.tests:
            E, F = (self.effect(a), self.effect(b)) if c == car else (None, None)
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
            c = cause.split(self.same(g), rest, self.map_for(g["track"]) or [], self.adv(g["car"]).lev, WEIGHT[g["purpose"]],
                            self.timer(g["purpose"], self.same(g)), self.timer(g["purpose"]))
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

    def result(self, a, b, adv, purpose, bias=0.0):
        """앞 셋업(a) → 지금 셋업(b)의 결과. 계산이 있는 차는 잰 차이에서 운전 차이를 빼고, 계산한 변화도 함께 본다"""
        on = [sorted({k[i] or 0 for g in (a, b) for k in g["kits"]}) for i in (0, 1)]
        a, b = self.pair(a, b)
        if unlike(a, b):                                # 타이어나 트랙션 컨트롤이 다르면 달라진 것이 셋업 때문인지 알 수 없다. 좋아졌다고도 나빠졌다고도 하지 않는다
            return dict(verdict(a, b, adv, purpose, bias), clean=False, state="same", rows=[], j=0.0, car=0.0, n=(a["n"], b["n"]), apart=unlike(a, b))
        on = ", ".join(([TYRES.get(a["tyre"], "")] if len(on[0]) > 1 else []) + ([TC[a["tc"]]] if len(on[1]) > 1 else []))      # 여러 조건으로 달린 셋업이면 어느 랩끼리 견줬는지
        E, F, x = self.effect(a), self.effect(b), delta(a["setup"], b["setup"])
        c = E.compare(F, x) if E and F else None
        if E and F:                                     # 두 셋업에서 함께 잰 코너가 없는 수치는 견주지 않는다
            both = E.common(F)
            a, b = ({**g, "m": {k: y for k, y in g["m"].items() if k in both or k not in effect.WHERE}} for g in (a, b))
        v = dict(verdict(a, b, adv, purpose, bias, c), clean=bool(c), n=(a["n"], b["n"]), on=on)
        return judge(v, a, b, adv, purpose, bias, E, x, F, c) if E else v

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
            if v["state"] == "bad" and (v.get("p") or 0) <= .1 and not self.driver(t, g, v):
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
            return dict(track=s.info["track"], car=car_key(s.team, s.equal), purpose=L.purpose(s.info, s.stat.get("fuel_laps")), setup=su,
                        live=time.time() - self.live_at < 4, stype=s.info["stype"], length=s.info["length"], uid=str(s.uid))
        now = time.time()
        r, z = self.rows[-1] if self.rows else None, self.seen
        if s and s.info and s.info["track"] >= 0 and now - self.info_at < 900:
            # 새 트랙에 막 들어왔거나 관전 중이라 차·셋업 신호가 아직 없다. 이전 트랙의 추천을 보여 주지 않는다
            t = s.info["track"]
            car = car_key(s.team, s.equal) if s.team is not None or s.equal else r["car"] if r else "EQ"
            x = self.last_on(t, car)
            return dict(track=t, car=car, purpose="quali" if self.off(s) else L.purpose(s.info, s.stat.get("fuel_laps")), setup=x["setup"] if x else None,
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
        """지금 세션을 받지 않는가: 레이스이고, '레이스도 받기'가 꺼져 있을 때"""
        return not self.prefs.get("race") and L.purpose(s.info, s.stat.get("fuel_laps")) == "race"

    def lean(self, eq):
        """이 PC에서 달린 사람의 주행으로 정한 저울 자리와 그 까닭. 이퀄과 논이퀄은 따로 본다"""
        if eq not in self.leans:
            k = "lean_eq" if eq else "lean_ne"
            ln = self.leans[eq] = style.lean(self.kind(eq)[0], self.prefs.get(k), self.base)
            if ln["v"] != self.prefs.get(k):            # 쓰던 자리를 기억해 두고, 계산한 값이 뚜렷이 달라질 때만 옮긴다
                self.prefs[k] = ln["v"]
                self.store.set_pref(k, ln["v"])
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

    def pro_race(self, track, setup):
        """시작 셋업에 파크페르메 짝(role=parc)이 있으면 그 퀄리→레이스 차이를 지금 셋업에 적용"""
        S = {x["purpose"]: x["s"] for x in self.starts.get(track, []) if x.get("role") == "parc"}
        q, r = S.get("quali"), S.get("race")
        out = dict(setup)
        if q and r:
            for k in RACE_KEYS:
                out[k] = out[k] + r[k] - q[k]
        return tidy(out)

    def envelope(self, track, setup, car):
        """추천이 지나치게 멀리 가지 않게 하는 범위: 시작 셋업들의 범위, 없으면 흔히 쓰는 범위(리어 윙은 처음 고른 값 근처)"""
        c = self.spec(car)
        if not self.starts.get(track):
            L_ = [g for k, g in self.groups.items() if k[:2] == (track, car)]
            w = min(L_, key=lambda g: g["first"])["setup"]["RW"] if L_ else setup["RW"]
            env = {**USUAL, **(c.P.get("usual", {}) if c else {}), "RW": (w - 12, w + 12)}
            for g in L_:
                if "good" in self.feel_of(g["key"]):
                    env = {k: (min(a, g["setup"][k]), max(b, g["setup"][k])) for k, (a, b) in env.items()}
            return env
        S = [x["s"] for x in self.starts.get(track, [])] + [x["s"] for v in self.mybest.get(track, {}).values() for x in v]
        S += [g["setup"] for k, g in self.groups.items() if k[:2] == (track, car) and "good" in self.feel_of(k)]
        return {k: (min(s[k] for s in S), max(s[k] for s in S)) for k in KEYS} if S else None

    def reference(self, track, car, purpose, now):
        """비교할 최고 기록: 같은 차로 now와 같은 타이어, 같은 트랙션 컨트롤로 달린 기록 → 따로 넣어 둔 예전 기록(차 정보 없음)"""
        L_ = [g for k, g in self.groups.items() if k[:3] == (track, car, purpose) and g["n"] and k != now["key"]]
        if now["n"]:
            L_ = [self.only(g, kit(now)) for g in L_ if kit(now) in g["kits"]]
        a = min(L_, key=lambda g: g["pace"], default=None)
        d = (self.mybest.get(track, {}).get(purpose) or [None])[0]
        return a, d

    def advice(self, track, car, purpose, setup, bias=None, count=None):
        """추천의 핵심. 화면용 사전을 돌려준다."""
        adv = self.adv(car)
        lev, usual = adv.lev, bias is None
        parc = self.prefs["method"] == "parc"
        bias, old = (self.bias(purpose, car), self.past(purpose)) if usual else (bias, bias)      # old: 지난 변경을 따질 때
        count = int(count or self.prefs["count"])
        key = (track, car, purpose, skey(setup))
        other = "race" if purpose == "quali" else "quali"
        g, note = self.groups.get(key), []
        est = False
        if not g or not g["n"]:
            alt = self.groups.get((track, car, other, skey(setup)))
            if alt and alt["n"]:
                g, est = alt, True
                note.append(f"{PURPOSE[other]} 주행으로 계산했습니다.")
            elif purpose == "race":                     # 레이스 셋업이 퀄리 셋업에서 갈라진 경우
                near = [x for k, x in self.groups.items() if k[0] == track and k[1] == car and x["n"] and self.base_match(x["setup"], setup)]
                if near:
                    g, est = max(near, key=lambda x: x["last"]), True
                    note.append("같은 기본 셋업의 다른 주행으로 계산했습니다.")
        out = dict(state="wait", picks=[], note=note, n=g["n"] if g else 0, est=est, feels=sorted(self.feel_of(key)),
                   skips=sorted(self.store.skips(track, car)))
        prev, ver = None, None
        if g and g["n"] and not est:
            ch = [x for x in self.chains.get(key[:3], []) if x["n"] and x["first"] < g["first"]]
            prev, ver = self.prior(ch, g, adv, purpose, old)
        blind = False
        if not g or not g["n"]:
            ch = [x for x in self.chains.get(key[:3], []) if x["n"]]
            out["before"] = self.brief(ch[-1]) if ch else None
            if not self.feel_of(key) - {"good"}:
                return out
            # 아직 안 달린 셋업이라도 느낌을 고르면: 마지막 셋업의 측정값에 셋업 차이만큼의 예상 변화를 더해서 계산한다
            blind = out["est"] = est = True
            if ch:
                m0 = adv.after(self.model.car(car), ch[-1]["m"], delta(ch[-1]["setup"], setup), self.effect(ch[-1]), delta(setup, setup))[0]
                note.append("달리기 전 예상입니다. 달리면 더 정확해집니다.")
            else:
                m0 = {k: v[0] * .8 for k, v in lev.items()}
                note.append("달리기 전 예상입니다. 달리면 더 정확해집니다.")
            g = dict(key=key, setup=setup, n=0, m=m0, best=None, pace=None, spread=None)
        feels = self.feel_of(key) | (self.feel_of(g["key"]) if est else set())
        felt = felt_metrics(feels)
        m = apply_feel(g["m"] if blind else self.fair(g), feels, lev)
        ref, older = self.reference(track, car, purpose, g)
        gap, anchor, gname, real = 0.0, None, None, None
        h = g if blind else self.only(g, kit(g))
        if not blind and ref and ref["pace"] < h["pace"]:
            gap, anchor, gname = h["pace"] - ref["pace"], ref["setup"], "이 차 최고 기록"
            real, d = gap, lapdiff(ref, h)[0]
            # 운전 때문에 느린 만큼은 셋업으로 쫓지 않는다: 이어서 달린 랩끼리 견준 차이와, 코너마다 가장 빨랐던 통과끼리의 차이까지만
            gap = max(0.0, min(x for x in (gap, d or 0.0, self.pure(ref, h)) if x is not None))
        if not blind and older and purpose == "quali" and not (ref and ref["best"] <= older["t"]):
            # 예전 기록은 어떤 차였는지 모른다. 이 셋업으로 이미 더 빨리 지난 코너가 있으면 그 절반은 운전으로 본다
            dg = (g["best"] - older["t"] - .5 * (self.cause(g)["gain"] or 0)) * (1.0 if is_eq(car) else .6)
            if dg > gap:
                gap, anchor, gname = dg, tidy(older["s"]), "예전 최고 기록"
                real = g["best"] - older["t"]
        slack = slackness(m, lev)
        if "slow" in feels:
            gap, slack = max(gap, .35), max(slack, .5)
            if anchor is None and older:
                anchor = tidy(older["s"])
        gap = min(gap, .6)
        if feels == {"good"}:
            gap = 0.0
        ch = [x for x in self.chains.get(key[:3], []) if x["n"]]
        rules, back = self.worse(ch, adv, purpose, old, g["key"])
        base, revert = g, False
        if prev:
            ver["ref"], ver["met"] = self.numbers().get(prev["key"]), prev["last"] > g["first"]      # met: 이 셋업을 달린 뒤에 앞 셋업도 다시 달렸다
            if ver.get("apart"):
                note.append(f"앞 셋업과 {ver['apart']} 달라 견주지 않았습니다.")
            elif ver.get("on"):
                note.append(f"같은 조건({ver['on']})으로 달린 랩끼리 견줬습니다." + (" 이 셋업의 그런 랩이 1개라 덜 정확합니다." if ver["n"][1] < 2 else ""))
            if ver.get("luck") and ver["n"][1] >= 2 and (ver["dlap"] or 0) > 0:
                note.append(f"셋업 {ver['ref']}보다 느린 것은 운전 차이로 보입니다." if ver["p"] >= .5 else
                            f"셋업 {ver['ref']}보다 느리지만 운전 차이일 수도 있습니다.")
            if ver["state"] == "bad" and ver["n"][1] >= 2 and not feels and len(ver["changes"]) <= LONG:
                if self.driver(prev, g, ver):
                    if (ver["dlap"] or 0) >= .1:        # 랩타임은 거의 같은데 움직임이 나빠진 것이면 운전 이야기를 하지 않는다
                        note.append(f"셋업 {ver['ref']}보다 느린 것은 운전 차이로 보입니다.")
                else:
                    base, revert = prev, True
                    # 앞 셋업도 그 전보다 나빴으면 더 나았던 셋업까지 되돌린다
                    while base["key"] in back and sum(back[base["key"]]["setup"][k] != setup[k] for k in KEYS) <= LONG:
                        base = back[base["key"]]
        if not revert and not est:                      # 바꿨다가 더 나빠서 이 셋업으로 돌아왔으면 그렇게 적는다
            last = max((x for x in ch if x["key"] != g["key"] and g["first"] < x["last"] < g["last"]), key=lambda x: x["last"], default=None)
            if last and back.get(last["key"], {}).get("key") == g["key"]:
                v = self.prior([x for x in ch if x["first"] < last["first"]], last, adv, purpose, old)[1]
                L_ = [k for k in KEYS if last["setup"][k] != setup[k]]
                why = f"({', '.join(f'{NAME[k]} {fmt(k, last['setup'][k])}' for k in L_)})" if len(L_) <= 4 else ""
                note.append(f"셋업 {self.numbers().get(last['key'])}{why}보다 " + (f"{v['dlap']:.2f}초 빨라서" if (v["dlap"] or 0) >= .01 else "나아서") + " 돌아온 셋업입니다.")
        out["verdict"] = ver
        bm = apply_feel(self.fair(base), self.feel_of(base["key"]), lev) if revert else m
        bs = base["setup"] if revert else setup
        keys = RACE_KEYS if parc and purpose == "race" else KEYS
        race_m = race_E = None
        if parc and purpose == "quali":
            r = [x for k, x in self.groups.items() if k[:3] == (track, car, "race") and x["n"] and self.base_match(x["setup"], bs)]
            if r:
                r = max(r, key=lambda x: x["last"])
                race_m, race_E = {k: v for k, v in r["m"].items() if k not in CHOSEN}, self.effect(r)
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
        picks, held, second, costly, rest, grant = [], set(), None, None, None, {}
        st, lim, env = dict(setup=bs, m=bm, rm=race_m, done=done), self.limits(rules, bs), self.envelope(track, bs, car)
        out["tried"] = {k + "-+"[up]: v[0] for (k, up), v in lim.items() if v[0] is not None}      # 바꿨더니 더 나빴던 쪽: 이 값 너머로는 코너별 변경에서도 권하지 않는다

        def choose(aim, b, s, ks, n, lf, quali=False, ban=(), cont=None):
            # 퀄리 때만 쓰는 값은 레이스에서 빼므로 레이스 주행으로는 따지지 않는다. 앞에서 내준 랩타임은 이어서 센다
            return adv.pick(car, aim, s["setup"], s["m"], b, 0 if revert else gap, 0 if revert else slack, anchor, ks, skip | moved, n,
                            None if quali else s["rm"], lim, env, () if revert else felt, E, s["done"], None if quali else race_E, lf,
                            (s.get("lost", 0.0), 0.0 if quali else s.get("lost_r", 0.0)), ban, give(aim, b), cont)
        for aim, b, ks, n, part in plan:
            if two and part == "quali":                 # 정해 둔 개수는 항목 수로 센다. 다 썼으면 레이스 값을 바꾸는 항목의 퀄리 값만 더 본다
                free = count - len({p[0] for p, *_ in picks})
                ks = ks if free > 0 else [k for k in ks if any(p[0] == k for p, *_ in picks)]
                n = min(n, free if free > 0 else len(ks))
                if n <= 0:
                    break
            ban, lead = set(), picks[0][0][2] if picks else None      # lead: 레이스 값으로 처음 고른 것의 점수
            while True:
                got = choose(aim, b, st, ks, n, rest, part == "quali", ban)
                sec, cos, end, lf, hd = adv.second, adv.costly, adv.end, adv.left, adv.held
                # 레이스 기준으로 이어서 고르거나, 레이스 값으로 달린 뒤 같은 느낌을 또 골랐을 때 뽑힐 변경은 퀄리 때만 쓰는 값이 아니다
                # (레이스 쪽은 한 항목을 한 번에 옮기는 폭이 정해져 있어 덜 간 것일 뿐이다). 빼고 다시 고른다. 다음 주행 뒤에 레이스 기준으로 나온다
                nxt = dict(st, m=apply_feel(st["m"], feels, lev), lost=0.0, lost_r=0.0)
                more = {(p[0], p[1] > 0) for p in got if part == "quali" and p[0] not in keep
                        and any(t[1] * p[1] > 0 for s_, lf_, c_ in ((st, rest, lead), (nxt, None, None)) for t in choose("race", rb, s_, [p[0]], 1, lf_, cont=c_))}
                if not more:
                    break
                ban |= more
            second, costly = second or sec and (sec, st["setup"]), costly or cos and (cos, st["setup"], aim)
            picks += [(p, aim, b, part) for p in got]
            grant.update({(part, p[0]): x for p, x in zip(got, end["grants"])})
            st, rest, held = end, lf, held | hd
        if E and picks:                                 # 하나씩은 느려지지 않아도 모두 바꾼 것을 한꺼번에 계산하면 느릴 수 있다. 그러면 뒤에서부터 뺀다
            def lap(P):
                x = [0.0] * len(KEYS)
                for p, *_ in P:
                    x[IDX[p[0]]] += p[1]
                return E.move(done, x)["lap"] if any(x) else 0.0
            spent = lambda P: sum(max(0.0, x[0][3]["lap"]) for x in P if grant.get((x[3], x[0][0])))      # 하나씩 볼 때 안정을 위해 내주기로 한 랩타임
            R, Q = [x for x in picks if x[3] != "quali"], [x for x in picks if x[3] == "quali"]
            # 한꺼번에 계산한 값은 하나씩 계산한 값의 합과 조금 다르다. 그래서 내주기로 한 양이 아니라 내줘도 된다고 본 양과 견준다(느려지지 않는 것만 골랐으면 0)
            ok = lambda P: max([spent(P)] + [grant.get((x[3], x[0][0]), 0.0) for x in P])
            cap = give("race", rb) if two else give(purpose, bias)          # 추천 하나에서 내줄 수 있는 양을 넘지 않는다
            while R and lap(R) > max(EPS, min(ok(R), cap) + NEAR):
                R.pop()
            r0 = max(0.0, lap(R))                       # 퀄리 셋업은 레이스 기준에서 내준 것까지 합쳐서 본다
            while Q and lap(R + Q) > lap(R) and r0 + lap(R + Q) - lap(R) > max(EPS, min(r0 + ok(Q), give("quali", bias)) + NEAR):
                Q.pop()
            picks = R + Q
        if felt and not picks and plan:
            # 저속 탈출은 가속을 10% 덜 할 때가 뒤 윙을 15 올릴 때보다 두세 배 더 줄었다
            show = lambda k, n, d, s0: f"{NAME[k]} {fmt(k, s0[k])}→{fmt(k, round(s0[k] + n * STEP[k], 1))}"
            if held:
                note.append(f"줄일 수 있는 변경({', '.join(NAME[k] for k in KEYS if k in held)})은 지난번에 바꿨을 때 더 나빠져서 다시 권하지 않습니다.")
            elif costly:                                # 줄일 수는 있지만 계산상 랩타임을 잃는다
                (k, n, d, s, _), s0, aim_c = costly
                q = min((q for q in felt if q in d), key=lambda q: d[q] / max(1e-6, s[q]))
                note.append("랩타임을 거의 잃지 않고는 줄이지 못합니다." + (f" 그나마 나은 것: {show(k, n, d, s0)} ({LABEL[q]} {d[q]:+.2f}{UNIT[q]}, 랩타임 {d['lap']:+.2f}초)"
                            + (f" 설정에서 {PURPOSE[aim_c]} 성향을 안정 쪽으로 옮기면 권합니다." if d["lap"] <= GIVE and q in STABLE else "") if d[q] <= -SMALL.get(q, 0) else ""))
            else:
                note.append("계산으로는 셋업을 바꿔도 거의 줄지 않습니다." + (" 가속을 조금 늦추는 쪽이 더 효과가 있습니다." if "rear_slow" in feels else "")
                            if E and not second else "고른 문제를 고치면 다른 쪽이 더 나빠져 권하지 않습니다.")
            if E and second and not (costly and not held):      # 무엇을 얼마에 바꾸는 일인지는 알려 준다
                (k, n, d, s, _), s0 = second
                q = min((q for q in felt if q in d), key=lambda q: d[q] / max(1e-6, s[q]))
                if q in SCALE and d[q] <= -SMALL[q]:
                    note.append(f"그나마 나은 것: {show(k, n, d, s0)} ({LABEL[q]} {d[q]:+.2f}{UNIT[q]}, 랩타임 {d['lap']:+.2f}초)")
        elif not (picks or revert or feels) and held:
            note.append(f"더 나을 것 같은 변경({', '.join(NAME[k] for k in KEYS if k in held)})은 지난번에 바꿨을 때 더 나빠져서 다시 권하지 않습니다.")
        faint = {q for q in felt if E and q in SMALL and sum(p[3].get(q, 0.0) for p, *_ in picks) > -SMALL[q]}      # 모두 바꿔도 줄어드는지 알 수 없는 문제
        if felt and picks:
            miss = [FEEL[f][0] for f in sorted(feels) if FEEL[f][1] and set(FEEL[f][1]) & set(bm) and not set(FEEL[f][1]) - rest - faint]
            if miss:
                note.append(f"이번에 못 넣은 것: {', '.join(miss)}")
        if {"rear_slow", "rear_mid"} & set(feels) and g.get("ids") and self.by_hand(self.by_id[g["ids"][-1]]):
            note.append("트랙션 컨트롤 없이 시속 130km 코너에서 시험했을 때, 한 단 높은 기어로 가속하면 셋업을 바꿀 때보다 덜 미끄러졌습니다.")
        rows, cur, mm, tgt, tgt_race = [], dict(bs), dict(bm), dict(bs), None
        for p, aim, b, part in picks:
            if part == "quali" and tgt_race is None:
                tgt_race = dict(tgt)
            e = adv.explain(car, aim, cur, mm, p, b, slack, gap, anchor, real, felt - faint, E)
            if part:
                e["part"] = part
            e["conf"], e["conf_why"] = self.sure(e, E, g["n"], blind)
            tgt[p[0]] = round(tgt[p[0]] + p[1] * STEP[p[0]], 1)
            for q, dv in p[3].items():
                if q in mm:
                    mm[q] += dv
            cur = dict(tgt)
            if E and e["metric"] == "lap":              # 어느 코너에서 빨라지는지(많이 빨라지는 곳부터)
                x = [float(p[1] * (k == p[0])) for k in KEYS]
                e["at"] = [c["n"] for c in sorted(E.corners(x), key=lambda c: c["t"]) if c["t"] < -.008][:3]
            elif E and e["metric"] in E.at:             # 실제로 줄어드는 코너. 문제가 있던 코너라도 거기서는 거의 안 줄면 적지 않는다
                L_ = E.where(e["metric"], [float(p[1] * (k == p[0])) for k in KEYS])
                e["at"] = [n for y, n in L_ if y <= min(-SMALL[e["metric"]], .5 * L_[0][0])][:3]
            else:
                e["at"] = [] if blind else [x["n"] for x in self.cause(base)["setup"] if e["metric"] in x["keys"]]
            rows.append(e)
        if revert:
            back = [dict(k=k, name=NAME[k], frm=fmt(k, setup[k]), to=fmt(k, bs[k]), why="바꾼 뒤 더 나빠져서 이전 값으로 되돌립니다.", short="이전 값으로 되돌리기", src="방금 결과", eff=[], back=True)
                    for k in KEYS if setup[k] != bs[k] and (tgt[k] == bs[k])]
            for e in rows:
                e["frm"] = fmt(e["k"], setup[e["k"]])
            rows = back + [e for e in rows if e["frm"] != e["to"]]
        c = None if est or revert or feels or gap > .1 or not usual else self.cause(g)
        faster = -sum(e.get("lap", 0) for e in rows)
        if c and not c["need"] and c["drive"] and not c["setup"] and faster < .03:      # 셋업 문제가 안 보이고 운전에서 잃는 시간만 있으면 셋업을 바꾸게 하지 않는다
            rows, tgt, tgt_race, out["hold"] = [], dict(setup), None, True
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
            out["lap"] = dict(d=round(E.move(done, x)["lap"], 3), sd=round(E.sd(x)["lap"], 3))
            if two and tgt != tgt_race:                 # 퀄리 때만 바꾸는 값이 레이스 셋업보다 얼마나 빠른지
                xq = delta(tgt_race, tgt)
                out["qlap"] = dict(d=round(E.move([a + b for a, b in zip(done, x)], xq)["lap"], 3), sd=round(E.sd(xq)["lap"], 3))
            if usual:                                   # 다 바꾸면 코너마다 어떻게 달라지는지
                out["spots"] = [dict(n=c["n"], t=round(c["t"], 3), **{k: round(c[k], 2) for k in effect.SLIP}) for c in E.corners(delta(bs, tgt), done)]
            if usual and len(rows) > 1 and not any(done):      # 권하는 셋업 그대로도 계산해 둔다
                self.goals[src["key"]] = [tidy(tgt)] + ([tidy(tgt_race)] if two else [])
                self.queue([src["key"]])
        out.update(state="good" if liked else "revert" if revert else "go" if rows else "ok", picks=rows, target=tidy(tgt), slack=round(slack, 2),
                   gap=round(gap, 3), real=round(real, 3) if real is not None else None, gapname=gname, feels=sorted(feels), skips=sorted(skip))
        if not blind and g["n"] < (2 if purpose == "quali" else 3):
            note.append(f"랩이 {g['n']}개라 아직 덜 정확합니다.")
        if g["spread"] and g["spread"] > g["best"] * .008:
            note.append("랩마다 차이가 커서 덜 정확합니다.")
        if parc and purpose == "race" and not rows:
            left = [x["name"] for x in adv.symptoms(bm, None, [], purpose, bias, felt) if x["sev"] > .3][:2]
            note.append(f"남은 문제({', '.join(left)})는 레이스 때 못 고칩니다. 위에서 '퀄리'를 눌러 보세요."
                        if left else "레이스 때 바꿀 값은 지금이 좋습니다.")
        return out

    @staticmethod
    def sure(e, E, n, blind):
        """추천 하나를 얼마나 믿을 만한지: 2 높음, 1 보통, 0 낮음과 그 이유"""
        lv = 2 if e["p"] >= .85 else 1 if e["p"] >= .7 else 0
        if E:
            if blind:
                return min(lv, 1), "아직 안 달린 셋업이라 계산으로만 본 값입니다."
            if n < 2:
                return min(lv, 1), "한 랩으로 계산했습니다. 더 달리면 정확해집니다."
            if e["k"] in ("FRH", "RRH") and lv == 2:        # 프로 셋업과 실제 랩타임으로 확인한 다른 항목보다 근거가 적다
                return 1, "차고의 효과는 실제 랩타임으로 덜 확인했습니다."
            return lv, ("시험 주행에서 잰 차의 숫자로 내 랩을 다시 달려 본 결과입니다.", "방향은 맞을 가능성이 크지만 효과가 작습니다.",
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

    def remember(self, key, setup, a, ts=None):
        """이 셋업에서 한 추천을 남긴다. ts: 따라 하는 중에 다시 계산한 것이면 처음 권한 때(권하는 셋업이 그대로일 때만 쓴다)"""
        sk, L_ = skey(setup), self.plans.get(tuple(key), [])
        old = next((x for x in L_ if x["skey"] == sk), None)
        if a.get("state") == "ok" and old:              # 랩이 늘거나 계산이 나아져 이제 권할 것이 없으면 이 셋업의 지난 추천은 거둔다
            L_.remove(old)
            self.store.drop_plan(key, sk)
        if a.get("state") not in ("go", "revert") or not a["picks"]:
            return
        L_ = self.plans.setdefault(tuple(key), L_)
        g = self.groups.get((*key, sk))
        p = dict(ts=time.time(), skey=sk, setup=setup, state=a["state"], picks=a["picks"], n=a["n"], best=g["best"] if g else None, ver=VERSION)
        p["asked"] = self.asked(a)
        if "racev" in a:                                # 파크페르메: 퀄리 때만 쓰는 값과 그 항목의 레이스 값을 함께 기억한다
            p.update(racev=a["racev"], racek=a["racek"], target=a["target"])
            if ts and old and old.get("target") == a["target"]:      # 레이스와 퀄리의 구분만 달라졌다: 그사이에 달린 레이스가 이 추천보다 나중이다
                p["ts"] = ts
        if old is L_[0] if L_ else False:
            if old["n"] == p["n"] and [(r["k"], r["to"]) for r in old["picks"]] == [(r["k"], r["to"]) for r in p["picks"]] and all(old.get(q) == p.get(q) for q in ("racev", "racek")):
                if old.get("ver") != VERSION or old.get("asked") != p["asked"]:
                    old.update(picks=p["picks"], ver=VERSION, asked=p["asked"])
                    self.store.set_plan(key, old)
                return
        if old:
            L_.remove(old)
        L_.insert(0, p)
        del L_[60:]
        self.store.set_plan(key, p)

    def asked(self, a):
        """추천을 바꾸는 것 가운데 사람이 고른 것: 느낌, 뺀 항목, 설정"""
        return [sorted(a["feels"]), sorted(a["skips"]), {k: self.prefs.get(k) for k in ("method", "count", "auto_quali", "auto_race", "bias_quali", "bias_race")}]

    def plan_view(self, p, setup, also=()):
        """추천 하나와 지금 차의 값. also: 추천에 있던 것으로 볼 (항목, 값)들. 기억해 둔 레이스 값으로 바꾼 것도 추천에 없던 변경이 아니다"""
        rows, q = [], {r["k"] for r in p["picks"] if r.get("part") == "quali"}
        known = {(k, fmt(k, v[1])) for m in (p.get("racek"), p.get("racev")) for k, v in (m or {}).items()} | set(also)
        for r in p["picks"]:
            now = fmt(r["k"], setup[r["k"]])
            later = r.get("part") == "race" and r["k"] in q      # 레이스 때 쓸 값. 지금은 같은 항목의 퀄리 값으로 맞춘다
            rows.append(dict(r, now=None if later else now, done=not later and now == r["to"], later=later))
        other = [dict(name=NAME[k], frm=fmt(k, p["setup"][k]), now=fmt(k, setup[k])) for k in KEYS
                 if setup[k] != p["setup"][k] and k not in {r["k"] for r in p["picks"]} and (k, fmt(k, setup[k])) not in known]
        return dict(skey=p["skey"], ts=p["ts"], best=p["best"], rows=rows, done=sum(r["done"] for r in rows), need=sum(not r["later"] for r in rows), other=other,
                    same=len(other) <= 2)

    def follow(self, key, setup):
        """추천을 보고 값을 바꾸는 중이면(아직 안 달림) 그 추천을 진행 상황과 함께 계속 보여 준다."""
        L_, sk = self.plans.get(key), skey(setup)
        if not L_ or L_[0]["skey"] == sk or self.feel_of((*key, sk)):
            return None
        if any((self.groups.get((key[0], key[1], p, sk)) or {}).get("n") for p in ("quali", "race")):
            return None
        # 레이스 화면은 퀄리 주행으로도 계산하므로, 그 뒤에 다른 셋업으로 퀄리를 달렸으면 그 추천도 지난 것이다
        p, ch = L_[0], [x for q in {key[2], "quali"} for x in self.chains.get((key[0], key[1], q), []) if x["n"]]
        last = max(ch, key=lambda x: x["last"], default=None)
        kept = self.race_values(key[0], key[1], setup) if self.prefs.get("method") == "parc" else {}
        also = {(k, fmt(k, setup[k])) for k in kept}    # 지난번에 퀄리 때만 쓰기로 한 값을 다시 올린 것과, 레이스 화면이면 지금 따라 하고 있는 퀄리 화면의 추천에 있는 값
        for x in self.plans.get((key[0], key[1], "quali"), [])[:1] if key[2] == "race" else ():
            on = {k: {fmt(k, v) for v in (x["setup"][k], x["target"][k], (x.get("racev") or {}).get(k, (0, x["target"][k]))[1])} for k in KEYS} if x.get("target") else {}
            to = {r["k"]: r["to"] for r in p["picks"]}      # 이 레이스 추천을 받은 셋업이나 권한 셋업이 그 퀄리 추천을 따라 가는 길에 있을 때만
            if on and all({fmt(k, p["setup"][k]), to.get(k)} & on[k] for k in KEYS) and self.plan_view(x, setup)["same"]:
                also |= {(k, fmt(k, v)) for m in (x["target"], {k: v[1] for k, v in (x.get("racev") or {}).items()}) for k, v in m.items()}
        if last and last["skey"] != p["skey"] and last["last"] > p["ts"] or not self.plan_view(p, setup, also)["same"]:
            return None
        a, old = self.advice(*key, p["setup"]), self.plan_view(p, setup, also)      # 느낌이나 빼기를 누르면 바로 반영되게 다시 계산한다
        if a["state"] != "calc" and p.get("asked") == self.asked(a) and 0 < old["need"] == old["done"] and not old["other"] \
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
        return dict(state="plan", base=a["state"], picks=[], note=a["note"], n=a["n"], est=False, feels=a["feels"], skips=a["skips"], raceBack=back,
                    **{k: a[k] for k in ("lap", "qlap", "raceBy", "spots", "tried", "two", "target", "raceTarget") if k in a and (a["picks"] or k not in ("target", "raceTarget"))},      # 권할 것이 없으면 전체 셋업은 바꾸기 전의 것이라 주지 않는다
                    plan=self.plan_view(p if a["state"] == "calc" else dict(p, picks=a["picks"]), setup, also))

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

    def rate_note(self):
        """게임이 신호를 드문드문 보내는 동안 알린다. 달리기 전의 추천은 그래도 같고, 셋업을 바꾼 뒤에 잰 결과가 거칠다"""
        hz = self.rec.hz if time.time() - self.live_at < 900 else 0
        return [f"게임의 UDP Send Rate를 60Hz로 올리면 셋업을 바꾼 결과를 더 정확히 잽니다(지금 {hz}Hz)."] if 0 < hz < 30 else []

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

    def state(self, purpose=None):
        with self.lock:
            c = self.current()
            o = dict(ver=self.ver, prefs=self.prefs, params=[dict(k=p[0], name=p[1], en=p[2], step=p[5], race=p[0] in RACE_KEYS) for p in PARAMS],
                     pro=bool(self.starts), feels=[dict(name=g, items=[dict(k=k, name=n) for k, n, _ in L]) for g, L in FEEL_GROUPS], total=len(self.rows))
            o["scale"] = self.scale(is_eq(c["car"]) if c else is_eq(self.rows[-1]["car"]) if self.rows else True)
            if not c:
                return o
            p = purpose if purpose in ("quali", "race") and self.prefs.get("race") else c["purpose"]
            if not self.prefs.get("race"):
                p = "quali"
            track, car, setup = c["track"], c["car"], c["setup"]
            sk = skey(setup) if setup else ""
            o["view"] = dict(track=track, trackName=TRACKS.get(track, f"트랙 {track}"), car=car, carName=car_name(car), purpose=p, purposeName=PURPOSE[p],
                             auto=c["purpose"], stype=SESSIONS.get(c["stype"], ""), live=c["live"], off=bool(c.get("off")), setup=setup, skey=sk,
                             fuel=(self.rec.s.setup or {}).get("fuel") if self.rec.s and c["live"] else None)
            if self.rec.s and c["live"]:
                lv = self.rec.live
                o["live"] = dict(lv, pct=max(0, min(1, lv.get("ld", 0) / c["length"])) if c["length"] else 0)
            key = (track, car, p)
            if len(self.rows) and not any(r["track"] == track and not r["hidden"] for r in self.rows):
                o["view"]["fresh"] = True               # 이 트랙은 처음: 추천을 새로 시작한다
            if not setup:
                o["advice"] = dict(state="wait", picks=[], note=[], n=0, est=False, feels=[], skips=[])
                return o
            a = self.follow(key, setup) or self.advice(track, car, p, setup)
            tried = a.pop("tried", None)
            self.remember(key, setup, a)
            o["advice"] = a
            L_ = self.plans.get(key, [])
            if a["state"] == "wait":                    # 전혀 다른 셋업을 불러왔을 때도 지난 추천을 같이 보여 준다
                q = L_ or self.plans.get((track, car, "race" if p == "quali" else "quali"), [])
                if q:
                    a["plan"] = dict(self.plan_view(q[0], setup), purpose=PURPOSE[p if L_ else "race" if p == "quali" else "quali"])
                a["top"], a["ahead"] = self.top(track, car, p, setup), self.ahead(track, car, p, setup)
                if self.prefs.get("method") == "parc":      # 이 셋업의 깨끗한 랩이 아직 없어도 퀄리 때만 쓰는 값이 차에 있으면 알려 준다
                    a["raceBack"] = self.back_rows(setup, self.race_values(track, car, setup))
            elif a["state"] == "plan" and a["plan"]["other"]:      # 추천에 없던 것까지 바꾸면 추천의 예상은 맞지 않는다
                a["ahead"] = self.ahead(track, car, p, setup)
            a["note"] = a["note"] + self.brake_note(a.get("feels", []), setup) + self.rate_note()
            shown = {a["plan"]["skey"]} if a.get("plan") else {sk}
            if a["state"] == "plan":                    # 바꾸는 중에는 방금 탄 셋업의 상태를 보여 준다
                sk = a["plan"]["skey"]
            o["past"] = [dict(ts=x["ts"], best=x["best"], n=x["n"], picks=[dict(name=r["name"], frm=r["frm"], to=r["to"]) for r in x["picks"]])
                         for x in L_ if x["skey"] not in shown][:5]
            g = self.groups.get((track, car, p, sk))
            if (not g or not g["n"]) and a.get("est"):
                g = self.groups.get((track, car, "race" if p == "quali" else "quali", sk)) or g
            a["note"] += self.game_note(g) if g else []
            rows = [r for r in self.rows if not r["hidden"] and r["track"] == track and r["car"] == car and r["skey"] == sk][-14:]
            best = min((r["ms"] for r in rows if r["clean"]), default=None)
            o["laps"] = [dict(id=r["id"], num=r["num"], ms=r["ms"], clean=r["clean"], why=r["why"], tyre=TYRES.get(r["tyre"], ""), age=r["age"],
                              d=round((r["ms"] - best) / 1000, 3) if best else None, purpose=PURPOSE[r["purpose"]]) for r in reversed(rows)]
            if g and g["n"]:
                o["symptoms"], o["cause"] = self.symptoms(g, p), dict(self.cause(g), gears=self.gears(g))
                E = self.effect(g)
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
                        if main(x["picks"]) and {r["k"]: r["to"] for r in main(x["picks"])} not in now:
                            alts.append(dict(name=nm, lap=(x.get("lap") or {}).get("d"), picks=[dict(name=r["name"], frm=r["frm"], to=r["to"]) for r in main(x["picks"])]))
                o["alts"] = alts
            race = self.pro_race(track, setup)
            if c["purpose"] == "quali" and self.starts.get(track) and self.prefs["method"] != "parc":      # 파크페르메에서는 추천이 레이스 값과 퀄리 값을 따로 준다
                o["race"] = dict(title=race_title(setup, race), rows=[dict(name=NAME[k], frm=fmt(k, setup[k]), to=fmt(k, race[k])) for k in KEYS if race[k] != setup[k]])
            return o

    @staticmethod
    def beside(y, rows):
        """코너 하나만 볼 때의 변경(y)을 추천(rows)과 견준 것. -1: 반대로 간다, 1: 추천이 이미 그 항목을 같은 쪽으로 더 많이 바꾼다(따로 말할 것이 없다), 0: 그 밖.
        레이스 때 쓸 값과 퀄리 때만 쓸 값이 함께 있으면 둘 다 지금 값과 견준다"""
        R = [r for r in rows if r["k"] == y.get("k")]
        v = [(float(r["to"]) - float(R[0]["frm"])) / (float(y["to"]) - float(y["frm"])) for r in R]
        return 0 if not v else -1 if min(v) < 0 else int(min(v) > 1.001)

    def cures(self, g, E, keys, tried={}):
        """셋업 문제가 있는 코너마다, 그 코너만 볼 때 가장 잘 듣는 변경 하나와 랩타임 변화. 느려지지 않는 것이 먼저고, 없으면 조금(MID까지) 느려지는 것까지 본다.
        눈에 띄게 줄이는 것이 없으면 이름 없이 준다(slow: 랩타임을 더 잃으면 줄일 수 있다). 지금 바꿀 수 없거나(파크페르메), 뺐거나, 바꿨더니 더 나빴던 쪽(tried)만
        들으면 아무 말도 하지 않는다.
        휠스핀과 바퀴 잠김은 코너별 계산이 없어서 넣지 않는다"""
        out, moves, S0, at = {}, [], g["setup"], {c["n"]: i for i, c in enumerate(self.map_for(g["track"]) or [])}
        for k in KEYS:
            for n in FAR[k]:
                if LIMIT[k][0] <= S0[k] + n * STEP[k] <= LIMIT[k][1] and not (k == "FRH" and n < 0 and not E.sure):
                    x = [float(n * (z == k)) for z in KEYS]
                    far = tried.get(k + "-+"[n > 0])
                    moves.append((k, n, E.vector(x), E.delta(x)["lap"], k in keys and (far is None or (S0[k] + n * STEP[k] - far) * n <= 0)))
        for y in self.cause(g)["setup"]:
            say, hush = None, False
            for q in (q for q in y["keys"] if q in effect.WHERE):      # 한 코너에 문제가 여럿이면 줄일 수 있는 첫 번째 것
                i, f, best, no = effect.W * at[y["n"]] + effect.WHERE[q][0], effect.SLIP[effect.WHERE[q][0]], None, set()
                for k, n, v, lap, free in moves:
                    v = round(v[i], 2)      # 화면의 "추천대로면"과 같은 자리에서 반올림해야 두 줄이 어긋나지 않는다
                    if v <= -.1 and (not free or lap > MID + NEAR):
                        no.add(lap > MID + NEAR)
                    elif v <= -.1 and (not best or (lap > EPS, v) < best[0]):
                        best = (lap > EPS, v), k, n, lap
                if best:
                    (_, v), k, n, lap = best
                    say, hush = dict(f=f, slow=False, d=v, lap=round(lap, 3), k=k, name=NAME[k], frm=fmt(k, S0[k]), to=fmt(k, round(S0[k] + n * STEP[k], 1))), False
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
        rows = [dict(name=LABEL[q], d=round(d[q], 2), unit=UNIT[q], good=d[q] < 0) for q in effect.WHERE if q in d and abs(d[q]) >= .1 and chance(abs(d[q]), s[q]) >= CLEAR]
        return dict(ref=self.numbers()[g["key"]], rows=sorted(rows, key=lambda r: (not r["good"], -abs(r["d"]))), lap=dict(d=round(d["lap"], 3), sd=round(s["lap"], 3)))

    def top(self, track, car, p, setup):
        """이 트랙에서 같은 차로 가장 빨랐던 셋업과, 지금 셋업에서 다른 항목. 같은 용도로 달린 것이 없으면 다른 용도에서 찾는다"""
        for q in (p, "race" if p == "quali" else "quali"):
            g = min((g for g in self.chains.get((track, car, q), []) if g["n"] and g["best"]), key=lambda g: g["best"], default=None)
            if g:
                return dict(num=self.numbers()[g["key"]], best=g["best"], ts=g["last"], purpose=PURPOSE[q],
                            rows=[dict(name=NAME[k], frm=fmt(k, setup[k]), to=fmt(k, g["setup"][k])) for k in KEYS if fmt(k, setup[k]) != fmt(k, g["setup"][k])])

    def shape(self, track):
        """트랙 지도: 10m마다의 자리(x, z)와 코너가 있는 자리. 자리가 저장된 가장 빠른 랩으로 그린다. 한 번 만들면 끌 때까지 쓴다"""
        with self.lock:
            if track not in self.shapes:
                cm = self.map_for(track)
                for r in sorted((r for r in self.rows if r["track"] == track and r["clean"]), key=lambda r: r["ms"])[:8] if cm else ():
                    t = self.store.trace(r["id"])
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
        """셋업 번호: 같은 트랙·차·용도에서 처음 쓴 순서"""
        return {g["key"]: i for gs in self.chains.values() for i, g in enumerate(gs, 1)}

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
            brake = [A.brake_points(t["br"], cm, t["step"]) if t else [None] * len(cm) for t in (self.store.trace(r["id"]) if r else None for r in (me, rr))]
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
            return dict(track=me["track"], trackName=TRACKS.get(me["track"], f"트랙 {me['track']}"), rows=out, a=side(me), b=side(rr) if rr else None, how=how, lap=lap, ref=ref,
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
            for key, gs in self.chains.items():
                if track is not None and key[0] != track or car is not None and key[1] != car:
                    continue
                adv = self.adv(key[1])
                rec = {x["skey"]: x for x in self.plans.get(key, [])}
                g = max((g for g in gs if g["n"]), key=lambda g: g["last"], default=None)
                x = rec.get(g["skey"]) if g else None
                if x and x.get("ver") != VERSION:
                    self.remember(key, g["setup"], self.advice(*key, g["setup"]))      # 옛 버전이 마지막 셋업에 남긴 추천은 지금 계산으로 바꾼다
                    rec = {x["skey"]: x for x in self.plans.get(key, [])}
                for i, g in enumerate(gs):
                    b = self.brief(g)
                    nx = gs[i + 1]["setup"] if i + 1 < len(gs) else None
                    a, v = self.prior([x for x in gs[:i] if x["n"]], g, adv, key[2], self.past(key[2])) if g["n"] else (None, None)
                    if a:
                        b["verdict"] = dict(state=v["state"], dlap=v["dlap"], changes=v["changes"], clean=v["clean"], rows=[r for r in v["rows"] if r["a"] is not None], ref=num[a["key"]], n=v["n"], apart=v.get("apart", ""), on=v.get("on", ""))
                    if g["n"]:
                        b["sym"], b["cause"] = [x for x in self.symptoms(g, key[2]) if x["sev"] > 0], {k: v for k, v in self.cause(g).items() if k != "spots"}
                    b["num"] = num[g["key"]]
                    b["laps"] = [self.lap_view(r, best.get(key), sec.get(key)) for r in reversed(laps.get(g["key"], []))]
                    x = rec.get(g["skey"])
                    b["picks"] = [dict(k=r["k"], name=r["name"], frm=r["frm"], to=r["to"], short=r.get("short") or r.get("why"), part=r.get("part"),
                                       done=nx and fmt(r["k"], nx[r["k"]]) == r["to"]) for r in x["picks"]] if x else []
                    out.append(b)
            out.sort(key=lambda b: -b["ts"])
            return dict(rows=out, maps=sorted((dict(m, sets=len(m["sets"])) for m in maps.values()), key=lambda m: -m["ts"]))

    def offsets(self, car, purpose):
        """이 차에서 내가 빨랐던 셋업이 시작 셋업과 평균 얼마나 다른지"""
        D = []
        for (t, c, p), gs in self.chains.items():
            if c != car or p != purpose:
                continue
            ok = [g for g in gs if g["n"] >= 2]
            st = next((x["s"] for x in self.starts.get(t, []) if x.get("role") == "base" and x["purpose"] == p), None)
            if not ok or not st:
                continue
            good = [g for g in ok if "good" in self.feel_of(g["key"])]
            b = good[-1] if good else self.fastest(ok)
            D.append(delta(st, b["setup"]))
        n = len(D)
        return n, {k: sum(d[IDX[k]] for d in D) / n * n / (n + 1.5) for k in KEYS} if n else {}

    def start_setups(self, track, car, purpose):
        with self.lock:
            out = []
            gs = [g for k, g in self.groups.items() if k[0] == track and k[1] == car and k[2] == purpose and g["n"]]
            if gs:
                g = self.fastest(gs)
                out.append(dict(name="이 차로 가장 빨랐던 셋업", note=f"{sum(kit(g) in x['kits'] for x in gs)}개 셋업 중 최고 {clock(g['best'])}, {g['n']}랩", s=g["setup"], tag="내 기록"))
                good = [g for g in gs if "good" in self.feel_of(g["key"])]
                if good:
                    out.append(dict(name="'좋음'을 누른 셋업", note=f"최고 {clock(good[-1]['best'])}", s=good[-1]["setup"], tag="내 기록"))
            lst = self.starts.get(track, [])
            n, off = self.offsets(car, purpose)
            my, myname = next(((x["s"], x["name"]) for x in lst if x.get("role") == "base" and x["purpose"] == purpose), (None, ""))
            if my and n >= 2 and not gs:
                s = tidy({k: my[k] + off[k] * STEP[k] for k in KEYS}, True)
                ch = [f"{NAME[k]} {fmt(k, my[k])}→{fmt(k, s[k])}" for k in KEYS if s[k] != my[k]]
                if ch:
                    out.append(dict(name="이 차에 맞춘 시작 셋업", note=f"다른 {n}개 트랙에서 이 차로 고친 방향을 {myname}에 적용: " + ", ".join(ch), s=s, tag="이 차 보정"))
            for x in lst:
                if x["purpose"] == purpose:
                    out.append(dict(name=x["name"], note=x["note"], s=x["s"], tag=x.get("tag", "시작 셋업"), pair=x.get("pair")))
            d = (self.mybest.get(track, {}).get(purpose) or [None])[0]
            if d:
                out.append(dict(name="예전 최고 기록 셋업", note=f"예전 기록 {d['date'][:2]}/{d['date'][2:]}, {clock(d['t'])}{'(레이스 중간 페이스)' if purpose == 'race' else ''} · 어떤 차였는지는 기록에 없음", s=tidy(d["s"]), tag="내 기록"))
            q = {x["pair"]: x["s"] for x in lst if x["purpose"] == "quali" and x.get("pair")}
            for r in out:
                if purpose == "race" and r.get("pair") in q:
                    r["title"] = race_title(q[r["pair"]], r["s"])
            return dict(rows=out, track=track, trackName=TRACKS.get(track, ""), car=car, carName=car_name(car))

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
            return dict(car=car, carName=car_name(car), cars=[(x, car_name(x)) for x in cars], rows=rows, metrics={m: LABEL.get(m, "랩타임") for m in show},
                        units={m: UNIT[m] for m in show}, traits=tr, obs=sum(1 for o in self.model.obs if o[0] == car), all=len(self.model.obs),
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
            o["feels"] = [dict(name=FEEL[k][0], n=v) for k, v in sorted(f.items(), key=lambda x: -x[1]) if k in FEEL][:3]
            best = {}
            for g in gs:                                # 트랙마다 가장 빨랐던 셋업의 평균
                if g["purpose"] == "quali" and (g["track"] not in best or g["pace"] < best[g["track"]]["pace"]):
                    best[g["track"]] = g
            o["setup"] = tidy({k: sum(g["setup"][k] for g in best.values()) / len(best) for k in KEYS}, True) if best else None
            o["tips"] = style.tips({x["k"]: x["p"] for x in o["axes"] if x["p"] is not None}, o["setup"])
            o["share"] = f"https://github.com/{REPO}/issues/new" if REPO else None
            return o

    def share(self):
        """분석용 자료(숫자만). 누구나 보는 글이 되므로 이름, PC, 날짜와 셋업 값은 넣지 않는다(돈을 주고 산 셋업일 수 있다). 셋업은 몇 칸 바꿨는지만 넣는다"""
        with self.lock:
            out = [f"app {VERSION}"]
            for eq in (True, False):
                rows, gs = self.kind(eq)
                if not rows:
                    continue
                s = style.summary(rows, gs)
                out.append(f"[{'EQ' if eq else 'NON-EQ'}] laps {len(rows)} sets {len(gs)} tracks {s['tracks']}")
                out.append("style " + " ".join(f"{k}={v:g}" for k, v in s["val"].items()))
                f = {}
                for (t, car, p, sk), w in self.feels.items():
                    if is_eq(car) == eq:
                        for x in w:
                            f[x] = f.get(x, 0) + 1
                if f:
                    out.append("feel " + " ".join(f"{k}={v}" for k, v in sorted(f.items())))
                for car in sorted({g["car"] for g in gs}):
                    n = sum(1 for x in self.model.obs if x[0] == car)
                    if n:
                        B, L_ = self.model.car(car), []
                        for m in METRICS:
                            v = [f"{k}{B[m].m[IDX[k]]:+.3g}" for k in KEYS if self.model.moved(car, m, IDX[k]) >= .1 and abs(B[m].m[IDX[k]]) > .01 * NOISE[m]]
                            if v:
                                L_.append(m + ":" + ",".join(v))
                        out.append(f"learn {car} n={n} " + " ".join(L_))
                        c = self.check(car)
                        if c[0]:
                            out.append(f"calc {car} clear={c[0]} hit={c[1]}")
                top = {}
                for g in gs:
                    k = (g["track"], g["car"], g["purpose"])
                    if k not in top or g["pace"] < top[k]["pace"]:
                        top[k] = g
                for (t, car, p), g in sorted(top.items(), key=lambda x: -x[1]["last"]):
                    out.append(f"best t{t} {car} {p} {g['best']:.3f} n{g['n']}")
                for t, car, p, x, dy, a, b in sorted((o for o in self.tests if is_eq(o[1]) == eq), key=lambda o: -o[6]["first"]):
                    ch = ",".join(f"{k}{v:+g}" for k, v in zip(KEYS, x) if v)
                    out.append(f"test t{t} {car} {p} n{a['n']}/{b['n']} {ch}: " + " ".join(f"{m}{v:+.2g}" for m, v in dy.items() if v is not None and abs(v) > .25 * NOISE[m]))
            while len("\n".join(out)) > 4200:            # 주소 길이 제한 때문에 오래된 비교, 오래된 트랙부터 뺀다
                i = next((max(i for i, x in enumerate(out) if x.startswith(w)) for w in ("test", "best") if any(x.startswith(w) for x in out)), len(out) - 1)
                del out[i]
            return "\n".join(out)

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
                    k = (*k, f["plan"]["skey"] if f else skey(c["setup"]))
                    had = self.feels.get(k, set())
                    if a["what"] not in had:            # '좋음'과 문제는 같이 고를 수 없다
                        for w in [w for w in had if (w == "good") != (a["what"] == "good")]:
                            self.store.feel(*k, w)
                    self.store.feel(*k, a["what"])
                    self.feels = self.store.feels()
            elif t == "skip" and a.get("k") in KEYS:
                c = self.current()
                if c:
                    self.store.skip(c["track"], c["car"], a["k"])
            elif t == "pref":
                k, v = a.get("k"), a.get("v")
                if k == "method" and v in ("split", "parc") or k == "count" and v in (1, 2, 3) or \
                        k in ("bias_quali", "bias_race") and isinstance(v, (int, float)) and not isinstance(v, bool) and -1 <= v <= 1 or \
                        k in ("auto_quali", "auto_race") and isinstance(v, bool) or \
                        k == "race" and isinstance(v, bool) or k == "udp" and (v == 0 or valid_port(v)):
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
                else:
                    return dict(ok=False)
            elif t == "hide":
                rows = [r for r in self.rows if r["track"] == a.get("track") and r["car"] == a.get("car") and r["purpose"] == a.get("purpose")
                        and r["skey"] == a.get("skey")]
                for r in rows:
                    r["hidden"] = 1
                for u in {r["uid"] for r in rows}:
                    self.store.hide(u, a["skey"], a["track"], a["car"], a["purpose"])
                self.rebuild()
            else:
                return dict(ok=False)
            self.ver += 1
            return dict(ok=True)


def clock(t):
    return f"{int(t // 60)}:{t % 60:06.3f}" if t else "-"
