"""지금 셋업의 문제를 점수로 바꾸고, 가장 도움이 될 한두 칸을 고른다."""
from .const import GROUP, KEYS, LIMIT, NAME, RACE_KEYS, STEP, fmt
from .model import IDX, N, NOISE, PRIOR

# (괜찮음, 나쁨). 중속 탈출은 게임에서 잰 값(4.5~5.3도 안정, 8.5도 불안) 기준, 나머지는 그에 맞춘 시작 값이고 기록이 쌓이면 맞춰진다
LEVEL = dict(out_slow=(6.5, 10), out_mid=(5.5, 8.5), out_fast=(4.5, 7), in_rear=(6, 9), in_us=(1.5, 4), mid_us_slow=(1.5, 4), mid_us_mid=(1.5, 4),
             mid_us_fast=(1.5, 3.5), spin=(.15, .7), lockF=(.1, .5), lockR=(.1, .4), tf=(102, 115), tr=(104, 118),
             brk=(2, 8), top=(1, 6))      # 이 둘은 트랙마다 달라서, 느낌에서 골랐을 때만 "부족한 양"으로 쓴다
CHOSEN = ("brk", "top")
LABEL = dict(out_slow="저속 탈출에서 뒤가 미끄러짐", out_mid="중속 탈출에서 뒤가 미끄러짐", out_fast="고속에서 뒤가 미끄러짐",
             in_rear="진입 때 뒤가 불안", in_us="진입 때 앞이 안 돎", mid_us_slow="저속 코너에서 앞이 밀림",
             mid_us_mid="중속 코너에서 앞이 밀림", mid_us_fast="고속 코너에서 앞이 밀림", spin="탈출 때 휠스핀", lockF="앞바퀴 잠김", lockR="뒷바퀴 잠김",
             tf="앞 타이어 과열", tr="뒤 타이어 과열", wearF="앞 타이어가 더 빨리 닳음", wearR="뒤 타이어가 더 빨리 닳음", brk="브레이크가 밀림", top="최고 속도 부족")
CURE = dict(out_slow="저속 코너 탈출에서 뒤가 미끄러지는 것을 줄입니다.", out_mid="중속 코너 탈출에서 뒤가 미끄러지는 것을 줄입니다.",
            out_fast="고속 코너에서 뒤가 미끄러지는 것을 줄입니다.", in_rear="코너 들어갈 때 뒤가 불안한 것을 줄입니다.",
            in_us="코너 들어갈 때 앞이 더 잘 돌게 합니다.", mid_us_slow="저속 코너에서 앞이 덜 밀리게 합니다.",
            mid_us_mid="중속 코너에서 앞이 덜 밀리게 합니다.",
            mid_us_fast="고속 코너에서 앞이 덜 밀리게 합니다.", spin="탈출 때 휠스핀을 줄입니다.", lockF="앞바퀴 잠김을 줄입니다.",
            lockR="뒷바퀴 잠김을 줄입니다.", tf="앞 타이어 온도를 낮춥니다.", tr="뒤 타이어 온도를 낮춥니다.",
            wearF="앞 타이어 마모를 줄입니다.", wearR="뒤 타이어 마모를 줄입니다.",
            brk="제동 거리를 줄입니다.", top="최고 속도가 실제로 오르는지 시험합니다.")
SHORT = dict(out_slow="저속 탈출 안정", out_mid="중속 탈출 안정", out_fast="고속 코너 안정", in_rear="진입 때 뒤 안정", in_us="진입 때 앞이 더 돎",
             mid_us_slow="저속에서 앞이 더 돎", mid_us_mid="중속에서 앞이 더 돎", mid_us_fast="고속에서 앞이 더 돎", spin="휠스핀 줄이기", lockF="앞바퀴 잠김 줄이기",
             lockR="뒷바퀴 잠김 줄이기", tf="앞 타이어 온도 낮추기", tr="뒤 타이어 온도 낮추기", wearF="앞 타이어 마모 줄이기", wearR="뒤 타이어 마모 줄이기",
             brk="제동 거리 줄이기", top="최고 속도 올리기 시험")
UNIT = dict(out_slow="°", out_mid="°", out_fast="°", in_rear="°", in_us="°", mid_us_slow="°", mid_us_mid="°", mid_us_fast="°", spin="초", brk="m", top="km/h",
            lockF="초", lockR="초", tf="℃", tr="℃", wearF="%", wearR="%", lap="초")
CORNER_KEY = dict(out_slow=("rs_out", ("slow",)), out_mid=("rs_out", ("mid",)), out_fast=("rs_out", ("fast",)),
                  in_rear=("rs_in", None), in_us=("us_in", None), mid_us_slow=("us_mid", ("slow",)), mid_us_mid=("us_mid", ("mid",)),
                  mid_us_fast=("us_mid", ("fast",)), spin=("spin", None), lockF=("lockF", None), lockR=("lockR", None))
WEIGHT = {
    "quali": dict(out_slow=.9, out_mid=1.0, out_fast=.9, in_rear=.7, in_us=.6, mid_us_slow=.4, mid_us_mid=.45, mid_us_fast=.55, spin=.4, brk=.7, top=.7,
                  lockF=.4, lockR=.5, tf=.15, tr=.15, wearF=0, wearR=0, lap=1.0),
    "race": dict(out_slow=1.3, out_mid=1.4, out_fast=1.2, in_rear=.95, in_us=.4, mid_us_slow=.25, mid_us_mid=.3, mid_us_fast=.35, spin=.7, brk=.7, top=.7,
                 lockF=.4, lockR=.6, tf=.3, tr=.4, wearF=.5, wearR=.7, lap=.6),
}
STABLE = {"out_slow", "out_mid", "out_fast", "in_rear", "spin", "lockR"}
SPEEDY = {"in_us", "mid_us_slow", "mid_us_mid", "mid_us_fast", "lap"}
MOVES = dict(FW=(-4, -2, 2, 4), RW=(-6, -4, -2, 2, 4, 6), on=(-4, -2, 2, 4), off=(-3, -2, -1, 1, 2, 3), FS=(-8, -4, 4, 8),
             RS=(-10, -5, 5, 10), FA=(-3, -2, -1, 1, 2, 3), RA=(-4, -3, -2, -1, 1, 2, 3, 4), FRH=(-1, 1, 2), RRH=(-2, -1, 1),
             BB=(-2, -1, 1, 2), FT=(-2, -1, 1, 2), RT=(-2, -1, 1, 2))
TURN = {"FW", "RW", "off", "RS", "FA", "RA", "FRH", "RRH"}
COST = dict(FRH=.09, RRH=.09, BB=.03, FS=.03, on=.03)      # 차고는 바닥이 닿을 수 있어 마지막에
# 느낌 버튼: 묶음 → [(이름표, 버튼 글자, 해당 수치)]
FEEL_GROUPS = [
    ("뒤가 불안함", [("rear_in", "브레이킹·진입", ("in_rear",)), ("rear_slow", "저속 탈출", ("out_slow",)), ("rear_mid", "중속 탈출", ("out_mid",)),
                ("rear_fast", "고속 코너", ("out_fast",))]),
    ("앞이 안 돎", [("us_in", "진입", ("in_us",)), ("us_slow", "저속", ("mid_us_slow",)), ("us_mid", "중속", ("mid_us_mid",)), ("us_fast", "고속", ("mid_us_fast",))]),
    ("브레이크", [("brake", "밀림(잘 안 섬)", ("brk",)), ("lock", "앞바퀴 잠김", ("lockF",)), ("lockR", "뒷바퀴 잠김", ("lockR",))]),
    ("속도", [("top", "최고 속도 올리기", ("top",)), ("slow", "안정적인데 느림", ())]),
    ("타이어", [("wearF", "앞이 빨리 닳음", ("wearF", "tf")), ("wear", "뒤가 빨리 닳음", ("wearR", "tr"))]),
]
FEEL = {k: (f"{g}: {n}", ms) for g, L in FEEL_GROUPS for k, n, ms in L}
FEEL["good"] = ("이 셋업 좋음", ())
# 예전 버튼 → 새 버튼
OLD_FEEL = dict(us=("us_in", "us_slow", "us_mid"), rear_out=("rear_slow", "rear_mid"))


def felt_metrics(feels):
    return {k for f in feels if f in FEEL for k in FEEL[f][1]}


def severity(k, v, lev, m):
    if v is None:
        return 0.0
    if k in ("wearF", "wearR"):
        other = m.get("wearR" if k == "wearF" else "wearF")
        return max(0.0, min(1.5, (v / other - 1.12) / .4)) if other and other > .05 else 0.0
    ok, bad = lev[k]
    x = (v - ok) / (bad - ok)
    return 0.0 if x <= 0 else min(1.6, x)


def weights(purpose, bias, slack=0.0, felt=()):
    """bias: -1(안정) ~ +1(속도). felt: 직접 고른 문제는 먼저 본다."""
    w = dict(WEIGHT[purpose])
    for k in felt:
        w[k] = max(w[k], .5) * 3
    for k in w:
        if k in STABLE:
            w[k] *= 1 - .4 * bias
        elif k in SPEEDY:
            w[k] *= (1 + .4 * bias) * (1 + slack)
    return w


def apply_feel(m, feels, lev):
    """느낌 버튼은 신호가 못 잡은 문제를 '꽤 나쁨'으로 올려 준다."""
    m = {k: v for k, v in m.items() if k not in CHOSEN}
    for f in feels:
        for k in FEEL[f][1] if f in FEEL else ():
            if k in lev:
                ok, bad = lev[k]
                m[k] = max(m.get(k, 0), ok + .7 * (bad - ok))
            elif k in ("wearF", "wearR"):              # 마모는 앞뒤 비율로 본다
                o = "wearR" if k == "wearF" else "wearF"
                m.setdefault(o, 1.0)
                m[k] = max(m.get(k, 0), m[o] * 1.4)
    if "slow" in feels:                                # 안정적이라고 했으니 안 고른 안정성 문제는 접어 둔다
        for k in STABLE - felt_metrics(feels):
            if k in m:
                m[k] = min(m[k], .85 * lev[k][0])
    if feels == {"good"}:
        for k in lev:
            if k in m:
                m[k] = min(m[k], lev[k][0] + .3 * (lev[k][1] - lev[k][0]))
    return m


def slackness(m, lev):
    """탈출 안정성에 남은 여유(0~1)"""
    ks = [k for k in ("out_slow", "out_mid", "out_fast") if k in m]
    if not ks or max(severity(k, m[k], lev, m) for k in ks) > .35:
        return 0.0
    v = [min(.4, (lev[k][0] - m[k]) / lev[k][0]) for k in ks]
    return max(0.0, min(1.0, 3.5 * sum(v) / len(v)))


def near(k, v, lev):
    """기준에 가까운 항목만 '더 나빠지지 않게' 챙긴다(기준에서 멀면 0)"""
    return max(0.0, min(1.0, (v / lev[k][0] - .7) / .3)) if k in lev else 0.0


class Advisor:
    def __init__(self, model, lev=None):
        self.model, self.lev = model, lev or LEVEL

    def score(self, m, w):
        return sum(w[k] * severity(k, m.get(k), self.lev, m) for k in w if k != "lap")

    def after(self, B, m, x):
        """x칸 바꾼 뒤 예상 수치"""
        out, d, s = dict(m), {}, {}
        for k, v in m.items():
            if k in B:
                mu, sd = B[k].predict(x)
                out[k] = v + mu
                d[k], s[k] = mu, sd
        lap = B["lap"].predict(x)
        d["lap"], s["lap"] = lap
        return out, d, s

    def pick(self, car, purpose, setup, m, bias=0.0, gap=0.0, slack=0.0, anchor=None, keys=None, skip=(), count=2,
             race_m=None, tried=(), envelope=None, felt=()):
        """바꿀 항목을 하나씩 고른다. 돌려주는 값: [(항목, 칸, 점수 이득, 변화, 오차)]"""
        B = self.model.car(car)
        w = weights(purpose, bias, slack * min(1.0, max(0.0, gap) / .3), felt)
        wr = weights("race", bias) if race_m else None
        keys = [k for k in (keys or KEYS) if k not in skip]
        cur, mm, rm, out = dict(setup), dict(m), dict(race_m or {}), []
        felt, todo = set(felt) & set(m), set(felt) & set(m)      # todo: 고른 문제 중 아직 손대지 않은 것
        left0 = set(felt)
        push = max((severity(q, m.get(q), self.lev, m) for q in ("in_us", "mid_us_slow", "mid_us_mid", "mid_us_fast")), default=0) > .6
        sev = lambda q, M_: severity(q, M_.get(q), self.lev, M_)

        def helps(q, k, n, a, d, s):
            """이 변경이 고른 문제 q를 실제로 줄이나. 원래 관계가 있는 항목만 인정한다(우연히 배운 값은 빼고)."""
            pr = PRIOR[q].get(k)
            if not pr:
                return False
            if q in CHOSEN:                            # 효과가 아직 불확실한 것은 맞는 방향이면 시험할 가치가 있다
                return pr[0] * n < 0 and d[q] < .5 * s[q] and (.8 * s[q] - d[q]) / (self.lev[q][1] - self.lev[q][0]) > .04
            if pr[0] * n > 0 and d[q] > -2 * s[q]:     # 알려진 방향과 반대로 배운 것은 근거가 뚜렷할 때만
                return False
            return sev(q, mm) - sev(q, a) > .04

        for step in range(count):
            base = self.score(rm, wr) * .6 if wr else 0
            best = None
            used = {k for k, *_ in out}
            for k in keys:
                if k in used or (out and GROUP[k] == GROUP[out[0][0]] and GROUP[k] != "arb"):
                    continue
                lo, hi = LIMIT[k]
                for n in MOVES[k]:
                    v = cur[k] + n * STEP[k]
                    if not lo <= v <= hi:
                        continue
                    x = [0.0] * N
                    x[IDX[k]] = n
                    a, d, s = self.after(B, mm, x)
                    if todo and not any(helps(q, k, n, a, d, s) for q in todo):
                        continue
                    if any(q in felt and PRIOR[q].get(k, (0,))[0] * n > 0 and d[q] > -1.5 * s[q] for q in CHOSEN) and not any(
                            helps(q, k, n, a, d, s) for q in felt):
                        continue                       # 최고 속도를 원하는데 윙을 더 세우는 식의 거꾸로 된 변경은 확실히 배웠을 때만
                    if felt and not todo and any((d[q] > 0 if q in CHOSEN else sev(q, a) - sev(q, mm) > .02) for q in felt) \
                            and not any(helps(q, k, n, a, d, s) for q in felt):
                        continue                       # 덤으로 고르는 것이 고른 문제를 되돌리면 안 된다
                    g = base
                    for q in w:                        # 고른 문제가 있으면 다른 문제의 개선은 덤으로만, 악화는 그대로 센다
                        if q != "lap":
                            dv = sev(q, mm) - sev(q, a)
                            g += w[q] * dv * (.3 if felt and q not in felt and dv > 0 else 1)
                    if wr:
                        ra, _, _ = self.after(B, rm, x)
                        g -= .6 * self.score(ra, wr)
                    g -= w["lap"] * d["lap"] / .12
                    # 괜찮은 항목이 나빠지는 쪽도 조금은 센다 + 확신 없는 큰 변화는 깎는다
                    g -= .22 * sum(w[q] * near(q, mm[q], self.lev) * d[q] / (self.lev[q][1] - self.lev[q][0]) for q in d if q in self.lev)
                    g -= .10 * sum(w[q] * s[q] / (self.lev[q][1] - self.lev[q][0]) for q in s if q in self.lev)
                    for q in CHOSEN:                   # 아직 모르는 효과는 직접 해 보고 배우도록 시험 값을 쳐 준다
                        if q in mm and PRIOR[q].get(k, (0,))[0] * n < 0:
                            g += w[q] * min(.8 * s[q], 1.0) / (self.lev[q][1] - self.lev[q][0])
                    g -= COST.get(k, .015) + .012 * abs(n) / max(MOVES[k])
                    if anchor and gap > .1:            # 내가 빨랐던 셋업 쪽이면 가산(안정성에 여유가 있을 때 더)
                        far = (anchor[k] - cur[k]) / STEP[k]
                        if far * n > 0 and abs(far) >= 1 and abs(n) <= abs(far) + 1:
                            g += (.10 + .30 * slack) * min(1, gap / .35) * min(1.0, abs(n) / max(2, abs(far) * .4)) * (1 if k in TURN else .25)
                    if slack and gap > .1:             # 안정적인데 느리면 앞이 더 도는 쪽을 산다
                        if k == "RW" and n < 0:        # 윙은 직선 속도에 손해가 없었고(측정) 안정감의 바탕이라 나중에 뺀다
                            g -= .15
                        g -= 1.6 * slack * min(1, gap / .3) * (.5 * d.get("mid_us_slow", 0) + .5 * d.get("mid_us_mid", 0) + .6 * d.get("in_us", 0))
                    if envelope:                       # 정해 둔 범위를 벗어날수록 조심한다
                        lo2, hi2 = envelope[k]
                        out0, out1 = max(lo2 - cur[k], cur[k] - hi2, 0), max(lo2 - v, v - hi2, 0)
                        g -= .30 * (out1 - out0) / STEP[k] / max(MOVES[k])
                    if (k, (n > 0)) in tried:
                        g -= .25
                    if best is None or g > best[2]:
                        best = (k, n, g, d, s, a)
            if not best and todo and out:              # 남은 문제를 풀 항목이 없으면 나머지에서 고른다
                todo = set()
                continue
            if not best or best[2] < (-.3 if todo else (.04 if slack > .3 and (gap > .12 or push) else .09) if not out else max(.07, .3 * out[0][2]) if not felt else .03):
                break
            k, n, g, d, s, a = best
            out.append((k, n, g, d, s))
            cur[k] = round(cur[k] + n * STEP[k], 1)
            left0 = {q for q in left0 if not helps(q, k, n, a, d, s)}
            todo &= left0
            mm = a
            if wr:
                x = [0.0] * N
                x[IDX[k]] = n
                rm = self.after(B, rm, x)[0]
        self.left = left0
        return out

    def explain(self, car, purpose, setup, m, p, bias=0.0, slack=0.0, gap=0.0, anchor=None, real=None, felt=()):
        """고른 항목 하나를 말로 푼다."""
        k, n, g, d, s = p
        w = weights(purpose, bias, 0.0, felt)
        gain, loss = [], []
        for q, dv in d.items():
            if q not in self.lev and q not in ("wearF", "wearR"):
                continue
            a, b = severity(q, m.get(q), self.lev, m), severity(q, m.get(q, 0) + dv, self.lev, {**m, q: m.get(q, 0) + dv})
            span = (self.lev[q][1] - self.lev[q][0]) if q in self.lev else 1
            if a - b > .02 and w[q] > 0:
                gain.append((w[q] * (a - b), q, dv))
            elif dv > .06 * span and w[q] > 0:
                loss.append((w[q] * dv / span, q, dv))
        for q in CHOSEN:                               # 효과가 확실하지 않아도 이것 때문에 골랐다면 그렇게 말한다
            if q in d and PRIOR[q].get(k, (0,))[0] * n < 0 and not any(y == q for _, y, _ in gain):
                e = w[q] * min(.8 * s[q], 1.0) / (self.lev[q][1] - self.lev[q][0])
                if e > .03:
                    gain.append((e, q, d[q]))
        gain.sort(key=lambda x: (x[1] in felt, x[0]), reverse=True)
        loss.sort(reverse=True)
        top = gain[0][1] if gain else None
        far = anchor and (anchor[k] - setup[k]) * n > 0
        if not top and far and gap > .1:
            why = f"{'탈출은 안정적인데 ' if slack > .15 else ''}내 최고 기록보다 {real if real is not None else gap:.2f}초 느립니다. 그때 셋업({fmt(k, anchor[k])}) 쪽으로 조금 돌립니다."
            src, short = "내 최고 기록", "내 최고 기록 쪽으로"
        elif not top:
            why = "안정성에 여유가 있어 앞이 더 잘 돌도록 바꿉니다." if slack else "작은 문제들을 고르게 줄입니다."
            src, short = "일반적인 경향", "앞이 더 돌게" if slack else "작은 문제 고르게 줄이기"
        else:
            why, short = CURE[top], SHORT[top]
            code = PRIOR[top].get(k, (0, 0, "G"))[2]
            src = {"M": "게임에서 직접 잰 값", "D": "주행 기록 통계"}.get(code, "일반적인 경향")
        if not gain and slack:
            gain = [(1, q, d[q]) for q in ("mid_us_mid", "mid_us_slow", "in_us") if d.get(q, 0) < -.03]
        q = top or "mid_us_mid"
        if self.model.moved(car, q, IDX[k]) > .25:
            src = "이 차로 달리며 배운 값"
        if top == "top" and k == "RW":
            why += " 몬차에서는 윙을 0~50으로 바꿔도 최고 속도가 같았습니다."
        eff = [dict(name=LABEL[q], d=round(dv, 2), unit=UNIT[q], good=True) for _, q, dv in gain[:2]]
        eff += [dict(name=LABEL[q], d=round(dv, 2), unit=UNIT[q], good=False) for _, q, dv in loss[:1]]
        return dict(k=k, name=NAME[k], frm=fmt(k, setup[k]), to=fmt(k, round(setup[k] + n * STEP[k], 1)), n=n, why=why, short=short, src=src,
                    metric=top, eff=eff)

    def symptoms(self, m, agg, cmap, purpose, bias=0.0, felt=()):
        """화면용 증상 목록"""
        w = weights(purpose, bias, 0.0, felt)
        out = []
        for k in LABEL:
            sv = severity(k, m.get(k), self.lev, m)
            row = dict(k=k, name=LABEL[k], sev=round(sv, 2), v=round(m[k], 2) if k in m else None, unit=UNIT[k], w=w.get(k, 0),
                       ok=round(self.lev[k][0], 1) if k in self.lev else None, corners=[], felt=k in felt)
            if k in CORNER_KEY and agg:
                key, cls = CORNER_KEY[k]
                L = [(a[key], c["n"]) for a, c in zip(agg, cmap) if a and a.get(key) and (cls is None or c["c"] in cls)]
                L.sort(reverse=True)
                lim = self.lev[k][0] if key[:2] in ("rs", "us") else .04
                row["corners"] = [dict(n=n, v=round(v, 2)) for v, n in L[:4] if v > lim]
            if row["v"] is not None and row["w"] > 0:
                out.append(row)
        out.sort(key=lambda r: -r["sev"] * max(.2, r["w"]))
        return out


def verdict(a, b, adv, purpose, bias=0.0):
    """앞 셋업(a) → 지금 셋업(b)의 실제 결과. a,b: dict(m, pace, n, setup)"""
    w = weights(purpose, bias)
    for k in CHOSEN:
        w.pop(k)
    sc = ((1 / a["n"] + 1 / b["n"]) / (2 / 3)) ** .5
    rows = []
    for k in LABEL:
        if k in a["m"] and k in b["m"] and k in adv.lev and k not in CHOSEN:
            d = b["m"][k] - a["m"][k]
            z = d / (NOISE[k] * sc)
            if abs(z) > .8 and max(severity(k, a["m"][k], adv.lev, a["m"]), severity(k, b["m"][k], adv.lev, b["m"])) > 0:
                rows.append(dict(name=LABEL[k], a=round(a["m"][k], 2), b=round(b["m"][k], 2), unit=UNIT[k], good=d < 0))
    for k, nm, u, sign in (("vmax", "최고 속도", "km/h", 1), ("brk", "제동 거리(300→200km/h)", "m", -1)):
        if a["m"].get(k) and b["m"].get(k):
            d = b["m"][k] - a["m"][k]
            if abs(d) > NOISE["top" if k == "vmax" else k] * sc * .8:
                rows.append(dict(name=nm, a=round(a["m"][k], 1), b=round(b["m"][k], 1), unit=u, good=d * sign > 0))
    dl = (b["pace"] - a["pace"]) if a.get("pace") and b.get("pace") else None
    j = adv.score(a["m"], w) - adv.score(b["m"], w) - (w["lap"] * dl / .25 if dl is not None else 0)
    lapn = NOISE["lap"] * sc
    if dl is not None and abs(dl) > lapn * .8:
        rows.insert(0, dict(name="랩타임", a=None, b=None, d=round(dl, 3), unit="초", good=dl < 0))
    state = "good" if j > .25 else "bad" if j < -.25 else "same"
    ch = [dict(k=k, name=NAME[k], frm=fmt(k, a["setup"][k]), to=fmt(k, b["setup"][k])) for k in KEYS if a["setup"][k] != b["setup"][k]]
    return dict(state=state, rows=rows, changes=ch, dlap=round(dl, 3) if dl is not None else None, j=round(j, 2))


def race_title(base, race):
    """파크페르메 이름표: 레이스 때 바꿀 값만 짧게. 예) fw45 ft28.5 rt21"""
    tag = dict(FW="fw", off="off", BB="bb", FT="ft", RT="rt")
    p = [f"{tag[k]}{fmt(k, race[k]).replace('.0', '')}" for k in RACE_KEYS if race[k] != base[k]]
    return " ".join(p) or "no change"


def josa(w, a="을", b="를"):
    """받침에 맞는 조사"""
    c = ord(w[-1]) - 0xAC00
    return w + (a if 0 <= c < 11172 and c % 28 else b)
