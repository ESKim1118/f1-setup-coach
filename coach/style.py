"""운전 스타일: 랩의 브레이크·스로틀·미끄럼에서 이 PC로 달리는 사람의 습관을 뽑는다. 이퀄과 논이퀄은 따로 본다."""
from .analyze import CLASS_NAME, CLASSES, median, quant
from .cause import fade
from .const import LIMIT

STEP = 5
LAST = 80           # 뒤 미끄럼과 랩 일정함은 최근 이만큼의 랩만 본다. 사람이나 습관이 바뀌면 따라가게
# (이름, 왼쪽 끝 말, 오른쪽 끝 말, 왼쪽 값, 오른쪽 값). 왼쪽·오른쪽 값은 막대의 양 끝이고, 제작자가 정한 어림값이다. 뒤 미끄럼은 차마다의 기준이 있으면 그것을 쓴다(slip)
AXES = dict(
    brake=("브레이크", "부드럽게", "한 번에 세게", 45, 5),
    trail=("코너 진입", "떼고 들어감", "밟고 들어감", 10, 90),
    thr=("탈출 가속", "천천히", "빠르게", 70, 10),
    slide=("뒤 미끄럼", "거의 없음", "많이 흘림", 3, 9),
    even=("랩 일정함", "들쭉날쭉", "일정함", 1.0, .1),
)


def measure(tr):
    """한 랩의 거리별 기록(5m 간격) → 습관 수치"""
    if not tr or not tr.get("v"):
        return None
    v, th, br, sf = tr["v"], tr["th"], tr["br"], tr["sf"]
    n = len(v)
    up, peak, trail, pw, coast, i = [], [], [], [], 0, 0
    while i < n:
        if br[i] > .05:
            j = i
            while j < n and br[j] > .05:
                j += 1
            p = max(br[i:j])
            if v[i] > 120 and p > .3 and j - i >= 4:
                peak.append(p)
                up.append(next(q for q in range(i, j) if br[q] >= .9 * p) * STEP - i * STEP)
                trail.append(sum(1 for q in range(i, j) if sf[q] > 1.2) * STEP)
                a = next((q for q in range(j, min(n, j + 60)) if th[q] > .2), None)      # 다시 밟기 시작 → 끝까지
                b = next((q for q in range(a, min(n, a + 60)) if th[q] > .9), None) if a is not None else None
                if b is not None:
                    pw.append((b - a) * STEP)
            i = j
        else:
            if th[i] < .05 and v[i] > 60:
                coast += STEP
            i += 1
    if len(up) < 2:
        return None
    r = lambda x: round(x, 2)
    return dict(brake=r(median(up)), peak=r(median(peak)), trail=r(median(trail)), thr=r(median(pw)) if pw else None, coast=r(coast / len(up)))


def place(k, x):
    """막대 위 자리 0(왼쪽)~1(오른쪽)"""
    a, b = AXES[k][3:]
    return round(max(0.0, min(1.0, (x - a) / (b - a))), 2)


def word(k, p):
    return AXES[k][1] if p < .35 else AXES[k][2] if p > .65 else "중간"


SAY = dict(       # (이어질 때, 끝맺을 때)
    brake=(("브레이크를 부드럽게 밟고", "브레이크를 부드럽게 밟는 편입니다."), ("브레이크를 한 번에 세게 밟고", "브레이크를 한 번에 세게 밟는 편입니다.")),
    trail=(("브레이크를 떼고 코너에 들어가고", "브레이크를 떼고 코너에 들어가는 편입니다."), ("브레이크를 밟은 채 코너에 들어가고", "브레이크를 밟은 채 코너에 들어가는 편입니다.")),
    thr=(("탈출에서 천천히 밟고", "탈출에서 천천히 밟는 편입니다."), ("탈출에서 빨리 밟고", "탈출에서 빨리 밟는 편입니다.")),
    slide=(("뒤를 거의 안 흘리고", "뒤를 거의 안 흘리는 편입니다."), ("뒤를 흘리며 타고", "뒤를 흘리며 타는 편입니다.")),
    even=(("랩마다 차이가 크고", "랩마다 차이가 큰 편입니다."), ("랩이 일정하고", "랩이 일정한 편입니다.")),
)


def headline(P):
    """가장 뚜렷한 특징 두 개를 한 문장으로"""
    top = sorted((k for k in P if abs(P[k] - .5) > .15), key=lambda k: -abs(P[k] - .5))[:2]
    if not top:
        return "한쪽으로 치우치지 않은 고른 스타일입니다."
    top.sort(key=list(AXES).index)
    return ", ".join(SAY[k][P[k] > .5][k == top[-1]] for k in top)


def tips(P, setup=None):
    """setup: 빨랐던 셋업의 평균. 이미 끝까지 올린 항목은 권하지 않는다"""
    hi, lo = (lambda k: P.get(k, .5) > .65), (lambda k: P.get(k, .5) < .35)
    out = []
    if hi("slide") or hi("thr") and P.get("slide", 0) > .4:
        out.append("탈출이 흔들리기 쉽습니다. 리어 안티롤바는 낮게, 프론트 안티롤바는 높게.")
    if hi("trail"):
        out.append("진입 때 뒤가 흔들리면 오프 스로틀 디프를 높게.")
    if lo("slide"):
        out.append("뒤에 여유가 있습니다." + ("" if setup and setup["RA"] >= LIMIT["RA"][1] else " 앞이 안 돌면 리어 안티롤바를 높게."))      # 프론트 윙은 대부분 끝까지 올려 쓴다
    if lo("thr"):
        out.append("뒤가 안정된 셋업이면 더 일찍 밟을 수 있습니다.")
    if lo("even"):
        out.append("셋업마다 3~4랩을 달리면 추천이 정확해집니다.")
    return out[:3]


def alike(r):
    """기록을 서로 견줘도 되는 랩끼리의 묶음: 같은 트랙, 차, 퀄리/레이스, 셋업, 타이어 종류"""
    return r["track"], r["car"], r["purpose"], r["skey"], r.get("tyre")


def times(L):
    """같은 셋업으로 달린 랩들의 기록(ms). 레이스는 기름이 줄고 타이어가 닳으면서 달라지는 만큼을 뺀다. 사람이 들쭉날쭉한 것만 남게"""
    if L[0]["purpose"] != "race":
        return [r["ms"] for r in L]
    dry = lambda r: r["ms"] - 30 * (r.get("fuel0") or 0)      # 기름 1kg에 0.03초
    f = fade(L[-40:], lambda r: dry(r) / 1000) * 1000
    return [dry(r) - f * (r.get("age") or 0) for r in L]


def slip(rows, lev=None):
    """저속·중속 탈출에서 뒤가 흐르는 각도(°, 덜 흐르는 코너부터 60%째)와 막대 위 자리. 자리는 그 차의 기준에 견준다: 0.5 괜찮은 각도의 끝, 1 나쁜 각도

    lev: 차 → 추천에 쓰는 기준 {수치: (괜찮음, 나쁨)}. 없으면 AXES의 양 끝을 쓴다"""
    C = [(r["car"], c) for r in rows[-LAST:] for c in r["corners"] if c and c.get("rs_out") is not None and c["vmin"] < 200]
    if not C:
        return None, None
    v = round(quant([c["rs_out"] for _, c in C], .6), 1)
    if not lev:
        return v, place("slide", v)
    x, L = [], {car: lev(car) for car in {car for car, _ in C}}
    for car, c in C:
        ok, bad = L[car]["out_slow" if c["vmin"] < 120 else "out_mid"]
        x.append(.5 + .5 * (c["rs_out"] - ok) / (bad - ok))
    return v, round(max(0.0, min(1.0, quant(x, .6))), 2)


def summary(rows, groups, lev=None):
    """rows: 깨끗한 랩(달린 차례로), groups: 셋업별 묶음(같은 종류의 차만). lev: slip에 쓰는 차의 기준"""
    S = [r["sums"]["st"] for r in rows if r["sums"].get("st")][-80:]
    val = {}
    for k in ("brake", "trail", "thr"):
        x = [s[k] for s in S if s.get(k) is not None]
        if x:
            val[k] = round(median(x), 1)
    v, at = slip(rows, lev)
    if v is not None:
        val["slide"] = v
    by = {}
    for r in rows:
        by.setdefault(alike(r), []).append(r)
    sp, loss, spots = [], {c: [] for c in CLASSES}, {}
    for L in by.values():
        t = times(L)
        best = min(t)
        L, t = [r for r, x in zip(L, t) if x <= best * 1.03], [x for x in t if x <= best * 1.03]
        if len(L) < 3:
            continue
        sp.append((quant(t, .75) - quant(t, .25)) / best * 100)
        for i in range(min(len(r["corners"]) for r in L)):
            c = [r["corners"][i] for r in L]
            if all(c):
                d = (median([q["tt"] for q in c]) - min(q["tt"] for q in c)) / 1000
                v = median([q["vmin"] for q in c])
                loss["slow" if v < 120 else "mid" if v < 200 else "fast"].append(d)
                spots.setdefault(L[0]["track"], {}).setdefault(i, []).append(d)
    x = steady(rows)[0]                             # 추천 저울과 같은 숫자. 랩이 적으면 셋업마다의 폭으로 대신한다
    if sp or x is not None:
        val["even"] = x if x is not None else round(median(sp), 2)
    P = {k: at if k == "slide" else place(k, v) for k, v in val.items()}
    units = dict(brake="m 만에 최대", trail="m 밟고 들어감", thr="m 만에 풀스로틀", slide="°", even="% 차이")
    ls = [dict(k=c, name=CLASS_NAME[c], d=round(sum(v) / len(v), 3), n=len(v)) for c, v in loss.items() if len(v) >= 2]
    ls = [x for x in ls if x["d"] >= .005]
    ls.sort(key=lambda x: -x["d"])
    return dict(laps=len(rows), sets=len(groups), tracks=len({r["track"] for r in rows}), val=val,
                axes=[dict(k=k, name=a[0], lo=a[1], hi=a[2], p=P.get(k), word=word(k, P[k]) if k in P else None,
                           v=f"{val[k]:g}{units[k]}" if k in P else None) for k, a in AXES.items()],
                head=headline(P) if P else None, tips=tips(P), loss=ls,
                spots={t: sorted(((i, round(median(v), 3)) for i, v in d.items()), key=lambda x: -x[1])[:3] for t, d in spots.items()})


LEAN = (-.5, .3)    # 주행으로 정하는 저울의 끝. 그 너머(양 끝)는 설정에서 직접 옮길 때만 간다
FULL = 20           # 깨끗한 랩이 이만큼 쌓여야 다 반영한다. 그 전에는 가운데 쪽에 머문다
HOLD = .12          # 저울 자리(0.1 단위)는 계산한 값이 쓰던 자리에서 이만큼 벗어나야 옮긴다. 습관이 그대로인데 왔다 갔다 하지 않게


def steady(rows):
    """랩이 얼마나 일정한지(%)와 거기에 쓴 랩 수. 같은 셋업으로 달린 가까운 두 랩(바로 앞이나 그 앞 랩)의 기록 차이를 최근 랩 모두에서 모아 평균을 낸다.

    셋업 하나의 랩 서너 개만 보면 랩 하나에 값이 크게 바뀐다. 그래서 다 모아서 보고, 랩이 10개가 안 되면 쓰지 않는다. 큰 차이 다섯에 하나는 실수로 보고 뺀다.
    가까운 랩만 견주므로, 오래 달린 셋업 하나가 값을 정하지 않고 조금씩 빨라지거나 느려진 것도 들쭉날쭉한 것으로 세지 않는다."""
    by = {}
    for r in rows[-LAST:]:
        by.setdefault(alike(r), []).append(r)
    gap, n = [], 0
    for L in by.values():
        t = times(L)
        best = min(t)
        t = [x for x in t if x <= best * 1.03]
        if len(t) >= 2:
            n += len(t)
            gap += [abs(a - b) / best * 100 for q in (1, 2) for a, b in zip(t, t[q:])]
    if n < 10:
        return None, n
    gap = sorted(gap)[:max(1, round(len(gap) * .8))]
    return round(1.71 * sum(gap) / len(gap), 2), n      # 1.71배: 스타일 막대의 눈금(가운데 절반이 퍼진 폭)에 맞춘다


def blown(rows):
    """최근 랩 가운데 크게 실수한 랩의 몫: 스핀처럼 한두 코너에서 랩타임의 3% 넘게 잃은 랩.

    전체가 고르게 느린 랩은 배터리를 채우는 등 일부러 천천히 달린 것으로 보고 세지 않는다."""
    rows, by, n = rows[-LAST:], {}, 0
    for r in rows:
        by.setdefault(alike(r), []).append(r)
    for L in by.values():
        t = times(L)
        a, best = min(zip(t, range(len(t))))
        for r, x in zip(L, t):
            if x > a * 1.03:
                g = sorted((p["tt"] - q["tt"] for p, q in zip(r["corners"], L[best]["corners"]) if p and q), reverse=True)
                n += sum(g[:2]) > .65 * (x - a)
    return n / max(1, len(rows))


def lean(rows, prev=None, lev=None):
    """이 사람의 주행으로 정한 추천 저울의 자리(-: 안정, +: 속도)와 그 까닭. rows: 깨끗한 랩(달린 차례로), prev: 지금까지 쓰던 자리

    랩마다 차이가 크거나, 크게 실수한 랩이 잦거나, 보통 코너에서 뒤가 그 차의 괜찮은 각도를 넘게 흐르면 안정 쪽으로, 랩이 일정하면 속도 쪽으로 조금 간다.
    뒤를 덜 흘린다는 것만으로는 속도 쪽으로 가지 않는다. 어느 쪽인지 애매하면 안정 쪽이 되게 속도 쪽은 덜 간다."""
    at, (sp, n) = slip(rows, lev)[1], steady(rows)
    s = 0.0 if at is None else max(0.0, at - .5)
    e = 0.0 if sp is None else (.5 - place("even", sp)) * min(1.0, n / FULL)              # -: 랩이 일정함, +: 들쭉날쭉함
    m = 2.5 * blown(rows)                                    # 다섯에 하나를 크게 실수하면 나머지 랩이 일정해도 가운데, 더 잦으면 안정 쪽
    u = s + min(.5, e + m)                                   # +: 불안정하게 타는 쪽
    raw = max(LEAN[0], min(LEAN[1], -.8 * u if u > 0 else -.6 * u)) * min(1.0, len(rows) / FULL)
    v = round(raw * 10) / 10 + 0.0
    if prev is not None and v != prev and abs(raw - prev) < HOLD and raw not in LEAN:      # 끝까지 갔으면 바로 옮긴다
        v = prev
    W = ((e, "랩마다 차이가 큼"), (m, "크게 실수한 랩이 있음"), (s, "뒤가 자주 미끄러짐")) if v < 0 else ((-e, "랩이 일정함"),) if v > 0 else ()      # 그쪽으로 민 만큼과 까닭
    return dict(v=v, why=[w for x, w in W if x > min(.05, .99 * max(x for x, _ in W))], laps=len(rows))
