"""운전 스타일: 랩의 브레이크·스로틀·미끄럼에서 이 PC로 달리는 사람의 습관을 뽑는다. 이퀄과 논이퀄은 따로 본다."""
from .analyze import CLASS_NAME, CLASSES, median, quant

STEP = 5
# (이름, 왼쪽 끝 말, 오른쪽 끝 말, 왼쪽 값, 오른쪽 값). 왼쪽·오른쪽 값은 막대의 양 끝이고, 제작자가 정한 어림값이다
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


def tips(P):
    hi, lo = (lambda k: P.get(k, .5) > .65), (lambda k: P.get(k, .5) < .35)
    out = []
    if hi("slide") or hi("thr") and P.get("slide", 0) > .4:
        out.append("탈출이 흔들리기 쉽습니다. 리어 안티롤바는 낮게, 리어 윙은 높게.")
    if hi("trail"):
        out.append("진입 때 뒤가 흔들리면 오프 스로틀 디프를 높게.")
    if lo("slide"):
        out.append("뒤에 여유가 있습니다. 앞이 안 돌면 프론트 윙을 높게.")
    if lo("thr"):
        out.append("뒤가 안정된 셋업이면 더 일찍 밟을 수 있습니다.")
    if lo("even"):
        out.append("셋업마다 3~4랩을 달리면 추천이 정확해집니다.")
    return out[:3]


def summary(rows, groups):
    """rows: 깨끗한 랩, groups: 셋업별 묶음(같은 종류의 차만)"""
    S = [r["sums"]["st"] for r in rows if r["sums"].get("st")][-80:]
    val = {}
    for k in ("brake", "trail", "thr"):
        x = [s[k] for s in S if s.get(k) is not None]
        if x:
            val[k] = round(median(x), 1)
    x = [c["rs_out"] for r in rows[-80:] for c in r["corners"] if c and c.get("rs_out") is not None and c["vmin"] < 200]
    if x:
        val["slide"] = round(quant(x, .6), 1)
    by = {}
    for r in rows:
        by.setdefault((r["track"], r["car"], r["purpose"], r["skey"]), []).append(r)
    sp, loss, spots = [], {c: [] for c in CLASSES}, {}
    for L in by.values():
        best = min(r["ms"] for r in L)
        L = [r for r in L if r["ms"] <= best * 1.03]
        if len(L) < 3:
            continue
        t = [r["ms"] for r in L]
        sp.append((quant(t, .75) - quant(t, .25)) / best * 100)
        for i in range(min(len(r["corners"]) for r in L)):
            c = [r["corners"][i] for r in L]
            if all(c):
                d = (median([q["tt"] for q in c]) - min(q["tt"] for q in c)) / 1000
                v = median([q["vmin"] for q in c])
                loss["slow" if v < 120 else "mid" if v < 200 else "fast"].append(d)
                spots.setdefault(L[0]["track"], {}).setdefault(i, []).append(d)
    if sp:
        val["even"] = round(median(sp), 2)
    P = {k: place(k, v) for k, v in val.items()}
    units = dict(brake="m 만에 최대", trail="m 밟고 들어감", thr="m 만에 풀스로틀", slide="°", even="% 차이")
    ls = [dict(k=c, name=CLASS_NAME[c], d=round(sum(v) / len(v), 3), n=len(v)) for c, v in loss.items() if len(v) >= 2]
    ls = [x for x in ls if x["d"] >= .005]
    ls.sort(key=lambda x: -x["d"])
    return dict(laps=len(rows), sets=len(groups), tracks=len({r["track"] for r in rows}), val=val,
                axes=[dict(k=k, name=a[0], lo=a[1], hi=a[2], p=P.get(k), word=word(k, P[k]) if k in P else None,
                           v=f"{val[k]:g}{units[k]}" if k in P else None) for k, a in AXES.items()],
                head=headline(P) if P else None, tips=tips(P), loss=ls,
                spots={t: sorted(((i, round(median(v), 3)) for i, v in d.items()), key=lambda x: -x[1])[:3] for t, d in spots.items()})
