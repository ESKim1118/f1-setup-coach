"""지금 셋업의 문제를 점수로 바꾸고, 가장 도움이 될 한두 칸을 고른다."""
import math

from .const import GROUP, KEYS, LIMIT, NAME, RACE_KEYS, STEP, fmt
from .effect import WHERE
from .model import CLEAN, IDX, N, NOISE, PRIOR, delta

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
# ---- 차의 계산(effect)이 있을 때. 변화가 작아도 믿을 수 있어서, 문제의 크기 × 줄어드는 양으로 점수를 매긴다
FAR = dict(MOVES, FW=(-10, -5, -2, 2, 5, 10), RW=(-15, -10, -6, -3, 3, 6, 10, 15), BB=(-3, -2, -1, 1, 2, 3))
SCALE = dict({q: .3 for q in WHERE}, top=1.0, brk=1.0)       # 점수 1에 해당하는 변화(°, km/h, m)
CALM = dict({q: .3 if q in STABLE else .1 for q in WHERE}, top=0.0, brk=0.0)      # 문제가 없어도 이만큼은 챙긴다. 안정성을 앞이 도는 것보다 먼저
# 계산한 변화가 이보다 작으면 좋아진다고도 나빠진다고도 말하지 않는다. 시험 주행에서 미끄럼은 0.06°, 휠스핀은 0.05초보다 작으면 방향이 반도 안 맞았다
SMALL = dict({q: .06 for q in WHERE}, spin=.05, lap=.01, top=.1, brk=.1)
# 이만큼(점수 1 = 랩타임 0.12초)은 좋아지고, 나아질 확률이 이보다 높아야 권한다.
# .3과 .7에서는 작은 변경이 여럿 남아 있어도 일찍 멈췄다. 가상 주행 70번에서 끝까지 따라간 셋업이 이 값에서 더 좋았고, 시험 주행 243쌍에서 맞은 비율은 92%에서 90%로 거의 같았다
LEAST, SURE = .2, .65
WORSE, CLEAR = .3, .7                                       # 바꾼 뒤의 판정: 이만큼 나빠지고 이만큼 확실해야 나빠졌다고, 이만큼 확실해야 좋아졌다고 한다
COST = dict(FRH=.09, RRH=.09, BB=.03, FS=.03, on=.03)      # 차고는 바닥이 닿을 수 있어 마지막에
# 저울(-1 안정 ~ +1 속도)과 랩타임. 계산상 느려지는 변경은 권하지 않는다. 하나만 예외다:
# 뒤가 불안한 문제를 줄이는 변경은 한 번의 추천에서 이만큼(초)까지 내준다. 잰 값이 "나쁨"에 이르렀거나 직접 고른 문제면 다, 덜 심하면 그만큼 적게.
# 가운데 MID, 안정 끝 GIVE, 속도 쪽으로 NONE만큼 가면 0. EPS: 화면에 안 보이는(0.01초 안 되는) 크기라 느려진 것으로 보지 않는다
# NEAR: 내줄 수 있는 양에 더해도 화면(0.01초 자리)에는 같은 값으로 보이는 크기. 여러 항목을 한꺼번에 다시 계산하면 이만큼은 달라질 수 있다
GIVE, MID, NONE, EPS, NEAR = .1, .03, .5, .005, .004
# 두 셋업의 랩타임 견주기. SIT(초)보다 오래 쉬면 다른 자리에서 달린 것으로 본다. LATE(초)보다 오래 지나면 같은 셋업도 DAYS(초)쯤 다르게 나온다
# 레이스는 앞차와 타이어 아끼기 때문에 랩을 더 달려도 RACE(초)쯤 다르게 나온다(스틴트 40개의 앞뒤 반쪽)
# 타이어가 닳는 빠르기는 그날그날 달라서, 견주는 랩들의 타이어 나이가 한 랩 다를 때마다 WORN(초)씩 덜 확실하다
SIT, LATE, DAYS, RACE, WORN = 5400, 3 * 86400, .75, .45, .06


def allow(bias):
    """이 저울에서 안정을 위해 계산상 잃어도 되는 랩타임(초). 설정 화면에 적는 숫자 그대로 쓰도록 0.01초 단위로 정한다"""
    return round(MID + (GIVE - MID) * min(1.0, -bias) if bias <= 0 else MID * max(0.0, 1 - bias / NONE), 2)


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


def chance(g, e):
    """점수가 실제로 0보다 클 확률"""
    return .5 * (1 + math.erf(g / max(1e-6, e) / 2 ** .5))


def fuse(mu, sd, y, noise):
    """계산한 변화(mu±sd)와 잰 변화(y±noise)를 하나로 합친 값과 오차. 열에 한 번은 계산이 크게(다섯 배) 빗나갈 수 있다고 본다"""
    L = []
    for p, s in ((.9, sd), (.1, 5 * sd)):
        v = s * s + noise * noise
        k = s * s / v
        L.append((math.log(p / v ** .5) - (y - mu) ** 2 / 2 / v, mu + k * (y - mu), k * noise * noise))
    top = max(L)[0]
    L = [(math.exp(max(-700, w - top)), a, b) for w, a, b in L]
    t = sum(w for w, _, _ in L)
    m = sum(w * a for w, a, _ in L) / t
    return m, (sum(w * (b + (a - m) ** 2) for w, a, b in L) / t) ** .5


def near(k, v, lev):
    """기준에 가까운 항목만 '더 나빠지지 않게' 챙긴다(기준에서 멀면 0)"""
    return max(0.0, min(1.0, (v / lev[k][0] - .7) / .3)) if k in lev else 0.0


class Advisor:
    def __init__(self, model, lev=None):
        self.model, self.lev = model, lev or LEVEL

    def score(self, m, w):
        return sum(w[k] * severity(k, m.get(k), self.lev, m) for k in w if k != "lap")

    def after(self, B, m, x, E=None, done=None):
        """x칸 바꾼 뒤 예상 수치. E: 이 셋업에서 계산한 변화(없으면 B의 일반적인 경향), done: 그 셋업에서 이미 바꾼 칸 수"""
        out, d, s, f = dict(m), {}, {}, {}
        if E:
            fs = E.sd(x)
            f = {k: (y, fs[k]) for k, y in E.move(done, x).items() if k != "low"}
        for k, v in m.items():
            if k in f or k in B:
                mu, sd = f[k] if k in f else B[k].predict(x)
                out[k] = v + mu
                d[k], s[k] = mu, sd
        d["lap"], s["lap"] = f["lap"] if f else B["lap"].predict(x)
        return out, d, s

    def need(self, q, v):
        """이 수치를 얼마나 급하게 고쳐야 하나"""
        ok, bad = self.lev[q]
        return max(.05, CALM[q] + max(-.3, min(1.6, (v - ok) / (bad - ok))))

    def worth(self, m, a, d, s, w, felt=()):
        """계산으로 구한 변화의 점수와 그 오차. 1점이 랩타임 0.12초쯤이다"""
        g = e = 0.0
        for q in SCALE:
            if q in d and w.get(q):
                u = w[q] * self.need(q, (m[q] + a[q]) / 2) / SCALE[q] * (.3 if felt and q not in felt and d[q] < 0 else 1)
                g -= u * d[q]
                e += u * s[q]
        lap = w["lap"] / .12
        return g - lap * d["lap"], (e * e + (lap * s["lap"]) ** 2) ** .5

    def pick(self, car, purpose, setup, m, bias=0.0, gap=0.0, slack=0.0, anchor=None, keys=None, skip=(), count=2,
             race_m=None, tried=None, envelope=None, felt=(), E=None, done=None, race_E=None, left=None, spent=None, ban=(), room=None, cont=None):
        """바꿀 항목을 하나씩 고른다. 돌려주는 값: [(항목, 칸, 점수 이득, 변화, 오차, 더 나아질 확률)]

        E: 이 셋업에서 계산한 변화, done: E를 계산한 셋업과 지금 셋업의 차이(칸). race_E: 레이스 주행의 것
        tried: 바꿨더니 더 나빴던 쪽 {(항목, 올렸는지): (이 값 너머로는 권하지 않는다, 이 값을 넘으면 점수를 낮춘다)}. 없는 값은 None
        left: 여러 번에 나눠 고를 때, 고른 문제 가운데 앞에서 아직 손대지 못한 것(없으면 전부)
        spent: 이어서 고를 때 앞에서 이미 잃은 랩타임(퀄리 주행으로 계산한 것, 레이스 주행으로 계산한 것)
        ban: 고르지 않을 (항목, 올리는 쪽인지). room: 뒤의 안정을 위해 잃어도 되는 랩타임(없으면 저울 자리에서 정한다)
        cont: 앞에서 고른 것에 이어서 더 고를 때, 앞에서 처음 고른 것의 점수(이어서 고르는 것은 처음 고르는 것과 문턱이 다르다)
        끝나면 self.end에 고른 뒤의 셋업·수치·칸 수·잃은 랩타임과 고른 것마다 잃어도 된다고 본 양이 남는다(이어서 고를 때 쓴다)"""
        tried = tried or {}
        B = self.model.car(car)
        w = weights(purpose, bias, slack * min(1.0, max(0.0, gap) / .3), felt)
        wr = weights("race", bias) if race_m else None
        keys = [k for k in (keys or KEYS) if k not in skip]
        cur, mm, rm, out = dict(setup), dict(m), dict(race_m or {}), []
        felt = set(felt) & set(m)
        left0 = set(felt) if left is None else set(left) & felt
        todo = set(left0)                              # 고른 문제 중 아직 손대지 않은 것
        room = allow(bias) if room is None else room   # 안정을 위해 잃어도 되는 랩타임
        lost, lost_r = spent or (0.0, 0.0)             # 지금까지 잃은 양(레이스 주행으로 계산한 것은 따로)
        grants = []                                    # 고른 것마다, 뒤의 안정을 위해 잃어도 된다고 본 랩타임(느려지지 않는 것은 0)
        self.costly = None                             # 고른 문제를 줄이고 권할 만하지만 랩타임을 잃어서 뺀 것 가운데 가장 나은 것
        push = max((severity(q, m.get(q), self.lev, m) for q in ("in_us", "mid_us_slow", "mid_us_mid", "mid_us_fast")), default=0) > .6
        sev = lambda q, M_: severity(q, M_.get(q), self.lev, M_)
        done = list(done) if done else [0.0] * N
        moves = FAR if E else MOVES
        need = .04 if slack > .3 and (gap > .12 or push) else .09

        def past(k, n, i):
            """바꿨더니 더 나빴던 쪽으로 다시 가는 변경인가(i=0: 지금과 비슷한 셋업에서, 1: 어떤 셋업에서든)"""
            x = tried.get((k, n > 0), (None, None))[i]
            return x is not None and (cur[k] + n * STEP[k] - x) * n > 0
        worse = lambda k, n: E is not None and past(k, n, 0)
        calc = lambda q: E is not None and q in SCALE and (q in E.at or q in CHOSEN)      # 계산으로 구하는 수치인지

        def helps(q, k, n, a, d, s):
            """이 변경이 고른 문제 q를 실제로 줄이나. 원래 관계가 있는 항목만 인정한다(우연히 배운 값은 빼고)."""
            if calc(q):                                # 최고 속도와 제동은 더 확실할 때만
                return d[q] < -max(.1 * SCALE[q], (.85 if q in CHOSEN else .5) * s[q])
            pr = PRIOR[q].get(k)
            if not pr:
                return False
            if q in CHOSEN:                            # 효과가 아직 불확실한 것은 맞는 방향이면 시험할 가치가 있다
                return pr[0] * n < 0 and d[q] < .5 * s[q] and (.8 * s[q] - d[q]) / (self.lev[q][1] - self.lev[q][0]) > .04
            if pr[0] * n > 0 and d[q] > -2 * s[q]:     # 알려진 방향과 반대로 배운 것은 근거가 뚜렷할 때만
                return False
            return sev(q, mm) - sev(q, a) > .04

        def undo(q, k, n, a, d, s):
            """덤으로 고르는 것이 이미 손본 문제 q를 되돌리나"""
            if calc(q):                                # 지금까지 줄인 양을 눈에 띄게 돌려주면 안 된다
                return d[q] > min(.1 * SCALE[q], max(.01 * SCALE[q], .15 * (m[q] - mm[q])))
            return d[q] > 0 if q in CHOSEN else sev(q, a) - sev(q, mm) > .02

        def wrong(q, k, n, d, s):
            """최고 속도나 제동을 원하는데 거꾸로 가는 변경인가"""
            if calc(q):
                return d[q] > .1 * SCALE[q]
            return PRIOR[q].get(k, (0,))[0] * n > 0 and d[q] > -1.5 * s[q]

        def cut(q, a):
            """고른 문제 q가 줄어드는 양"""
            return mm[q] - a[q] if calc(q) else sev(q, mm) - sev(q, a)

        def over(k, n, a, d, s, lap=None, had=None):
            """이 변경이 계산상 랩타임을 너무 잃나. 뒤가 불안한 문제를 줄이는 변경만, 그 문제가 심한 만큼(직접 골랐으면 다) room까지 잃어도 된다"""
            lap = (d["lap"] if E else d["lap"] - s["lap"]) if lap is None else lap      # 계산이 없는 차는 일반적인 경향으로도 뚜렷이 느려질 때만 막는다
            if lap <= 0:                               # 느려지지 않는 변경은 앞에서 얼마를 내줬든 막지 않는다
                return False
            bad = max((1.0 if q in felt else sev(q, mm) for q in STABLE if q in d and helps(q, k, n, a, d, s)), default=0.0)
            return (lost if had is None else had) + max(0.0, lap) > max(EPS, room * min(1.0, bad) + NEAR)

        def most(q, used):
            """남은 후보 중 하나로 고른 문제 q를 가장 많이 줄이는 양"""
            v = 0.0
            for k in keys:
                for n in moves[k]:
                    if k not in used and (k, n > 0) not in ban and LIMIT[k][0] <= cur[k] + n * STEP[k] <= LIMIT[k][1] and not (k == "FRH" and n < 0 and not E.sure) and not worse(k, n):
                        x = [0.0] * N
                        x[IDX[k]] = n
                        a, d, s = self.after(B, mm, x, E, done)
                        if q in d and helps(q, k, n, a, d, s) and not over(k, n, a, d, s):      # 권할 수 있는 것 가운데서
                            v = max(v, cut(q, a))
            return v

        self.second = None                             # 고른 문제에 그나마 나은 변경(권할 만하지는 않은 것)
        self.held = set()                              # 권할 만하지만 지난번에 더 나빴던 쪽이라 뺀 항목
        for step in range(count):
            base = self.score(rm, wr) * .6 if wr else 0
            best = None
            used = {k for k, *_ in out}
            much = {q: most(q, used) * (.5 if q in CHOSEN else .2 if calc(q) else .3) for q in todo} if E else {}
            for k in keys:
                if k in used or (out and GROUP[k] == GROUP[out[0][0]] and GROUP[k] != "arb"):
                    continue
                lo, hi = LIMIT[k]
                for n in moves[k]:
                    v = cur[k] + n * STEP[k]
                    if not lo <= v <= hi or (k, n > 0) in ban or (E and k == "FRH" and n < 0 and not E.sure):      # 차고를 잰 적이 없으면 앞을 더 낮추라고 하지 않는다
                        continue
                    x = [0.0] * N
                    x[IDX[k]] = n
                    a, d, s = self.after(B, mm, x, E, done)
                    if todo and not any(helps(q, k, n, a, d, s) and cut(q, a) >= much.get(q, 0) for q in todo):
                        continue                       # 고른 문제를 거의 못 고치면서 다른 이득으로 올라온 것도 뺀다
                    if any(q in felt and wrong(q, k, n, d, s) for q in CHOSEN) and not any(helps(q, k, n, a, d, s) for q in felt):
                        continue                       # 최고 속도를 원하는데 윙을 더 세우는 식의 거꾸로 된 변경은 확실히 배웠을 때만
                    if felt and not todo and any(undo(q, k, n, a, d, s) for q in felt) and not any(helps(q, k, n, a, d, s) for q in felt):
                        continue                       # 덤으로 고르는 것이 고른 문제를 되돌리면 안 된다
                    slow = over(k, n, a, d, s)         # 계산상 랩타임을 잃는 변경은 권하지 않는다(아래에서 뺀다)
                    bar = worse(k, n)                  # 바꿨더니 더 나빴던 쪽으로는 다시 권하지 않는다
                    if bar and (out or todo):
                        if not out:
                            self.held.add(k)
                        continue
                    g = base
                    for q in w:                        # 고른 문제가 있으면 다른 문제의 개선은 덤으로만, 악화는 그대로 센다
                        if q != "lap" and not calc(q):
                            dv = sev(q, mm) - sev(q, a)
                            g += w[q] * dv * (.3 if felt and q not in felt and dv > 0 else 1)
                    g0 = e0 = gf = 0.0
                    if E:
                        g0, e0 = self.worth(mm, a, d, s, w, felt)
                        for q in felt:                 # 계산하지 않는 문제(잠김, 마모)를 골랐으면 그 효과와 오차도 함께 따진다
                            if q in d and not calc(q):
                                gf += w[q] * (sev(q, mm) - sev(q, a))
                                o = mm.get("wearR" if q == "wearF" else "wearF") or 1.0
                                e0 = math.hypot(e0, w[q] * s[q] / (self.lev[q][1] - self.lev[q][0] if q in self.lev else .4 * o))
                    else:
                        g -= w["lap"] * d["lap"] / .12
                    if wr:
                        ra, rd, rs = self.after(B, rm, x, race_E, done)
                        slow = slow or bool(race_E) and over(k, n, a, d, s, rd["lap"], lost_r)      # 레이스 주행으로 계산해도 느려지면 안 된다
                        g -= .6 * self.score(ra, wr)
                        if race_E and E:
                            g1, e1 = self.worth(rm, ra, rd, rs, dict(wr, lap=0.0))
                            g0, e0 = g0 + .3 * g1, e0 + .3 * e1
                    if E:
                        g += g0
                        p = chance(g0 + gf, e0)
                        if todo and not out and (not self.second or p > self.second[4]):
                            self.second = (k, n, d, s, p)
                        if any(helps(q, k, n, a, d, s) for q in felt):
                            if p < .55:                # 고른 문제를 줄이는 것은 절반보다 조금만 나아도 해 볼 만하다
                                continue
                        elif g0 < LEAST or p < SURE:   # 덤으로 고르는 것은 느낌을 안 골랐을 때만큼 확실해야 한다
                            continue
                    # 괜찮은 항목이 나빠지는 쪽도 조금은 센다 + 확신 없는 큰 변화는 깎는다
                    rest = [q for q in d if q in self.lev and not calc(q)]
                    g -= .22 * sum(w[q] * near(q, mm[q], self.lev) * d[q] / (self.lev[q][1] - self.lev[q][0]) for q in rest)
                    g -= .10 * sum(w[q] * s[q] / (self.lev[q][1] - self.lev[q][0]) for q in rest)
                    if E:
                        g -= .15 * e0
                    for q in CHOSEN:                   # 아직 모르는 효과는 직접 해 보고 배우도록 시험 값을 쳐 준다
                        if q in mm and not calc(q) and PRIOR[q].get(k, (0,))[0] * n < 0:
                            g += w[q] * min(.8 * s[q], 1.0) / (self.lev[q][1] - self.lev[q][0])
                    g -= COST.get(k, .015) + .012 * abs(n) / max(moves[k])
                    if anchor and gap > .1:            # 내가 빨랐던 셋업 쪽이면 가산(안정성에 여유가 있을 때 더)
                        far = (anchor[k] - cur[k]) / STEP[k]
                        if far * n > 0 and abs(far) >= 1 and abs(n) <= abs(far) + 1:
                            g += (.10 + .30 * slack) * min(1, gap / .35) * min(1.0, abs(n) / max(2, abs(far) * .4)) * (1 if k in TURN else .25) * (.5 if E else 1)
                    if slack and gap > .1 and not E:   # 안정적인데 느리면 앞이 더 도는 쪽을 산다
                        if k == "RW" and n < 0:        # 윙은 직선 속도에 손해가 없었고(측정) 안정감의 바탕이라 나중에 뺀다
                            g -= .15
                        g -= 1.6 * slack * min(1, gap / .3) * (.5 * d.get("mid_us_slow", 0) + .5 * d.get("mid_us_mid", 0) + .6 * d.get("in_us", 0))
                    if envelope:                       # 정해 둔 범위를 벗어날수록 조심한다
                        lo2, hi2 = envelope[k]
                        out0, out1 = max(lo2 - cur[k], cur[k] - hi2, 0), max(lo2 - v, v - hi2, 0)
                        g -= .30 * (out1 - out0) / STEP[k] / max(MOVES[k])
                    if slow:
                        if E and any(helps(q, k, n, a, d, s) for q in felt) and g >= (-.3 if todo else need) and (not self.costly or g > self.costly[4]):
                            self.costly = (k, n, d, s, g)
                        continue
                    if bar:
                        if g > need:
                            self.held.add(k)
                        continue
                    if past(k, n, 1):
                        g -= .25
                    if best is None or g > best[2]:
                        best = (k, n, g, d, s, a, p if E else None)
            if not best and todo and out:              # 남은 문제를 풀 항목이 없으면 나머지에서 고른다
                todo = set()
                continue
            if not best or best[2] < (-.3 if todo else need if not out and cont is None else max(.07, .3 * (out[0][2] if out else cont)) if not felt else .03):
                break
            k, n, g, d, s, a, p = best
            out.append((k, n, g, d, s, p))
            dl = max(0.0, d["lap"] if E else d["lap"] - s["lap"])
            lost += dl
            grants.append(room * min(1.0, max((1.0 if q in felt else sev(q, mm) for q in STABLE if q in d and helps(q, k, n, a, d, s)), default=0.0)) if dl > 0 else 0.0)
            cur[k] = round(cur[k] + n * STEP[k], 1)
            left0 = {q for q in left0 if not helps(q, k, n, a, d, s)}
            todo &= left0
            mm = a
            x = [0.0] * N
            x[IDX[k]] = n
            if wr:
                rm, rd, _ = self.after(B, rm, x, race_E, done)
                lost_r += max(0.0, rd["lap"]) if race_E else 0.0
            done[IDX[k]] += n
        self.left = left0
        self.end = dict(setup=cur, m=mm, rm=rm if wr else None, done=done, lost=lost, lost_r=lost_r, grants=grants)
        return out

    def reason(self, m, p, w, felt, E):
        """계산으로 고른 항목의 이유: 점수에 가장 크게 기여한 것부터. felt: 고른 문제 가운데 이번 추천을 모두 합치면 알아볼 만큼 줄어드는 것"""
        k, n, g, d, s, c = p
        L = [(-w[q] * self.need(q, m[q] + d[q] / 2) * d[q] / SCALE[q], q) for q in SCALE if q in d and w.get(q)]
        L.append((-w["lap"] * d["lap"] / .12, "lap"))
        for q in ("spin", "lockF", "lockR", "tf", "tr", "wearF", "wearR"):
            if q in d and w.get(q) and k in PRIOR[q]:  # 원래 관계가 있는 항목만 이유로 든다
                b = {**m, q: m[q] + d[q]}
                L.append((w[q] * (severity(q, m[q], self.lev, m) - severity(q, b[q], self.lev, b)), q))
        own = lambda v, q: q in felt and v > 0 and (q not in SCALE or d[q] < -max(.1 * SCALE[q], .5 * s[q]))
        L = sorted((x for x in L if abs(d[x[1]]) >= SMALL.get(x[1], .005) or own(*x)), key=lambda x: (own(*x), x[0]), reverse=True)
        x = [0.0] * N
        x[IDX[k]] = n
        floor = GROUP[k] in ("height", "susp") and E.low < 2 and E.delta(x)["low"] > .3
        gain, loss = [x for x in L if x[0] > .02], sorted(x for x in L if x[0] < -.02)
        top = gain[0][1] if gain else None
        dec = lambda q: round(d[q], 3 if q == "lap" else 2)      # 랩타임은 항목 옆에 적는 값과 같은 자리까지 줘야 화면에서 같은 수가 된다
        eff = [dict(name=LABEL.get(q, "랩타임"), d=dec(q), unit=UNIT[q], good=True) for _, q in gain[:2]]
        eff += [dict(name=LABEL.get(q, "랩타임"), d=dec(q), unit=UNIT[q], good=False) for _, q in loss[:1]]
        why = ("바닥이 노면에 끌려 잃는 속도를 줄입니다." if floor else "코너를 조금 더 빠르게 돌 수 있습니다.") if top == "lap" else CURE[top] if top else "조금 나아질 수 있지만, 효과가 작아 달려 봐야 압니다."
        short = "랩타임 줄이기" if top == "lap" else SHORT[top] if top else "효과 작음"
        return dict(why=why, short=short, src=f"게임에서 잰 값으로 내 {E.n}랩을 계산", metric=top, eff=eff)

    def explain(self, car, purpose, setup, m, p, bias=0.0, slack=0.0, gap=0.0, anchor=None, real=None, felt=(), E=None):
        """고른 항목 하나를 말로 푼다."""
        k, n, g, d, s, c = p
        w = weights(purpose, bias, 0.0, felt)
        row = dict(k=k, name=NAME[k], frm=fmt(k, setup[k]), to=fmt(k, round(setup[k] + n * STEP[k], 1)), n=n)
        if E:
            return dict(row, p=round(c, 2), lap=round(d["lap"], 3), **self.reason(m, p, w, felt, E))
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
        # 계산이 없는 차: 점수와 그 오차로 나아질 확률을 어림한다
        e = sum((w[q] * s[q] / (self.lev[q][1] - self.lev[q][0])) ** 2 for q in s if q in self.lev) + (w["lap"] * s["lap"] / .12) ** 2
        return dict(row, why=why, short=short, src=src, metric=top, eff=eff, p=round(chance(max(g, 0), e ** .5), 2))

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


def lapdiff(a, b):
    """셋업 a → b의 (랩타임 차이, 그 오차). 초. 견줄 랩이 없거나 타이어나 용도가 다르면 (None, None)

    같은 셋업이라도 그날 달릴수록 빨라지고 날마다 다르다. 그래서 a에서 b로(b에서 a로) 바꾼 곳마다 바로 앞 세 랩과 바로 뒤 세 랩을 견주고, 그 평균을 낸다.
    한자리에서 바꾼 적이 없으면 가장 가까운 두 날을 견준다. 레이스는 스틴트가 길어서 기름과 타이어 몫을 뺀 전체의 가운데 값끼리 견준다.
    트랙션 컨트롤을 켜거나 끈 두 셋업도 견주지 않는다."""
    if not a.get("laps") or not b.get("laps") or a["tyre"] != b["tyre"] or a["purpose"] != b["purpose"] or a.get("tc", 0) != b.get("tc", 0):
        return None, None
    runs, D, used = [], [], (set(), set())
    for r in sorted([(*r, 0) for r in a["laps"]] + [(*r, 1) for r in b["laps"]]):
        if not runs or runs[-1][-1][-1] != r[-1] or r[0] - runs[-1][-1][0] > SIT:
            runs.append([])
        runs[-1].append(r)
    turns = [(q[0][0] - p[-1][0], p[-3:], q[:3]) for p, q in zip(runs, runs[1:]) if p[0][-1] != q[0][-1]]
    away = min(t[0] for t in turns)
    for t, *two in turns:
        if t <= max(SIT, away):
            for r in two:                              # 실수한 랩은 뺀다: 그 세 랩에서 가장 빠른 것보다 0.5% 넘게 느린 것
                r = [x for x in r if x[1] <= 1.005 * min(y[1] for y in r)]
                used[r[0][-1]].update(r)
                D.append([(2 if r[0][-1] else -2) * sum(x[i] for x in r) / len(r) for i in (1, 2)])
    (d, age), n = (sum(x) / len(D) for x in zip(*D)), [len(u) for u in used]
    if a["purpose"] == "race":
        d, age, n = b["pace"] - a["pace"], 0, (a["n"], b["n"])
    e = NOISE["lap"] * ((1 / n[0] + 1 / n[1]) / (2 / 3)) ** .5 * (1.6 if min(n) < 2 else 1)      # 한 랩끼리의 비교는 운전 차이가 훨씬 크게 섞인다
    return d, (e * e + (WORN * age) ** 2 + (DAYS if away > LATE else 0) ** 2 + (RACE if a["purpose"] == "race" else 0) ** 2) ** .5


def verdict(a, b, adv, purpose, bias=0.0, clean=None):
    """앞 셋업(a) → 지금 셋업(b)의 실제 결과. a,b: dict(m, pace, laps, n, setup), clean: 운전 차이를 뺀 미끄럼 변화"""
    w, clean = weights(purpose, bias), clean or {}
    b = dict(b, m={**b["m"], **{k: a["m"][k] + d if k.startswith("mid") else max(0.0, a["m"][k] + d) for k, d in clean.items() if k in a["m"] and k in b["m"]}})
    for k in CHOSEN:
        w.pop(k)
    sc = ((1 / a["n"] + 1 / b["n"]) / (2 / 3)) ** .5
    rows = []
    for k in LABEL:
        if k in a["m"] and k in b["m"] and k in adv.lev and k not in CHOSEN:
            d = b["m"][k] - a["m"][k]
            z = d / ((CLEAN if k in clean else NOISE)[k] * sc)
            if abs(z) > .8 and max(severity(k, a["m"][k], adv.lev, a["m"]), severity(k, b["m"][k], adv.lev, b["m"])) > 0:
                rows.append(dict(name=LABEL[k], a=round(a["m"][k], 2), b=round(b["m"][k], 2), unit=UNIT[k], good=d < 0))
    for k, nm, u, sign in (("vmax", "최고 속도", "km/h", 1), ("brk", "제동 거리(300→200km/h)", "m", -1)):
        if a["m"].get(k) and b["m"].get(k):
            d = b["m"][k] - a["m"][k]
            if abs(d) > NOISE["top" if k == "vmax" else k] * sc * .8:
                rows.append(dict(name=nm, a=round(a["m"][k], 1), b=round(b["m"][k], 1), unit=u, good=d * sign > 0))
    dl, e = lapdiff(a, b)
    both = {k: y for k, y in w.items() if k in a["m"] and k in b["m"]}      # 한쪽에서만 잰 것(1.2까지의 랩에는 휠스핀이 없다)은 견주지 않는다
    # 휠스핀, 잠김, 타이어는 셋업이 그대로여도 랩마다 크게 달라진다. 잰 그대로 쓰지 않고 이 결과까지 배운 값으로 본다(judge와 같다)
    x = delta(a["setup"], b["setup"])
    mb = {**b["m"], **{k: max(0.0, a["m"][k] + adv.model.car(a["car"])[k].predict(x)[0]) for k in both if k not in WHERE and k != "lap"}}
    car = adv.score(a["m"], both) - adv.score(mb, both)            # 랩타임을 뺀, 차의 움직임만의 결과
    seen = dl is not None and abs(dl) > e * .8                     # 운전만으로도 생길 만한 차이는 세지 않는다
    j = car - (w["lap"] * dl / .25 if seen else 0)
    if seen:
        rows.insert(0, dict(name="랩타임", a=None, b=None, d=round(dl, 3), unit="초", good=dl < 0))
    # 움직임이 나아 보여도 느려졌으면 좋아졌다고 하지 않고, 움직임이 나빠 보여도 빨라졌으면 나빠졌다고 하지 않는다
    state = "good" if j > .25 and (dl is None or dl < 0) else "bad" if j < -.25 and (dl is None or dl > 0) else "same"
    ch = [dict(k=k, name=NAME[k], frm=fmt(k, a["setup"][k]), to=fmt(k, b["setup"][k])) for k in KEYS if a["setup"][k] != b["setup"][k]]
    return dict(state=state, rows=rows, changes=ch, dlap=round(dl, 3) if dl is not None else None, err=e, j=round(j, 2), car=round(car, 2))


def judge(v, a, b, adv, purpose, bias, E, x, F=None, clean=None):
    """verdict의 결과(v)를 계산한 변화와 함께 다시 본다. E, F: 앞 셋업(a)과 지금 셋업(b)에서 계산한 변화, x: 바꾼 칸 수, clean: 운전 차이를 뺀 미끄럼 변화

    같은 셋업으로 세 랩씩 달려도 랩타임은 0.25초쯤 달라진다. 잰 차이만 보면 좋은 변경도 넷에 하나는 나빠진 것으로 보인다."""
    w, sc = weights(purpose, bias), ((1 / a["n"] + 1 / b["n"]) / (2 / 3)) ** .5
    d, s, clean = E.both(F, x) if F else dict(E.delta(x, False)), E.sd(x), clean or {}
    for q in WHERE:
        if q in d and q in a["m"] and q in b["m"]:
            d[q], s[q] = fuse(d[q], s[q], *((clean[q], CLEAN[q] * sc) if q in clean else (b["m"][q] - a["m"][q], NOISE[q] * sc)))
    if v["dlap"] is not None:
        d["lap"], s["lap"] = fuse(d["lap"], s["lap"], v["dlap"], v["err"])
    d = {q: y for q, y in d.items() if q in w and q not in CHOSEN}
    m = {q: y for q, y in a["m"].items() if q not in CHOSEN}
    g, e = adv.worth({**dict.fromkeys(d, 0.0), **m}, {**m, **{q: m.get(q, 0.0) + y for q, y in d.items()}}, d, s, w)
    # 계산하지 않는 것(휠스핀, 잠김, 타이어)은 이 결과까지 배운 값으로 본다. 잰 그대로 쓰면 랩마다 달라지는 휠스핀이 판정을 뒤집는다
    rest = {k: adv.model.car(a["car"])[k].predict(x) for k in w if k not in WHERE and k not in CHOSEN and k != "lap" and k in a["m"] and k in b["m"]}
    m = {**a["m"], **{k: a["m"][k] + mu for k, (mu, _) in rest.items()}}
    bad = lambda k, M, more=0.0: w[k] * severity(k, M[k] + more, adv.lev, M)
    g += sum(bad(k, a["m"]) - bad(k, m) for k in rest)
    e = (e * e + sum(((bad(k, m, sd) - bad(k, m, -sd)) / 2) ** 2 for k, (_, sd) in rest.items())) ** .5
    p, up = chance(g, e), v["dlap"]
    state = "good" if g > .1 and p >= CLEAR and (up is None or up < 0) else "bad" if g < -WORSE and p <= 1 - CLEAR and (up is None or up > 0) else "same"
    return dict(v, state=state, luck=v["state"] == "bad" and state != "bad", p=round(p, 2), lap=round(d["lap"], 3))


def race_title(base, race):
    """파크페르메 이름표: 레이스 때 바꿀 값만 짧게. 예) fw45 ft28.5 rt21"""
    tag = dict(FW="fw", off="off", BB="bb", FT="ft", RT="rt")
    p = [f"{tag[k]}{fmt(k, race[k]).replace('.0', '')}" for k in RACE_KEYS if race[k] != base[k]]
    return " ".join(p) or "no change"


def josa(w, a="을", b="를"):
    """받침에 맞는 조사"""
    c = ord(w[-1]) - 0xAC00
    return w + (a if 0 <= c < 11172 and c % 28 else b)
