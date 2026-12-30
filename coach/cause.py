"""코너마다 운전 문제인지 셋업 문제인지 나눈다.

운전: 셋업이 같은데 랩마다 시간이 다르고, 빨랐던 통과와 조작이나 속도가 다르다.
셋업: 랩이 바뀌어도 거의 매번 똑같이 밀리거나 흐른다. 셋업이 같으면 차가 같으므로, 같은 셋업 안의 차이는 셋업으로 설명할 수 없다."""
import math
from math import comb

from . import analyze as A

MIN = 3             # 같은 셋업으로 이만큼 달려야 나눈다
HIT = .25           # 한 랩의 한 코너에서 문제가 있었다고 보는 정도(0 괜찮음 ~ 1 나쁨)
LOSS = (.05, .006)  # 운전으로 보는 시간 차이: 0.05초, 긴 구간은 구간 시간의 0.6% 이상
LONG = 250          # 정점 뒤로 이만큼(m) 넘게 이어지는 구간은 탈출을 버린 손해까지 이 구간의 시간에 들어 있다
SLOWER = 6          # 빠른 통과가 브레이크를 밟을 때 이만큼(km/h) 느리면, 늦게 약하게 밟은 것은 스로틀을 먼저 뗀 결과다
FIELD = (("in_rear", "rs_in"), ("in_us", "us_in"), ("mid_us_", "us_mid"), ("out_", "rs_out"), ("spin", "spin"), ("lockF", "lockF"), ("lockR", "lockR"))
WHAT = dict(rs_in="진입 때 뒤가 흐름", us_in="진입 때 앞이 밀림", us_mid="앞이 밀림", rs_out="탈출 때 뒤가 흐름", spin="탈출 때 휠스핀", lockF="앞바퀴 잠김", lockR="뒷바퀴 잠김")


def lost(a, b, x):
    """이 코너에서 시간이 왜 달랐는지. a: 볼 랩, b: 비교할 랩, x: 둘의 차이. 느렸으면 느린 이유를, 빨랐으면 빠른 이유를 고른다."""
    z = 1 if x["dt"] >= 0 else -1
    out = []

    def add(v, lim, slow, fast):
        if v is not None and v * z >= lim:
            out.append((slow if z > 0 else fast).format(abs(round(v))))
    neg = lambda v: None if v is None else -v
    sub = lambda k: None if a.get(k) is None or b.get(k) is None else a[k] - b[k]
    if sub("bv") is not None and sub("bv") * z >= SLOWER and (x["dbrake"] or 0) * z > 0:      # 빠른 쪽이 더 느리게 들어왔다. "브레이크를 일찍 밟음"만 적으면, 빠른 채로 들어가 늦게 밟게 된다
        add(neg(sub("lf")), 15, "스로틀을 {}m 늦게 뗌", "스로틀을 {}m 일찍 뗌")
    else:
        add(x["dbrake"], 15, "브레이크를 {}m 일찍 밟음", "브레이크를 {}m 늦게 밟음")          # 신호가 1초에 10번이면 10m 안쪽은 구별되지 않는다
    if x["dbrake"] is None and bool(x["brake"]) != bool(x["brake2"]):           # 한쪽만 밟았다. 밟은 쪽이 느릴 때만 이유가 된다
        if bool(x["brake"]) == (z > 0):
            out.append("브레이크를 밟음(비교할 랩은 안 밟음)" if z > 0 else "브레이크를 안 밟음")
    add(neg(x["dv"]), 3, "최저 속도 {}km/h 낮음", "최저 속도 {}km/h 높음")
    add(x["dthr"], 15, "풀스로틀이 {}m 늦음", "풀스로틀이 {}m 빠름")
    p, q = a.get("gear"), b.get("gear")
    if p and q and p != q and not (x["dv"] is not None and abs(x["dv"]) >= 3 and (p < q) == (x["dv"] < 0)):      # 더 느리게 돌아서 낮은 기어가 된 것은 결과이지 이유가 아니다
        out.append(f"{q}단 대신 {p}단으로 나감")
    add(neg(x["dvex"]), 4, "탈출 속도 {}km/h 낮음", "탈출 속도 {}km/h 높음")
    add(sub("rs_out"), 1.5, "탈출에서 뒤가 더 미끄러짐", "탈출에서 뒤가 덜 미끄러짐")
    add(sub("us_mid"), 1, "앞이 더 밀림", "앞이 덜 밀림")
    add(sub("lift"), 1, "가속 중에 스로틀을 뗌", "스로틀을 떼지 않음")
    return out[:3]


def differ(a, b, dt):
    """코너 기록 두 개의 차이(lost에 넣을 모양)"""
    gap = lambda k: a[k] - b[k] if a.get(k) is not None and b.get(k) is not None else None
    b0, b1 = a.get("bk"), b.get("bk")
    return dict(dt=dt, brake=b0, brake2=b1, dbrake=b0 - b1 if b0 and b1 else None, dv=gap("vmin"), dthr=gap("thr"), dvex=gap("vex"))


def fade(rows, y):
    """같은 셋업을 오래 탄 타이어로 달릴 때 한 랩에 느려지는 시간(초). y: 랩의 시간. 새 타이어와 다섯 랩쯤 달린 타이어를 함께 봐야 안다.

    닳으면 거의 모든 코너가 느려지고, 뒤쪽 랩의 실수는 한두 코너만 느려진다. 그래서 랩 전체와 코너들의 중앙값 가운데 작은 쪽을 쓴다."""
    v = [(a, b, b["age"] - a["age"]) for a in rows for b in rows if a.get("age") is not None and b.get("age") is not None
         and b["age"] >= a["age"] + 3 and a["skey"] == b["skey"] and sum(b.get("wear") or [0]) > .4]
    S, tt = [], lambda r, i: ((r["corners"][i] or {}).get("tt") or 0) * y(r) / r["ms"]      # 코너의 시간도 y처럼 기름 몫을 뺀다
    for i in range(min((len(r["corners"]) for r in rows), default=0)):
        L = [(tt(b, i) / tt(a, i) - 1) * y(a) / n for a, b, n in v if tt(a, i) and tt(b, i)]
        if len(L) >= 3:
            S.append(A.median(L))
    return max(0.0, min(.2, A.median([(y(b) - y(a)) / n for a, b, n in v]), A.median(S))) if S else 0.0


def enough(L, i, c=None):
    """탈출 속도를 버린 통과가 아니라고 볼 가장 낮은 탈출 속도. c: 코너 지도의 이 코너. 뒤의 직선이 LONG 넘게 이 구간에 들어 있으면 가리지 않는다(이어진 코너까지 한 묶음이면 q가 마지막 코너의 정점이다)"""
    return -math.inf if c and c["b"] - c.get("q", c["p"]) >= LONG else A.median([r["corners"][i]["vex"] for r in L]) - 5


def best_pass(L, i, t, c=None):
    """이 코너를 가장 빨리 지난 랩. 탈출 속도를 버리고 이 구간만 빨랐던 통과는 뺀다(다음 구간에서 되갚는 시간이라서)."""
    v = enough(L, i, c)
    return min((r for r in L if r["corners"][i]["vex"] >= v), key=lambda r: t(r, i))


def middle(L, i):
    """랩 여러 개의 이 코너 기록을 중앙값 하나로"""
    C, out = [r["corners"][i] for r in L], {}
    for k in {k for c in C for k in c}:
        v = [c[k] for c in C if c.get(k) is not None]
        out[k] = A.median(v) if len(v) * 2 > len(C) else None
    g = [c.get("gear") for c in C]
    out["gear"] = next((x for x in g if x and g.count(x) * 2 > len(g)), None)      # 기어는 반이 넘는 랩이 쓴 것. 2단과 3단의 중간은 없다
    return out


def behind(rows, i, t, c=None):
    """이 코너에서 보통 랩의 시간과 가장 빨랐던 통과. 랩이 모자라면 None"""
    L = [r for r in rows if i < len(r["corners"]) and r["corners"][i]]
    return (L, A.median([t(r, i) for r in L]), best_pass(L, i, t, c)) if len(L) >= MIN else None


def driving(rows, i, t, c=None):
    """보통 랩이 가장 빨랐던 통과보다 잃는 시간과 그 이유. 뚜렷하지 않으면 None"""
    x = behind(rows, i, t, c)
    if not x:
        return None
    L, m, b = x
    d = m - t(b, i)
    if d < max(LOSS[0], LOSS[1] * m):
        return None
    slow = middle([r for r in L if r is not b and t(r, i) >= m], i)
    why = [x.split("(")[0] for x in lost(slow, b["corners"][i], differ(slow, b["corners"][i], d))]
    return dict(d=round(d, 3), why=why[:2]) if why else None      # 이유가 안 보이면 운전 탓으로 돌리지 않는다


def setup(rows, rest, i, cls, lev, w, like=None):
    """거의 매 랩 나오는 문제들. rest: 같은 차로 다른 셋업을 달린 랩, like: (rows, rest) 가운데 미끄럼을 한 가지 방법으로 잰 랩만(없으면 모두). 미끄럼은 그것끼리 견준다"""
    out = []
    for k, f in FIELD:
        k = k + cls if k[-1] == "_" else k
        ok, bad = lev[k]
        sev = lambda L: [max(0.0, (r["corners"][i][f] - ok) / (bad - ok)) for r in L if i < len(r["corners"]) and r["corners"][i] and r["corners"][i].get(f) is not None]
        a = sev(rows)
        p, b = map(sev, like if like and f[:2] in ("rs", "us") else (rows, rest))
        x, y, z = (sum(1 for v in L if v > HIT) for L in (a, b, p))
        n, m = len(a), len(b)
        if not n or n + m < MIN or x * 2 < n:
            continue
        only = len(p) >= MIN and m >= MIN and z * 2 >= len(p) and y <= .2 * m
        if n >= MIN and x * 3 >= n * 2 or (z + y) * 3 >= (len(p) + m) * 2 or only:      # 다른 셋업의 랩과 함께 셀 때는, 양쪽 다 견줄 수 있는 랩만 센다
            s = min(1.6, A.median(a))
            out.append(dict(k=k, f=f, name=WHAT[f], hit=x, of=n, sev=round(s, 2), only=only, also=m >= MIN and y * 2 >= m, w=w.get(k, 0) * s))
    out.sort(key=lambda x: -x["w"])
    return out


def ideal(rows, cmap, t, m=None):
    """코너마다 가장 빨랐던 통과를 이은 랩타임(초). m: 랩 수가 다른 두 셋업을 견줄 때, 그중 m랩만 달렸다면 나왔을 값"""
    tot = 0.0
    for i in range(len(cmap)):
        L = [r for r in rows if i < len(r["corners"]) and r["corners"][i]]
        if len(L) < max(MIN, m or 0):
            return None
        if m is None:
            tot += t(best_pass(L, i, t, cmap[i]), i)
        else:
            v, n = sorted(t(r, i) for r in L), len(L)
            tot += sum(x * comb(n - 1 - j, m - 1) for j, x in enumerate(v)) / comb(n, m)
    return tot


def split(rows, rest, cmap, lev, w, t, raw=None, like=None):
    """코너별 판정. 셋업 문제와 운전 문제가 한 코너에 같이 있을 수도 있다. raw: 타이어 마모를 빼지 않은 시간(최고 랩과 견줄 값에 쓴다), like: setup에 넘긴다

    spots: 지도에 쓸 코너마다의 전부. lose: 보통 랩이 가장 빨랐던 통과보다 잃는 시간(뚜렷하지 않아도 그대로)"""
    S, D, C = [], [], []
    for i, c in enumerate(cmap):
        o = dict(n=c["n"], cn=A.CLASS_NAME[c["c"]])
        s, d, x = setup(rows, rest, i, c["c"], lev, w, like), driving(rows, i, t, c), behind(rows, i, t, c)
        C.append(dict(o, setup=[{k: y[k] for k in ("f", "name", "hit", "of", "only", "also")} for y in s], drive=d, lose=round(max(0.0, x[1] - t(x[2], i)), 3) if x else None))
        if s:
            S.append(dict(o, **s[0], keys=[x["k"] for x in s]))
        if d:
            D.append(dict(o, **d))
    S.sort(key=lambda x: -x["w"])
    D.sort(key=lambda x: -x["d"])
    best, x = min((r["ms"] for r in rows), default=None), ideal(rows, cmap, raw or t)
    return dict(n=len(rows), need=max(0, MIN - len(rows)), setup=S, drive=D, spots=C, ideal=round(x, 3) if x else None, gain=round(best / 1000 - x, 3) if x and best / 1000 - x >= .001 else None)
