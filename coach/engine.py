"""수신 → 랩 저장 → 분석 → 추천을 잇고, 화면에 보낼 내용을 만든다."""
import json
import os
import threading
import time

from . import analyze as A
from . import laps as L
from . import style
from .advise import (CHOSEN, FEEL, FEEL_GROUPS, LABEL, LEVEL, OLD_FEEL, SHORT, UNIT, Advisor, apply_feel, felt_metrics, race_title, slackness,
                     verdict)
from .const import KEYS, LIMIT, NAME, PARAMS, RACE_KEYS, SESSIONS, STEP, TEAMS, TRACKS, TYRES, car_key, car_name, fmt
from .model import IDX, METRICS, NOISE, Model, delta
from .rx import valid_port
from .store import Store
from .version import REPO, VERSION

DEFAULTS = dict(method="split", count=2, bias_quali=0.0, bias_race=-0.3, udp=0, race=False)      # race: 레이스 주행도 받을지
USUAL = dict(FW=(20, 50), on=(60, 100), off=(30, 100), FS=(20, 41), RS=(10, 41), FA=(1, 12), RA=(1, 20), FRH=(18, 27), RRH=(40, 47), BB=(54, 60),
             FT=(23, 29.5), RT=(20.5, 25))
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


def lost(a, b, x):
    """이 코너에서 시간이 왜 달랐는지. a: 볼 랩, b: 비교할 랩, x: 화면에 보낼 차이. 느렸으면 느린 이유를, 빨랐으면 빠른 이유를 고른다."""
    z = 1 if x["dt"] >= 0 else -1
    out = []

    def add(v, lim, slow, fast):
        if v is not None and v * z >= lim:
            out.append((slow if z > 0 else fast).format(abs(round(v))))
    neg = lambda v: None if v is None else -v
    sub = lambda k: None if a.get(k) is None or b.get(k) is None else a[k] - b[k]
    add(x["dbrake"], 15, "브레이크를 {}m 일찍 밟음", "브레이크를 {}m 늦게 밟음")          # 신호가 1초에 10번이면 10m 안쪽은 구별되지 않는다
    if x["dbrake"] is None and bool(x["brake"]) != bool(x["brake2"]):           # 한쪽만 밟았다. 밟은 쪽이 느릴 때만 이유가 된다
        if bool(x["brake"]) == (z > 0):
            out.append("브레이크를 밟음(비교할 랩은 안 밟음)" if z > 0 else "브레이크를 안 밟음")
    add(neg(x["dv"]), 3, "최저 속도 {}km/h 낮음", "최저 속도 {}km/h 높음")
    add(x["dthr"], 15, "풀스로틀이 {}m 늦음", "풀스로틀이 {}m 빠름")
    add(neg(x["dvex"]), 4, "탈출 속도 {}km/h 낮음", "탈출 속도 {}km/h 높음")
    add(sub("rs_out"), 1.5, "탈출에서 뒤가 더 미끄러짐", "탈출에서 뒤가 덜 미끄러짐")
    add(sub("us_mid"), 1, "앞이 더 밀림", "앞이 덜 밀림")
    add(sub("lift"), 1, "가속 중에 스로틀을 뗌", "스로틀을 떼지 않음")
    return out[:3]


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
        self.prefs = {**DEFAULTS, **self.store.prefs()}
        self.seen = self.prefs.pop("seen", None)        # 마지막으로 들어간 트랙(랩이 없어도 화면이 이전 트랙으로 돌아가지 않게)
        self.rec = L.Recorder(self.on_lap, self.on_setup)
        self.rows = self.store.laps()
        self.store.rename_feels(OLD_FEEL)
        self.feels = self.store.feels()
        self.maps = {}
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
        self.cache = {}
        self.model = Model()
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
        cm = self.map_for(i["track"], n, g)
        cs = A.corners(raw, cm)
        sums = A.summarize(raw, cs, cm)
        sums["brk"], sums["bp"] = A.braking(g["v"], g["br"]), lap.setup.get("bp")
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
        sums["st"], sums["ends"] = style.measure(trace), 1
        A.true_ends(cs, trace["t"], cm, ms)
        row["id"] = self.store.add_lap(row, trace)
        row["hidden"] = 0
        self.rows.append(row)
        if row["id"] % 200 == 0:
            self.store.thin()
        self.rebuild()
        k = (row["track"], row["car"], purpose)
        self.remember(k, setup, self.advice(*k, setup))

    # ---- 묶음과 학습
    def group(self, key, rows):
        """같은 트랙·차·용도·셋업의 랩을 합친 결과"""
        sig = (len(rows), rows[-1]["id"], rows[0]["id"])
        c = self.cache.get(key)
        if c and c["sig"] == sig:
            return c
        ok = [r for r in rows if r["clean"]]
        race = key[2] == "race"
        if ok:
            best = min(r["ms"] for r in ok)
            ref = A.median([r["ms"] for r in ok]) if race else best
            ok = [r for r in ok if r["ms"] <= ref * (1.05 if race else 1.04)][-15:]
        g = dict(sig=sig, key=key, track=key[0], car=key[1], purpose=key[2], skey=key[3], setup=rows[-1]["setup"], n=len(ok), all=len(rows),
                 first=rows[0]["ts"], last=rows[-1]["ts"], uid=rows[-1]["uid"], ids=[r["id"] for r in ok], m={}, pace=None, best=None,
                 agg=None, best_id=None, spread=None, tyre=None)
        if ok:
            cm = self.map_for(key[0]) or []
            b = min(ok, key=lambda r: r["ms"])
            ty = [r["tyre"] for r in ok]
            g["tyre"] = max(set(ty), key=ty.count)
            g["best"], g["best_id"] = b["ms"] / 1000, b["id"]
            if race:
                v = [r["ms"] / 1000 - .03 * (r["fuel0"] or 0) for r in ok]
                g["pace"] = A.median(v)
            else:
                v = sorted(r["ms"] / 1000 for r in ok)
                g["pace"] = sum(v[:2]) / len(v[:2])
            if len(v) > 2:
                g["spread"] = A.quant(v, .75) - A.quant(v, .25)
            wr = [r["wear"] for r in ok if r["wear"] and sum(r["wear"]) > .2]
            wear = None
            if wr:
                wear = (sum((w[2] + w[3]) / 2 for w in wr) / len(wr), sum((w[0] + w[1]) / 2 for w in wr) / len(wr))
            g["wear"] = wear
            g["agg"] = A.aggregate([r["corners"] for r in ok], cm)
            g["m"] = A.metrics(g["agg"], cm, [r["sums"] for r in ok], wear)
        self.cache[key] = g
        return g

    def rebuild(self):
        by = {}
        for r in self.rows:
            if not r["hidden"]:
                by.setdefault((r["track"], r["car"], r["purpose"], r["skey"]), []).append(r)
        self.groups = {k: self.group(k, v) for k, v in by.items()}
        chains = {}
        for g in sorted(self.groups.values(), key=lambda g: g["first"]):
            chains.setdefault(g["key"][:3], []).append(g)
        self.chains = chains
        obs, self.tests = [], []                       # tests: 무엇을 바꿨더니 어떻게 됐는지(분석 자료용)
        for (t, car, p), gs in chains.items():
            gs = [g for g in gs if g["n"]]
            for a, b in zip(gs, gs[1:]):
                x = delta(a["setup"], b["setup"])
                if a["tyre"] != b["tyre"] or not any(x):
                    continue
                sc = min(1.8, max(.6, ((1 / a["n"] + 1 / b["n"]) / (2 / 3)) ** .5))
                if min(a["n"], b["n"]) < 2:
                    sc *= 1.6                          # 한 랩끼리의 비교는 운전 차이가 훨씬 크게 섞인다
                sc *= 1 + .12 * max(0, sum(1 for v in x if v) - 3)      # 한꺼번에 많이 바꾸면 무엇 때문인지 알기 어렵다
                if b["first"] - a["last"] > 86400 * 2:
                    sc *= 1.4                          # 며칠 지나면 운전도 달라진다
                dy = {k: b["m"][k] - a["m"][k] for k in METRICS if k in a["m"] and k in b["m"]}
                dy["lap"] = b["pace"] - a["pace"]
                obs.append((car, x, dy, sc))
                self.tests.append((t, car, p, x, dy, a, b))
        self.model.reset(obs)
        # 내 주행의 평소 수준에 맞춰 기준을 조금씩 옮긴다(이퀄과 논이퀄은 따로)
        self.advs = {}
        for eq in (True, False):
            lev = {}
            for k, (ok, bad) in LEVEL.items():
                v = [] if k in CHOSEN else [g["m"][k] for g in self.groups.values() if (g["car"] == "EQ") == eq and k in g["m"] and g["n"] >= 2]
                if len(v) >= 8:
                    c = min(ok * 1.35, max(ok * .7, .5 * ok + .5 * A.quant(v, .45)))
                    lev[k] = (round(c, 2), round(c + bad - ok, 2))
                else:
                    lev[k] = (ok, bad)
            self.advs[eq] = Advisor(self.model, lev)
        self.ver += 1

    def adv(self, car):
        return self.advs[car == "EQ"]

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

    def bias(self, p):
        return float(self.prefs.get("bias_" + p, 0))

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

    def envelope(self, track, setup):
        """추천이 지나치게 멀리 가지 않게 하는 범위: 시작 셋업들의 범위, 없으면 흔히 쓰는 범위(리어 윙은 처음 고른 값 근처)"""
        if not self.starts.get(track):
            L_ = [g for k, g in self.groups.items() if k[0] == track]
            w = min(L_, key=lambda g: g["first"])["setup"]["RW"] if L_ else setup["RW"]
            env = {**USUAL, "RW": (w - 12, w + 12)}
            for g in L_:
                if "good" in self.feel_of(g["key"]):
                    env = {k: (min(a, g["setup"][k]), max(b, g["setup"][k])) for k, (a, b) in env.items()}
            return env
        S = [x["s"] for x in self.starts.get(track, [])] + [x["s"] for v in self.mybest.get(track, {}).values() for x in v]
        S += [g["setup"] for k, g in self.groups.items() if k[0] == track and "good" in self.feel_of(k)]
        return {k: (min(s[k] for s in S), max(s[k] for s in S)) for k in KEYS} if S else None

    def reference(self, track, car, purpose, not_key=None):
        """비교할 최고 기록: 같은 차의 기록 → 따로 넣어 둔 예전 기록(차 정보 없음)"""
        L_ = [g for k, g in self.groups.items() if k[0] == track and k[1] == car and k[2] == purpose and g["n"] and k != not_key]
        a = min(L_, key=lambda g: g["pace"], default=None)
        d = (self.mybest.get(track, {}).get(purpose) or [None])[0]
        return a, d

    def advice(self, track, car, purpose, setup, bias=None, count=None):
        """추천의 핵심. 화면용 사전을 돌려준다."""
        adv = self.adv(car)
        lev = adv.lev
        parc = self.prefs["method"] == "parc"
        bias = self.bias(purpose) if bias is None else bias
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
        if g and not est:
            ch = [x for x in self.chains.get(key[:3], []) if x["n"] and x["first"] < g["first"]]
            prev = ch[-1] if ch else None
        blind = False
        if not g or not g["n"]:
            ch = [x for x in self.chains.get(key[:3], []) if x["n"]]
            out["before"] = self.brief(ch[-1]) if ch else None
            if not self.feel_of(key) - {"good"}:
                return out
            # 아직 안 달린 셋업이라도 느낌을 고르면: 마지막 셋업의 측정값에 셋업 차이만큼의 예상 변화를 더해서 계산한다
            blind = out["est"] = est = True
            if ch:
                B, x = self.model.car(car), delta(ch[-1]["setup"], setup)
                m0 = {k: v + (B[k].predict(x)[0] if k in B else 0) for k, v in ch[-1]["m"].items()}
                note.append("달리기 전 예상입니다. 달리면 더 정확해집니다.")
            else:
                m0 = {k: v[0] * .8 for k, v in lev.items()}
                note.append("달리기 전 예상입니다. 달리면 더 정확해집니다.")
            g = dict(key=key, setup=setup, n=0, m=m0, best=None, pace=None, spread=None)
        feels = self.feel_of(key) | (self.feel_of(g["key"]) if est else set())
        felt = felt_metrics(feels)
        m = apply_feel(g["m"], feels, lev)
        ref, older = self.reference(track, car, purpose, g["key"])
        gap, anchor, gname, real = 0.0, None, None, None
        if not blind and ref and ref["pace"] < g["pace"]:
            gap, anchor, gname = g["pace"] - ref["pace"], ref["setup"], "이 차 최고 기록"
            real = gap
        if not blind and older and purpose == "quali" and not (ref and ref["best"] <= older["t"]):
            dg = (g["best"] - older["t"]) * (1.0 if car == "EQ" else .6)     # 예전 기록은 어떤 차였는지 모른다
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
        tried = set()
        ch = [x for x in self.chains.get(key[:3], []) if x["n"]]
        for a, b in zip(ch, ch[1:]):
            v = verdict(a, b, adv, purpose, bias)
            if v["state"] == "bad" and len(v["changes"]) <= 3:
                for c in v["changes"]:
                    tried.add((c["k"], b["setup"][c["k"]] > a["setup"][c["k"]]))
        base, revert = g, False
        if prev and not est:
            ver = verdict(prev, g, adv, purpose, bias)
            ver["n"] = (prev["n"], g["n"])
            if ver["state"] == "bad" and g["n"] >= 2 and not feels and len(ver["changes"]) <= 6:
                base, revert = prev, True
        out["verdict"] = ver
        bm = apply_feel(base["m"], self.feel_of(base["key"]), lev) if revert else m
        bs = base["setup"] if revert else setup
        keys = RACE_KEYS if parc and purpose == "race" else KEYS
        race_m = None
        if parc and purpose == "quali":
            r = [x for k, x in self.groups.items() if k[:3] == (track, car, "race") and x["n"] and self.base_match(x["setup"], bs)]
            if r:
                race_m = {k: v for k, v in max(r, key=lambda x: x["last"])["m"].items() if k not in CHOSEN}
                note.append("레이스 주행도 함께 봤습니다.")
        skip = self.store.skips(track, car)
        picks = adv.pick(car, purpose, bs, bm, bias, 0 if revert else gap, 0 if revert else slack, anchor, keys, skip,
                              1 if revert else count, race_m, tried, self.envelope(track, bs), () if revert else felt)
        if felt and not picks:
            note.append("고른 문제를 고치면 다른 쪽이 더 나빠져 권하지 않습니다.")
        if felt and picks:
            miss = [FEEL[f][0] for f in sorted(feels) if FEEL[f][1] and set(FEEL[f][1]) & set(bm) and not set(FEEL[f][1]) - adv.left]
            if miss:
                note.append(f"이번에 못 넣은 것: {', '.join(miss)}")
        rows, cur, mm, tgt = [], dict(bs), dict(bm), dict(bs)
        for p in picks:
            e = adv.explain(car, purpose, cur, mm, p, bias, slack, gap, anchor, real, felt)
            tgt[p[0]] = round(tgt[p[0]] + p[1] * STEP[p[0]], 1)
            for q, dv in p[3].items():
                if q in mm:
                    mm[q] += dv
            cur = dict(tgt)
            rows.append(e)
        if revert:
            back = [dict(k=k, name=NAME[k], frm=fmt(k, setup[k]), to=fmt(k, bs[k]), why="바꾼 뒤 더 나빠져서 이전 값으로 되돌립니다.", short="이전 값으로 되돌리기", src="방금 결과", eff=[], back=True)
                    for k in KEYS if setup[k] != bs[k] and (tgt[k] == bs[k])]
            for e in rows:
                e["frm"] = fmt(e["k"], setup[e["k"]])
            rows = back + [e for e in rows if e["frm"] != e["to"]]
        liked = feels == {"good"}
        if liked:                                      # 마음에 든다고 한 셋업은 더 건드리지 않는다
            rows, tgt, revert = [], dict(setup), False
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

    def brief(self, g):
        return dict(track=g["track"], trackName=TRACKS.get(g["track"], f"트랙 {g['track']}"), car=g["car"], carName=car_name(g["car"]), purpose=g["purpose"],
                    setup=g["setup"], skey=g["skey"], n=g["n"], all=g["all"], best=g["best"], pace=g["pace"], ts=g["last"], first=g["first"], uid=g["uid"],
                    m={k: g["m"].get(k) for k in ("out_slow", "out_mid", "out_fast", "in_rear", "in_us", "mid_us_slow", "mid_us_mid", "mid_us_fast", "wearF", "wearR", "vmax", "brk")},
                    feels=[FEEL[f][0] for f in sorted(self.feel_of(g["key"])) if f in FEEL], tyre=TYRES.get(g["tyre"], ""))

    # ---- 추천 기억: 셋업을 바꾸는 동안에도 추천이 남아 있게 한다
    def remember(self, key, setup, a):
        if a.get("state") not in ("go", "revert") or not a["picks"]:
            return
        sk, L_ = skey(setup), self.plans.setdefault(tuple(key), [])
        g = self.groups.get((*key, sk))
        p = dict(ts=time.time(), skey=sk, setup=setup, state=a["state"], picks=a["picks"], n=a["n"], best=g["best"] if g else None)
        old = next((x for x in L_ if x["skey"] == sk), None)
        if old is L_[0] if L_ else False:
            if old["n"] == p["n"] and [(r["k"], r["to"]) for r in old["picks"]] == [(r["k"], r["to"]) for r in p["picks"]]:
                return
        if old:
            L_.remove(old)
        L_.insert(0, p)
        del L_[60:]
        self.store.set_plan(key, p)

    def plan_view(self, p, setup):
        rows = []
        for r in p["picks"]:
            now = fmt(r["k"], setup[r["k"]])
            rows.append(dict(r, now=now, done=now == r["to"]))
        other = [dict(name=NAME[k], frm=fmt(k, p["setup"][k]), now=fmt(k, setup[k])) for k in KEYS
                 if setup[k] != p["setup"][k] and k not in {r["k"] for r in p["picks"]}]
        return dict(skey=p["skey"], ts=p["ts"], best=p["best"], rows=rows, done=sum(r["done"] for r in rows), other=other, same=len(other) <= 2)

    def follow(self, key, setup):
        """추천을 보고 값을 바꾸는 중이면(아직 안 달림) 그 추천을 진행 상황과 함께 계속 보여 준다."""
        L_, sk = self.plans.get(key), skey(setup)
        if not L_ or L_[0]["skey"] == sk or self.feel_of((*key, sk)):
            return None
        if any((self.groups.get((key[0], key[1], p, sk)) or {}).get("n") for p in ("quali", "race")):
            return None
        p, ch = L_[0], [x for x in self.chains.get(key, []) if x["n"]]
        last = max(ch, key=lambda x: x["last"], default=None)
        if last and last["skey"] != p["skey"] and last["last"] > p["ts"] or not self.plan_view(p, setup)["same"]:
            return None
        a = self.advice(*key, p["setup"])               # 느낌이나 빼기를 누르면 바로 반영되게 다시 계산한다
        self.remember(key, p["setup"], a)
        return dict(state="plan", base=a["state"], picks=[], note=a["note"], n=a["n"], est=False, feels=a["feels"], skips=a["skips"],
                    plan=self.plan_view(dict(p, picks=a["picks"]), setup))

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

    def symptoms(self, g, p):
        adv, f = self.adv(g["car"]), self.feel_of(g["key"])
        out = adv.symptoms(apply_feel(g["m"], f, adv.lev), g["agg"], self.map_for(g["track"]) or [], p, self.bias(p), felt_metrics(f))
        for x in out:                                   # 화면의 숫자는 느낌으로 올린 값이 아니라 실제로 잰 값
            x["v"] = None if x["k"] in CHOSEN or x["k"] not in g["m"] else round(g["m"][x["k"]], 2)
        return out

    def state(self, purpose=None):
        with self.lock:
            c = self.current()
            o = dict(ver=self.ver, prefs=self.prefs, params=[dict(k=p[0], name=p[1], en=p[2], step=p[5], race=p[0] in RACE_KEYS) for p in PARAMS],
                     pro=bool(self.starts), feels=[dict(name=g, items=[dict(k=k, name=n) for k, n, _ in L]) for g, L in FEEL_GROUPS], total=len(self.rows))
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
            self.remember(key, setup, a)
            o["advice"] = a
            L_ = self.plans.get(key, [])
            if a["state"] == "wait":                    # 전혀 다른 셋업을 불러왔을 때도 지난 추천을 같이 보여 준다
                q = L_ or self.plans.get((track, car, "race" if p == "quali" else "quali"), [])
                if q:
                    a["plan"] = dict(self.plan_view(q[0], setup), purpose=PURPOSE[p if L_ else "race" if p == "quali" else "quali"])
            a["note"] = a["note"] + self.brake_note(a.get("feels", []), setup)
            shown = {a["plan"]["skey"]} if a.get("plan") else {sk}
            if a["state"] == "plan":                    # 바꾸는 중에는 방금 탄 셋업의 상태를 보여 준다
                sk = a["plan"]["skey"]
            o["past"] = [dict(ts=x["ts"], best=x["best"], n=x["n"], picks=[dict(name=r["name"], frm=r["frm"], to=r["to"]) for r in x["picks"]])
                         for x in L_ if x["skey"] not in shown][:5]
            g = self.groups.get((track, car, p, sk))
            if (not g or not g["n"]) and a.get("est"):
                g = self.groups.get((track, car, "race" if p == "quali" else "quali", sk)) or g
            rows = [r for r in self.rows if not r["hidden"] and r["track"] == track and r["car"] == car and r["skey"] == sk][-14:]
            best = min((r["ms"] for r in rows if r["clean"]), default=None)
            o["laps"] = [dict(id=r["id"], num=r["num"], ms=r["ms"], clean=r["clean"], why=r["why"], tyre=TYRES.get(r["tyre"], ""), age=r["age"],
                              d=round((r["ms"] - best) / 1000, 3) if best else None, purpose=PURPOSE[r["purpose"]]) for r in reversed(rows)]
            if g and g["n"]:
                o["symptoms"] = self.symptoms(g, p)
                o["run"] = dict(n=g["n"], best=g["best"], spread=g["spread"], vmax=g["m"].get("vmax"), wearF=g["m"].get("wearF"), wearR=g["m"].get("wearR"), brk=g["m"].get("brk"),
                                purpose=PURPOSE[g["purpose"]])
                alts = []
                if a["state"] in ("go", "ok") and not a["est"]:
                    now = {(r["k"], r["to"]) for r in a["picks"]}
                    for nm, bi in (("더 안정적으로", -.9), ("더 빠르게", .9)):
                        x = self.advice(track, car, p, setup, bias=bi)
                        if x["picks"] and {(r["k"], r["to"]) for r in x["picks"]} != now:
                            alts.append(dict(name=nm, picks=[dict(name=r["name"], frm=r["frm"], to=r["to"]) for r in x["picks"]]))
                o["alts"] = alts
            race = self.pro_race(track, setup)
            if c["purpose"] == "quali" and self.starts.get(track):
                o["race"] = dict(title=race_title(setup, race), rows=[dict(name=NAME[k], frm=fmt(k, setup[k]), to=fmt(k, race[k])) for k in KEYS if race[k] != setup[k]])
            return o

    # ---- 다른 화면
    def lap_view(self, r, best=None, sec=None):
        """화면에 보낼 랩 하나. best: 견줄 기록(ms), sec: 구간마다 가장 빠른 기록"""
        w, z, s = r["wear"], r["sums"] or {}, sectors(r)
        return dict(id=r["id"], ts=r["ts"], ms=r["ms"], clean=r["clean"], why=r["why"], tyre=TYRES.get(r["tyre"], ""), age=r["age"], sec=s,
                    top=[bool(s and sec and r["clean"] and a <= b) for a, b in zip(s or (0, 0, 0), sec or (0, 0, 0))],
                    d=round((r["ms"] - best) / 1000, 3) if best else None, vmax=z.get("vmax"), brk=z.get("brk"),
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
                x["why"] = lost(a, b, x) if b else []
                out.append(x)
            sets = {}
            for r in reversed(L_):
                k = (r["track"], r["car"], r["purpose"], r["skey"])
                g = sets.setdefault(k, dict(n=num.get(k), car=car_name(r["car"]), purpose=PURPOSE[r["purpose"]], laps=[]))
                g["laps"].append(dict(id=r["id"], ts=r["ts"], ms=r["ms"], why=r["why"]))
            side = lambda r: dict(self.lap_view(r), n=num.get((r["track"], r["car"], r["purpose"], r["skey"])), car=car_name(r["car"]), purpose=PURPOSE[r["purpose"]])
            return dict(track=me["track"], trackName=TRACKS.get(me["track"], f"트랙 {me['track']}"), rows=out, a=side(me), b=side(rr) if rr else None, how=how, lap=lap, ref=ref,
                        sets=list(sets.values()),
                        diff=[dict(name=NAME[k], a=fmt(k, me["setup"][k]), b=fmt(k, rr["setup"][k])) for k in KEYS if rr and me["setup"][k] != rr["setup"][k]])

    def history(self, track=None, car=None):
        """셋업별 기록과, 트랙마다의 요약"""
        with self.lock:
            out, laps, maps, best, sec = [], {}, {}, {}, {}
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
                p, adv = None, self.adv(key[1])
                rec = {x["skey"]: x for x in self.plans.get(key, [])}
                for i, g in enumerate(gs):
                    b = self.brief(g)
                    nx = gs[i + 1]["setup"] if i + 1 < len(gs) else None
                    if p is not None and g["n"] and p["n"]:
                        v = verdict(p, g, adv, key[2], self.bias(key[2]))
                        b["verdict"] = dict(state=v["state"], dlap=v["dlap"], changes=v["changes"], rows=[r for r in v["rows"] if r["a"] is not None])
                    if g["n"]:
                        p = g
                        b["sym"] = [x for x in self.symptoms(g, key[2]) if x["sev"] > 0]
                    b["num"] = i + 1
                    b["laps"] = [self.lap_view(r, best.get(key), sec.get(key)) for r in reversed(laps.get(g["key"], []))]
                    x = rec.get(g["skey"])
                    b["picks"] = [dict(k=r["k"], name=r["name"], frm=r["frm"], to=r["to"], short=r.get("short") or r.get("why"), done=nx and fmt(r["k"], nx[r["k"]]) == r["to"]) for r in x["picks"]] if x else []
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
            b = good[-1] if good else min(ok, key=lambda g: g["pace"])
            D.append(delta(st, b["setup"]))
        n = len(D)
        return n, {k: sum(d[IDX[k]] for d in D) / n * n / (n + 1.5) for k in KEYS} if n else {}

    def start_setups(self, track, car, purpose):
        with self.lock:
            out = []
            gs = [g for k, g in self.groups.items() if k[0] == track and k[1] == car and k[2] == purpose and g["n"]]
            if gs:
                g = min(gs, key=lambda g: g["pace"])
                out.append(dict(name="이 차로 가장 빨랐던 셋업", note=f"{len(gs)}개 셋업 중 최고 {clock(g['best'])}, {g['n']}랩", s=g["setup"], tag="내 기록"))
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
            cars = sorted({k[1] for k in self.groups})
            tr = []
            for x in (x for x in cars if x != "EQ"):
                acc = {}
                for (t, ca, p), gs in self.chains.items():
                    if ca != x:
                        continue
                    mine = [g for g in gs if g["n"] >= 2]
                    rest = [g for (t2, c2, p2), g2 in self.chains.items() if t2 == t and p2 == p and c2 not in (x, "EQ") for g in g2 if g["n"] >= 2]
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
                        lev={k: dict(name=LABEL[k], ok=v[0], bad=v[1], base=LEVEL[k][0], unit=UNIT[k]) for k, v in self.adv(car).lev.items()})

    # ---- 운전 스타일
    def kind(self, eq):
        """이퀄(또는 논이퀄)로 달린 깨끗한 랩과 셋업 묶음"""
        return ([r for r in self.rows if not r["hidden"] and r["clean"] and (r["car"] == "EQ") == eq],
                [g for g in self.groups.values() if g["n"] and (g["car"] == "EQ") == eq])

    def style(self, eq=None):
        with self.lock:
            c = self.current()
            n = {x: len(self.kind(x)[0]) for x in (True, False)}
            if eq is None:
                eq = c["car"] == "EQ" if c and n[c["car"] == "EQ"] else n[True] >= n[False]
            rows, gs = self.kind(eq)
            o = style.summary(rows, gs)
            o.update(eq=eq, count={"eq": n[True], "ne": n[False]})
            o["spots"] = [dict(trackName=TRACKS.get(t, f"트랙 {t}"), corners=[dict(n=cm[i]["n"], d=d) for i, d in L_ if i < len(cm) and d > .02])
                          for t, L_ in o["spots"].items() for cm in [self.map_for(t) or []]]
            f = {}
            for (t, car, p, s), w in self.feels.items():
                if (car == "EQ") == eq:
                    for x in w - {"good"}:
                        f[x] = f.get(x, 0) + 1
            o["feels"] = [dict(name=FEEL[k][0], n=v) for k, v in sorted(f.items(), key=lambda x: -x[1]) if k in FEEL][:3]
            best = {}
            for g in gs:                                # 트랙마다 가장 빨랐던 셋업의 평균
                if g["purpose"] == "quali" and (g["track"] not in best or g["pace"] < best[g["track"]]["pace"]):
                    best[g["track"]] = g
            o["setup"] = tidy({k: sum(g["setup"][k] for g in best.values()) / len(best) for k in KEYS}, True) if best else None
            o["share"] = f"https://github.com/{REPO}/issues/new" if REPO else None
            return o

    def share(self):
        """분석용 자료(숫자만). 이름, PC, 날짜는 넣지 않는다."""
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
                    if (car == "EQ") == eq:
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
                top = {}
                for g in gs:
                    k = (g["track"], g["car"], g["purpose"])
                    if k not in top or g["pace"] < top[k]["pace"]:
                        top[k] = g
                for (t, car, p), g in sorted(top.items(), key=lambda x: -x[1]["last"]):
                    out.append(f"best t{t} {car} {p} {g['best']:.3f} n{g['n']} {g['skey']}")
                for t, car, p, x, dy, a, b in sorted((o for o in self.tests if (o[1] == "EQ") == eq), key=lambda o: -o[6]["first"]):
                    ch = ",".join(f"{k}{fmt(k, a['setup'][k])}>{fmt(k, b['setup'][k])}" for k, v in zip(KEYS, x) if v)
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
                        k in ("bias_quali", "bias_race") and isinstance(v, (int, float)) and -1 <= v <= 1 or \
                        k == "race" and isinstance(v, bool) or k == "udp" and (v == 0 or valid_port(v)):
                    self.prefs[k] = v
                    self.store.set_pref(k, v)
                else:
                    return dict(ok=False)
            elif t == "hide":
                rows = [r for r in self.rows if r["track"] == a.get("track") and r["car"] == a.get("car") and r["purpose"] == a.get("purpose")
                        and r["skey"] == a.get("skey")]
                for r in rows:
                    r["hidden"] = 1
                for u in {r["uid"] for r in rows}:
                    self.store.hide(u, a["skey"])
                self.rebuild()
            else:
                return dict(ok=False)
            self.ver += 1
            return dict(ok=True)


def clock(t):
    return f"{int(t // 60)}:{t % 60:06.3f}" if t else "-"
