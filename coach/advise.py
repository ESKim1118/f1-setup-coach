"""지금 셋업의 문제를 점수로 바꾸고, 가장 도움이 될 한두 칸을 고른다."""
import math

from .const import GROUP, KEYS, LIMIT, NAME, STEP, fmt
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
TRY = dict(brk=("제동 거리가 실제로 줄어드는지 시험합니다.", "제동 거리 줄이기 시험"), top=(CURE["top"], "직선 속도 올리기 시험"))      # 이 사람의 비교에서는 거꾸로 나왔지만 아직 확실하지 않아 해 보는 것
SHORT = dict(out_slow="저속 탈출 안정", out_mid="중속 탈출 안정", out_fast="고속 코너 안정", in_rear="진입 때 뒤 안정", in_us="진입 때 앞이 더 돎",
             mid_us_slow="저속에서 앞이 더 돎", mid_us_mid="중속에서 앞이 더 돎", mid_us_fast="고속에서 앞이 더 돎", spin="휠스핀 줄이기", lockF="앞바퀴 잠김 줄이기",
             lockR="뒷바퀴 잠김 줄이기", tf="앞 타이어 온도 낮추기", tr="뒤 타이어 온도 낮추기", wearF="앞 타이어 마모 줄이기", wearR="뒤 타이어 마모 줄이기",
             brk="제동 거리 줄이기", top="직선 속도 올리기 시험")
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
# 프론트 윙은 웬만하면 건드리지 않는다: 요즘 셋업은 거의 모두 프론트 윙을 끝(50)까지 올려 쓴다. 내리는 추천은 하지 않고, 올리는 추천은 그대로다.
# 고른 문제를 줄일 것이 달리 없는데 내리면 나아질 수 있으면 그렇다고만 알린다. 내릴지는 운전자가 정한다
FWKEEP = "프론트 윙을 내리면 나아질 수 있지만, 프론트 윙은 웬만하면 내리지 않습니다."
NOBRK = "브레이크를 끝까지 밟은 곳이 적어서 제동 거리를 재지 못했습니다. 셋업으로 얼마나 줄어드는지 계산할 수 없습니다."
FRONT = {"in_us", "mid_us_slow", "mid_us_mid", "mid_us_fast"}
SPEEDY = {"in_us", "mid_us_slow", "mid_us_mid", "mid_us_fast", "lap"}
# 추천 하나에서 한 항목을 바꾸는 폭(칸). 윙은 세 칸까지: 점수는 폭에 비례해서, 넓게 두면 직선을 잃으면서도 윙만 크게 옮기라고 하게 된다. 조금씩 바꿔 가며 다른 항목과 나눠 고친다
MOVES = dict(FW=(-3, -2, -1, 1, 2, 3), RW=(-3, -2, -1, 1, 2, 3), on=(-2, -1, 1, 2), off=(-3, -2, -1, 1, 2, 3), FS=(-5, -3, 3, 5),
             RS=(-5, -3, 3, 5), FA=(-3, -2, -1, 1, 2, 3), RA=(-3, -2, -1, 1, 2, 3), FRH=(-1, 1), RRH=(-1, 1),
             BB=(-2, -1, 1, 2), FT=(-2, -1, 1, 2), RT=(-2, -1, 1, 2))
TURN = {"FW", "RW", "off", "RS", "FA", "RA", "FRH", "RRH"}
WING = 6                                                    # 추천을 여러 번 따라도 뒤 윙은 내가 고른 값에서 이만큼(칸)까지만 옮긴다
# 내가 고른 값(home)에서 한 번에 바꾸는 폭만큼 옮길 때마다, 그쪽으로 더 옮기는 이득을 이만큼으로 줄여서 본다. 한 항목만 계속 옮기지 않고 여러 항목으로 나눠 고치게 한다:
# 항목 하나의 효과가 계산과 달라도 덜 틀리고, 달리면서 확인하기도 쉽다. 뒤 윙은 직선 속도를 잃으므로 더 줄인다
LESS = dict({k: .7 for k in KEYS}, RW=.5)
CAP = 1.3                                                   # 고를 때는 문제가 이보다 심해도 이만큼으로 본다(severity가 멈추는 1.6보다 조금 아래)
WORTH = .02                                                 # 앞 셋업에서 고른 문제를 다시 키우는 변경은 계산상 이만큼(초)은 빨라져야 권한다
# ---- 차의 계산(effect)이 있을 때. 변화가 작아도 믿을 수 있어서, 문제의 크기 × 줄어드는 양으로 점수를 매긴다
SCALE = dict({q: .3 for q in WHERE}, top=1.0, brk=1.0)       # 점수 1에 해당하는 변화(°, km/h, m)
CALM = dict({q: .3 if q in STABLE else .1 for q in WHERE}, top=0.0, brk=0.0)      # 문제가 없어도 이만큼은 챙긴다. 안정성을 앞이 도는 것보다 먼저
# 계산한 변화가 이보다 작으면 좋아진다고도 나빠진다고도 말하지 않는다. 시험 주행에서 미끄럼은 0.06°, 휠스핀은 0.05초보다 작으면 방향이 반도 안 맞았다
SMALL = dict({q: .06 for q in WHERE}, spin=.05, lap=.01, top=.1, brk=.1)
LITTLE = .01                                                # 고른 문제를 줄인다고 볼 가장 작은 변화(°). 한 번은 랩마다의 차이보다 작아도, 방향이 맞으면 몇 번에 걸쳐 쌓인다
# 트랙션 컨트롤 없이 밟고 나갈 때 뒤가 더 미끄러지는 비율(Effect.exit)이 실제 탈출의 미끄럼에는 이만큼 나타난다고 본다. 시험은 시속 130km에서 핸들을 그대로 두고
# 풀스로틀로 밟은 것이고, 2단 코너에서는 셋업에 따른 차이가 보이지 않았다. 고를 때만 쓰고, 화면의 예상에는 넣지 않는다
SPIN = dict(out_slow=.06, out_mid=.2, out_fast=.14)
# 이만큼(점수 1 = 랩타임 0.12초)은 좋아지고, 나아질 확률이 이보다 높아야 권한다.
# .3과 .7에서는 작은 변경이 여럿 남아 있어도 일찍 멈췄다. 가상 주행 70번에서 끝까지 따라간 셋업이 이 값에서 더 좋았고, 시험 주행 243쌍에서 맞은 비율은 92%에서 90%로 거의 같았다
LEAST, SURE = .07, .65
ALIKE = .03                                                 # 고른 문제를 고치는 변경은 점수가 이만큼 안에서 비슷하면 더 큰 폭으로 권한다. 한 칸은 달려 봐도 느낄 수 없고, 맞는지 확인할 수도 없다
STEAD = 1 / 3, .5                                          # 뒤 윙을 세우는 대신, 잃는 랩타임이 없는 다른 항목이 고른 문제를 윙의 이만큼은 줄이면 그것부터 한다(아직 안 옮긴 항목, 한 번 옮긴 항목)
NEED = .03, .06, .04                                        # 처음 고르는 것(앞이 안 돌고 뒤에 여유가 있을 때, 보통)과, 이어서 고르는 것이 넘어야 할 점수
WORSE, CLEAR = .3, .7                                       # 바꾼 뒤의 판정: 이만큼 나빠지고 이만큼 확실해야 나빠졌다고, 이만큼 확실해야 좋아졌다고 한다
SHOWN = .75                                                 # 좋아졌다고 하려면 잰 랩타임도 그 오차의 이만큼은 빨라졌어야 한다. 추천은 언제나 계산으로 나아지는 쪽이라, 계산만 보면 그대로인 것도 좋아짐이 된다
COST = dict(FRH=.09, RRH=.09, BB=.03, FS=.03, on=.03)      # 차고는 바닥이 닿을 수 있어 마지막에
# 저울(-1 안정 ~ +1 속도)과 랩타임. 계산상 느려지는 변경은 권하지 않는다. 하나만 예외다:
# 뒤가 불안한 문제를 줄이는 변경은 내가 고른 셋업(home)보다 모두 합쳐 이만큼(초)까지 내준다: 추천을 여러 번 따라가도 더 쌓이지 않는다. 잰 값이 "나쁨"에 이르렀거나 직접 고른 문제면 다, 덜 심하면 그만큼 적게.
# 가운데 MID, 안정 끝 GIVE, 속도 쪽으로 NONE만큼 가면 0. EPS: 화면에 안 보이는(0.01초 안 되는) 크기라 느려진 것으로 보지 않는다
# NEAR: 내줄 수 있는 양에 더해도 화면(0.01초 자리)에는 같은 값으로 보이는 크기. 여러 항목을 한꺼번에 다시 계산하면 이만큼은 달라질 수 있다
GIVE, MID, NONE, EPS, NEAR = .1, .03, .5, .005, .004
# 두 셋업의 랩타임 견주기. SIT(초)보다 오래 쉬면 다른 자리에서 달린 것으로 본다
# 같은 셋업도 멈췄다 달리면 STOP(초)쯤, 다른 자리에서는 DAY(초)쯤, LATE(초)보다 오래 지나면 DAYS(초)쯤 다르게 나온다
# 레이스는 앞차와 타이어 아끼기 때문에 랩을 더 달려도 RACE(초)쯤 다르게 나온다(스틴트 40개의 앞뒤 반쪽)
# 타이어가 닳는 빠르기는 그날그날 달라서, 견주는 랩들의 타이어 나이가 한 랩 다를 때마다 WORN(초)씩 덜 확실하다
LOST = 2.5                                                  # 재 본 랩타임이 그 오차의 이만큼 넘게 느리면 계산과 상관없이 나빠진 것이다. 똑같이 빠른 두 셋업이 이렇게 나올 일은, 실수 없이 고르게 달리면 백에 한 번이 안 되고, 열 랩에 한 번 실수하면 백에 한두 번(두 랩만 견주면 두세 번), 많이 들쭉날쭉하면(0.45초) 백에 네댓 번(두 랩씩이면 일곱 번)이다
SIT, STOP, DAY, LATE, DAYS, RACE, WORN = 5400, .1, .3, 3 * 86400, .75, .45, .06
# LAP: 한 랩의 들쭉날쭉함(초, 표준편차)의 처음 값. 세 랩씩의 평균끼리는 NOISE["lap"](0.22초)이 된다. 사람마다 0.08초에서 0.5초까지 달라서 내 랩으로 고쳐 간다(sway). OWN: 처음 값을 몇 랩 본 것으로 칠지
# FEW: 바꾸기 앞뒤에서 견줄 가장 많은 랩 수. SLIPUP: 가운데 랩보다 들쭉날쭉함의 이만큼 배 넘게 느리면 실수한 랩이다. SOLO: 한 쪽이 한 랩뿐이면 그 랩이 실수였는지 알 수 없어서, 들쭉날쭉함을 이만큼 배로 본다
LAP, OWN, FEW, SLIPUP, SOLO = NOISE["lap"] / (2 / 3) ** .5, 4, 5, 5, 1.1


def drain(d):
    """이 변화(d)에서 코너에서 버는 것을 빼지 않고 센, 잃는 랩타임(초). 내 랩에서 배운 보정이 좋게 나와도 직선에서 잃는 것보다 작게 보지 않는다: 운전이 나아져 빨라진 것일 수 있고, 직선의 손해는 그대로 남는다"""
    return max(d["loss"], d["st"])


def toll(d):
    """이 변화(d)로 잃는다고 볼 랩타임(초). 느려질 것으로 보이면 코너에서 버는 것은 빼지 않는다: 안정을 위해 늘린 그립은 덜 미끄러지는 데 쓰고, 직선의 손해는 그대로 남는다"""
    return d["lap"] if d["lap"] <= 0 else max(d["lap"], drain(d))


def allow(bias):
    """이 저울에서 안정을 위해 계산상 잃어도 되는 랩타임(초). 설정 화면에 적는 숫자 그대로 쓰도록 0.01초 단위로 정한다"""
    return round(MID + (GIVE - MID) * min(1.0, -bias) if bias <= 0 else MID * max(0.0, 1 - bias / NONE), 2)


# 느낌 버튼: 묶음 → [(이름표, 버튼 글자, 해당 수치)]
FEEL_GROUPS = [
    ("뒤가 불안함", [("rear_in", "브레이킹·진입", ("in_rear",)), ("rear_slow", "저속 탈출", ("out_slow",)), ("rear_mid", "중속 탈출", ("out_mid",)),
                ("rear_fast", "고속 코너", ("out_fast",))]),
    ("앞이 안 돎", [("us_in", "진입", ("in_us",)), ("us_slow", "저속", ("mid_us_slow",)), ("us_mid", "중속", ("mid_us_mid",)), ("us_fast", "고속", ("mid_us_fast",))]),
    ("브레이크", [("brake", "밀림(잘 안 섬)", ("brk",)), ("lock", "앞바퀴 잠김", ("lockF",)), ("lockR", "뒷바퀴 잠김", ("lockR",))]),
    ("속도", [("top", "직선 속도 올리기", ("top",)), ("slow", "안정적인데 랩타임이 느림", ())]),
    ("타이어", [("wearF", "앞이 빨리 닳음", ("wearF", "tf")), ("wear", "뒤가 빨리 닳음", ("wearR", "tr"))]),
]
FEEL = {k: (f"{g}({n})" if g in ("뒤가 불안함", "앞이 안 돎") else f"{g} {n}" if k == "brake" else n, ms) for g, L in FEEL_GROUPS for k, n, ms in L}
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


def capped(m, lev, E=None):
    """고를 때와 이유를 적을 때 쓸 수치. severity는 1.6에서 멈춰서, 그보다 심한 문제는 줄여도 나아지는 것이 없다고 보게 된다. 그래서 CAP까지만 심한 것으로 본다(얼마나 줄어드는지는 그대로 센다).
    계산으로 구하는 수치(E)는 변화를 바로 세므로 그대로 둔다"""
    out = dict(m)
    for q, (ok, bad) in lev.items():
        if q in out and not (E and q in E.at):
            out[q] = min(out[q], ok + CAP * (bad - ok))
    for a, b in (("wearF", "wearR"), ("wearR", "wearF")):      # 마모는 앞뒤 비율로 본다
        if a in out and out.get(b, 0) > .05:
            out[a] = min(out[a], out[b] * (1.12 + .4 * CAP))
    return out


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


def told(q, v):
    """화면에 적을 (이름, 변화). 최고 속도는 모자란 만큼으로 세므로 부호를 뒤집어 "최고 속도 +0.5"로 적는다"""
    return ("최고 속도", -v) if q == "top" else (LABEL.get(q, "랩타임"), v)


def signed(v, n=2):
    """부호를 붙인 수. 반올림해서 0이면 ±"""
    t = f"{abs(v):.{n}f}"
    return ("±" if not float(t) else "+" if v > 0 else "−") + t


def apply_feel(m, feels, lev):
    """느낌 버튼은 신호가 못 잡은 문제를 '꽤 나쁨'으로 올려 준다."""
    m = {k: v for k, v in m.items() if k not in CHOSEN}
    last = "wearF" if (m.get("wearF") or 1.0) > (m.get("wearR") or 1.0) else "wear"      # 앞뒤 마모를 함께 골랐으면 실제로 더 닳는 쪽을 나중에 본다(나중에 본 쪽이 더 닳는 쪽이 된다)
    for f in sorted(feels, key=lambda f: (f == last, f)):      # 집합의 순서는 켤 때마다 다르다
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
        d.update({k: f[k][0] for k in ("st", "loss") if k in f})
        return out, d, s

    @staticmethod
    def exits(E, m, x, d, s):
        """고를 때 쓰는 변화와 오차: 트랙션 컨트롤 없이 밟고 나갈 때 뒤가 더 미끄러지는 몫을 탈출에 더한 것"""
        r = sum(n * E.exit.get(k, 0.0) for k, n in zip(KEYS, x)) if E else 0.0
        if not r:
            return d, s
        d, s = dict(d), dict(s)
        for q, y in SPIN.items():
            if q in d and q in m:
                d[q] += y * r * m[q]
                s[q] = math.hypot(s[q], .6 * y * r * m[q])
        return d, s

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

    def gain(self, car, purpose, bias, m, x, E):
        """이 셋업에서 x칸 바꾸면 계산상 얼마나 나아지는지(점수). 나빠지면 0보다 작다"""
        a, d, s = self.after(self.model.car(car), m, x, E, [0.0] * N)
        d, s = self.exits(E, m, x, d, s)
        return self.worth(m, {**a, **{q: m[q] + d[q] for q in SPIN if q in d}}, d, s, weights(purpose, bias))[0]

    def value(self, car, purpose, bias, m, x, E=None, done=None, felt=()):
        """m에서 x칸을 한꺼번에 바꾸는 카드의 (점수, 그 오차, 바꾼 뒤의 수치). 두 카드를 견줄 때 쓴다"""
        felt = set(felt) & set(m)
        w, m = weights(purpose, bias, 0.0, felt), capped(m, self.lev, E)
        a, d, s = self.after(self.model.car(car), m, x, E, done or [0.0] * N)
        if E:
            d, s = self.exits(E, m, x, d, s)
            a.update({q: m[q] + d[q] for q in SPIN if q in d})
            g, e = self.worth(m, a, d, s, w, felt)
        else:
            g, e = -w["lap"] * d["lap"] / .12, w["lap"] * s["lap"] / .12
        for q in d:                                    # 계산하지 않는 수치(잠김, 마모, 계산이 없는 차는 모두)는 심한 정도로 센다. 계산하는 차에서는 고른 문제만
            if q in w and q != "lap" and not (E and q in SCALE and (q in E.at or q in CHOSEN)) and (not E or q in felt):
                y = severity(q, m[q], self.lev, m) - severity(q, a[q], self.lev, a)
                g += w[q] * y * (.3 if felt and q not in felt and y > 0 else 1)
                e = math.hypot(e, w[q] * s[q] / (self.lev[q][1] - self.lev[q][0] if q in self.lev else .4 * (m.get("wearR" if q == "wearF" else "wearF") or 1.0)))
        return g, e, a

    def pick(self, car, purpose, setup, m, bias=0.0, gap=0.0, slack=0.0, anchor=None, keys=None, skip=(), count=2,
             race_m=None, tried=None, envelope=None, felt=(), E=None, done=None, race_E=None, left=None, spent=None, ban=(), room=None, cont=None, home=None,
             start=None, fresh=(), kept=None, turn=None, only=None):
        """바꿀 항목을 하나씩 고른다. 돌려주는 값: [(항목, 칸, 점수 이득, 변화, 오차, 더 나아질 확률)]

        E: 이 셋업에서 계산한 변화, done: E를 계산한 셋업과 지금 셋업의 차이(칸). race_E: 레이스 주행의 것
        tried: 바꿨더니 더 나빴던 쪽 {(항목, 올렸는지): (이 값 너머로는 권하지 않는다, 이 값을 넘으면 점수를 낮춘다)}. 없는 값은 None
        left: 여러 번에 나눠 고를 때, 고른 문제 가운데 앞에서 아직 손대지 못한 것(없으면 전부)
        spent: 추천을 따라오며, 그리고 앞에서 고른 것으로 이미 잃은 랩타임(퀄리 주행으로 계산한 것, 레이스 주행으로 계산한 것)
        ban: 고르지 않을 (항목, 올리는 쪽인지). 뒤에 값을 붙이면 그 값을 넘는 것만 고르지 않는다. room: 뒤의 안정을 위해 잃어도 되는 랩타임(없으면 저울 자리에서 정한다)
        cont: 앞에서 고른 것에 이어서 더 고를 때, 앞에서 처음 고른 것의 점수(이어서 고르는 것은 처음 고르는 것과 문턱이 다르다)
        home: 항목마다 내가 고른 값. 여기서 멀어질수록 이득을 줄여서 본다(없으면 지금 셋업)
        kept: 이어받은 앞 셋업들에서 고른 문제와, 다시 이만큼까지는 커져도 되는 양(None이면 따지지 않는다). 이것을 다시 키우거나 추천으로 옮긴 값을 되돌리는 변경은 권하지 않는다.
              지금 고른 문제를 줄이는 변경이면 다른 것으로는 그 절반도 못 줄일 때만 권하고, 그때 다시 커지는 문제가 self.again에 남는다
        turn: 고른 문제 가운데 지난 추천이 손대지 못한 것. 이것부터 고친다
        only: 이미 권한 변경 [(항목, 칸)]. 주면 이것만 차례로 지금 수치로 다시 고른다. 권하면 안 되는 까닭(범위, 뺀 항목, 바꿨더니 나빴던 쪽, 느려짐)이 생기지 않았으면 이득이 문턱에 조금 못 미쳐도 고른다
        start: 이 카드를 고르기 전의 셋업(없으면 setup). fresh: 고른 문제 가운데 이어받은 앞 셋업들에서는 고르지 않았던 것. 계산이 없는 차에서 같은 항목을 되풀이해 옮기지 않게 하는 데 쓴다
        프론트 윙을 내리는 변경은 고르지 않는다. 남은 고른 문제를 줄일 것이 달리 없을 때 그것만 한 번 보고, 문턱을 모두 넘으면(전에는 권했을 것이면) 그것이 줄이는 고른 문제가 self.fwkept에 남는다.
        문턱을 못 넘은 프론트 윙 내리기는 다른 항목이 남긴 것이 없을 때만 self.second·self.costly에 남는다(화면은 왜 못 권하는지만 적고 그 변경은 적지 않는다)
        끝나면 self.end에 고른 뒤의 셋업·수치·칸 수·잃은 랩타임과 고른 것마다 잃어도 된다고 본 양이 남는다(이어서 고를 때 쓴다)"""
        tried = tried or {}
        B = self.model.car(car)
        w = weights(purpose, bias, slack * min(1.0, max(0.0, gap) / .3), felt)
        wr = weights("race", bias) if race_m else None
        keys = [k for k in (keys or KEYS) if k not in skip]
        m, race_m = capped(m, self.lev, E), race_m and capped(race_m, self.lev, race_E)
        cur, mm, rm, out = dict(setup), dict(m), dict(race_m or {}), []
        felt = set(felt) & set(m)
        left0 = set(felt) if left is None else set(left) & felt
        todo = left0 & set(turn or ()) or set(left0)   # 고른 문제 중 아직 손대지 않은 것
        room = allow(bias) if room is None else room   # 안정을 위해 잃어도 되는 랩타임
        lost, lost_r = spent or (0.0, 0.0)             # 지금까지 잃은 양(레이스 주행으로 계산한 것은 따로)
        grants = []                                    # 고른 것마다, 뒤의 안정을 위해 잃어도 된다고 본 랩타임(느려지지 않는 것은 0)
        self.costly = None                             # 고른 문제를 줄이고 권할 만하지만 랩타임을 잃어서 뺀 것 가운데 가장 나은 것
        self.full = False                              # 느낌을 안 골랐을 때: 권할 만한 것이 있지만 지금까지 내준 랩타임 때문에 뺐는지
        push = max((severity(q, m.get(q), self.lev, m) for q in ("in_us", "mid_us_slow", "mid_us_mid", "mid_us_fast")), default=0) > .6
        sev = lambda q, M_: severity(q, M_.get(q), self.lev, M_)
        done = list(done) if done else [0.0] * N
        home, start, fresh, seen = home or setup, start or setup, set(fresh) & felt, {}
        need = NEED[0] if slack > .3 and (gap > .12 or push) else NEED[1]

        def ride(k, n, M_, E_):
            """지금까지 고른 것에서 k를 n칸 더 바꾸면: (바꾼 뒤의 수치, 고를 때 쓰는 변화와 오차, 계산한 그대로의 변화와 오차)"""
            x = [0.0] * N
            x[IDX[k]] = n
            a, d0, s0 = self.after(B, M_, x, E_, done)
            d, s = self.exits(E_, M_, x, d0, s0)
            return {**a, **{q: M_[q] + d[q] for q in SPIN if q in d}}, d, s, d0, s0

        def look(k, n):
            if (k, n) not in seen:
                seen[k, n] = ride(k, n, mm, E)
            return seen[k, n]

        def beyond(k, n):
            """뒤 윙을 내가 고른 값에서 WING칸보다 더 멀리 옮기는 변경인가. 추천을 여러 번 따라도 윙은 거기까지만 간다"""
            a, b = cur[k] - home[k], cur[k] + n * STEP[k] - home[k]
            return k == "RW" and abs(b) > max(WING, abs(a))

        # 예전 버전의 추천으로 너무 멀리 간 뒤 윙은 돌려놓는다
        shut = lambda k, n: any(b[:2] == (k, n > 0) and (len(b) < 3 or (cur[k] + n * STEP[k] - b[2]) * n > 0) for b in ban)
        stray = lambda k, n: k == "RW" and (cur[k] - home[k]) * n < 0 and abs(cur[k] - home[k]) > WING

        def undone(k, n):
            """추천으로 옮긴 값을 도로 내가 고른 값 쪽으로 되돌리는 변경인가. 내 최고 기록보다 느려졌으면 그때 값 쪽으로는 돌아가도 된다"""
            return (cur[k] - home[k]) * n < 0 and not stray(k, n) and not (anchor and gap > .1 and (anchor[k] - cur[k]) * n > 0)

        def hurt(k, n, a, d):
            """앞 셋업에서 고른 문제 가운데 이 변경이 다시 키우는 것"""
            worse_ = lambda q: d[q] > max(LITTLE if q in WHERE else .1 * SCALE[q], kept[q]) if calc(q) else d[q] > 0 if q in CHOSEN else sev(q, a) - sev(q, mm) > .02
            if not kept or stray(k, n):
                return set()
            if E and any(q in kept for q in CHOSEN):   # 최고 속도와 제동은 지금 고르지 않았으면 d에 없다
                x = [0.0] * N
                x[IDX[k]] = n
                d = {**{q: y for q, y in E.move(done, x).items() if q in CHOSEN}, **d}
            return {q for q in kept if q in d and worse_(q)}

        def past(k, n, i):
            """바꿨더니 더 나빴던 쪽으로 다시 가는 변경인가(i=0: 지금과 비슷한 셋업에서, 1: 어떤 셋업에서든)"""
            x = tried.get((k, n > 0), (None, None))[i]
            return x is not None and (cur[k] + n * STEP[k] - x) * n > 0
        worse = lambda k, n: E is not None and past(k, n, 0)
        calc = lambda q: E is not None and q in SCALE and (q in E.at or q in CHOSEN)      # 계산으로 구하는 수치인지
        free = lambda d: E is not None and max(d["lap"], drain(d)) <= EPS      # 잃는 랩타임이 없는 변경인지

        soft = set()                                   # 계산이 없는 차에서 프론트 윙을 내리면 줄어들 뒤 문제. 눈에 띄게(SMALL) 줄이는 다른 항목이면 줄인다고 본다

        def helps(q, k, n, a, d, s):
            """이 변경이 고른 문제 q를 실제로 줄이나. 원래 관계가 있는 항목만 인정한다(우연히 배운 값은 빼고)."""
            if calc(q):                                # 최고 속도와 제동은 더 확실할 때만. 미끄럼은 열에 여섯쯤 맞으면 되고, 랩타임을 잃지 않는 변경은 덜 확실해도 해 볼 만하다: 더 엄하면 오차가 작은 뒤 윙만 남는다
                return d[q] < -max(.1 * SCALE[q] if q in CHOSEN else LITTLE, (.85 if q in CHOSEN else .1 if free(d) else .25) * s[q])
            pr = PRIOR[q].get(k)
            if not pr:
                return False
            if q in CHOSEN:                            # 효과가 아직 불확실한 것은 맞는 방향이면 시험할 가치가 있다
                return pr[0] * n < 0 and d[q] < .5 * s[q] and (.8 * s[q] - d[q]) / (self.lev[q][1] - self.lev[q][0]) > .04
            if pr[0] * n > 0 and d[q] > -2 * s[q]:     # 알려진 방향과 반대로 배운 것은 근거가 뚜렷할 때만
                return False
            return sev(q, mm) - sev(q, a) > .04 or q in soft and d[q] <= -SMALL.get(q, .05)

        # (계산이 없는 차) k를 n칸 옮기면 q가 나빠진다고 알려져 있나. 관계가 없는 항목에도 배우다 보면 아주 작은 값이 남는데, 최고 속도와 제동은 그것까지 나빠지는 것으로 보면 좋은 항목을 막는다
        known = lambda q, k, n: PRIOR[q].get(k, (0,))[0] * n > 0

        def undo(q, k, n, a, d, s):
            """덤으로 고르는 것이 이미 손본 문제 q를 되돌리나"""
            if calc(q):                                # 지금까지 줄인 양을 눈에 띄게 돌려주면 안 된다
                return d[q] > min(.1 * SCALE[q], max(.01 * SCALE[q], .15 * (m[q] - mm[q])))
            return d[q] > 0 and known(q, k, n) if q in CHOSEN else sev(q, a) - sev(q, mm) > .02

        def spoils(q, k, n, a, d, s):
            """(계산이 없는 차) 함께 고른 문제 q를 정말 키우나. 키운다고 알려진 항목이거나, 내 주행에 그 근거가 뚜렷할 때만이다.
            마모는 앞뒤 비율로 보므로 반대쪽 타이어가 덜 닳아도 이쪽이 심해진 것으로 나오고, 관계가 없는 항목에도 우연히 배운 작은 값이 남는다"""
            return undo(q, k, n, a, d, s) and (known(q, k, n) or d[q] > 2 * s[q])

        loose = felt & STABLE & set(WHERE)

        def owed(k, n, a, d, s):
            """(계산이 없는 차) 추천으로 옮긴 항목을 도로 옮겨도 되나: 이번에 새로 고른 문제를 줄이거나, 뒤가 불안하다고 했을 때 리어 타이어 압력을 내리는 것. 그때는 리어 타이어 압력을 올리지 않으므로 되풀이되지 않는다(올리면 덜 미끄러진다는 근거가 뚜렷한 차는 올릴 수 있으므로 아니다)"""
            return k == "RT" and n < 0 and any(d[q] < 2 * s[q] for q in loose) or any(helps(q, k, n, a, d, s) for q in fresh)

        def back(q, k, n, d, s):
            """(계산이 없는 차) 추천으로 옮긴 항목을 도로 옮기면 함께 고른 문제 q가 조금이라도 나빠지나. 그 문제와 관계가 알려진 항목만 본다"""
            return known(q, k, n) and d[q] > (-1.5 * s[q] if q in CHOSEN else LITTLE if q in WHERE else 0)

        def total(q, k, n):
            """(계산이 없는 차) 이 카드에서 지금까지 고른 것에 k를 n칸 더하면, q가 카드를 고르기 전보다 얼마나 커지나"""
            x = [round((cur[j] - start[j]) / STEP[j]) for j in KEYS]
            x[IDX[k]] += n
            return B[q].predict(x)[0]

        def wrong(q, k, n, d, s):
            """최고 속도나 제동을 원하는데 거꾸로 가는 변경인가"""
            if calc(q):
                return d[q] > .03 * SCALE[q]
            return PRIOR[q].get(k, (0,))[0] * n > 0 and d[q] > -1.5 * s[q]

        def cut(q, a):
            """고른 문제 q가 줄어드는 양"""
            return mm[q] - a[q] if calc(q) else sev(q, mm) - sev(q, a)

        # 내가 고른 값에서 이미 그쪽으로 옮긴 만큼 이득을 줄여서 본다(LESS)
        fade = lambda k, n: LESS[k] ** max(0.0, (cur[k] - home[k]) / STEP[k] / max(MOVES[k]) * (1 if n > 0 else -1))

        def eases(c):
            """후보 c가 고른 문제를 줄이는 정도(문제마다 다른 단위를 맞춘 것). 가장 많이 줄이는 문제로 본다"""
            return max((cut(q, c[5]) / (SCALE[q] if calc(q) else 1) for q in todo), default=0.0)

        def instead(x, c):
            """뒤 윙을 세우는 변경 c 대신 할 만한 변경인가. 직선에서 잃지 않으면서 고른 문제를 윙의 STEAD만큼은 줄이는 것(이미 두 번 옮긴 항목은 빼고). 덤으로 고를 때는 윙이 줄이는 문제마다 그래야 한다"""
            f = fade(*x[:2])
            part = STEAD[f < 1]
            return f > .5 and (eases(x) >= part * eases(c) if todo else all(cut(q, x[5]) >= part * cut(q, c[5]) for q in felt if calc(q) and cut(q, c[5]) > LITTLE))

        def over(k, n, a, d, s, rd=None, had=None):
            """이 변경이 계산상 랩타임을 너무 잃나. 뒤가 불안한 문제를 줄이는 변경만, 그 문제가 심한 만큼(직접 골랐으면 다) room까지 잃어도 된다"""
            net = (rd or d)["lap"] if E else d["lap"] - s["lap"]      # 계산이 없는 차는 일반적인 경향으로도 뚜렷이 느려질 때만 막는다
            if net <= 0:                               # 느려지지 않는 변경은 앞에서 얼마를 내줬든 막지 않는다
                return False
            lap = toll(rd or d) if E else net
            bad = max((1.0 if q in felt else sev(q, mm) for q in STABLE if q in d and helps(q, k, n, a, d, s)), default=0.0)
            had = lost if had is None else had
            if had + lap <= max(EPS, room * min(1.0, bad) + NEAR):
                return False
            return net > EPS or had + lap > max(EPS, room + NEAR)      # 다른 문제를 고치는 변경은 하나로는 느려지는 것이 눈에 안 보일 때만. 직선 손해까지 모두 세어 room까지다

        def most(q, used, fw=False):
            """남은 후보 중 하나로 고른 문제 q를 가장 많이 줄이는 양. 프론트 윙을 내리는 것은 빼고 센다(fw: 그것만 센다)"""
            v = 0.0
            for k in keys:
                for n in MOVES[k]:
                    if (k == "FW" and n < 0) == fw and k not in used and not shut(k, n) and not beyond(k, n) and LIMIT[k][0] <= cur[k] + n * STEP[k] <= LIMIT[k][1] and not (E and k == "FRH" and n < 0 and not E.sure) and not worse(k, n):
                        a, d, s, *_ = look(k, n)
                        if q in d and helps(q, k, n, a, d, s) and not over(k, n, a, d, s):      # 권할 수 있는 것 가운데서
                            v = max(v, cut(q, a))
            return v

        high = "top" in todo and "RW" in keys and stray("RW", -1)      # 예전 버전의 추천으로 멀리 올린 뒤 윙이 있으면 최고 속도는 그 윙부터 내린다
        self.second = None                             # 고른 문제에 그나마 나은 변경(권할 만하지는 않은 것)
        self.again = {}                                # 고른 항목 → 그것이 다시 키우는, 앞 셋업에서 고른 문제
        self.held = set()                              # 권할 만하지만 지난번에 더 나빴던 쪽이라 뺀 항목
        self.fwkept = set()                            # 프론트 윙을 내리면 나아지고 전에는 권했을 것이지만 권하지 않은 고른 문제
        last, peak = None, {}                          # last: 남은 문제를 줄일 것이 달리 없어서 프론트 윙 내리기만 보는 중(고르지는 않는다). 보고 나면 "more" 나머지에서 고르고, "stop" 멈춘다
        while len(out) < (len(only) if only else count):
            base = self.score(rm, wr) * .6 if wr else 0
            tops = ([], []), ([], [])                  # 항목마다 가장 나은 변경과, 잃는 랩타임이 없는 것 가운데 가장 나은 변경. 앞의 짝은 앞 셋업에서 고른 문제를 건드리지 않는 것, 뒤의 짝은 다시 키우거나 추천으로 옮긴 값을 되돌리는 것
            used = {k for k, *_ in out}
            if not last:                               # 다시 볼 때는 수치가 그대로라 계산해 둔 것을 쓴다
                seen.clear()
                peak = {q: most(q, used) for q in todo} if E and not only else {}
            much = {q: max(y, most(q, used, True) if last else 0.0) * (.5 if q in CHOSEN else .2 if calc(q) else .3) for q, y in peak.items()}
            mark, ok = (self.second, self.costly, set(self.held)), set()      # mark: 다시 보기 전에 다른 항목이 남긴 것. ok: 다시 본 프론트 윙 내리기가 문턱을 모두 넘었으면 그것이 줄이는 고른 문제
            for k in [k for k in keys if k == only[len(out)][0]] if only else keys:
                if k in used or (out and GROUP[k] == GROUP[out[0][0]] and GROUP[k] != "arb" and not only):
                    continue
                (lo, hi), row = LIMIT[k], []
                for n in [only[len(out)][1]] if only else MOVES[k]:
                    if (k == "FW" and n < 0) != bool(last):      # 프론트 윙을 내리는 것은 고르지 않는다. 다시 볼 때는 그것만 본다
                        continue
                    v = cur[k] + n * STEP[k]
                    if not lo <= v <= hi or shut(k, n) or beyond(k, n) or (E and k == "FRH" and n < 0 and not E.sure):      # 차고를 잰 적이 없으면 앞을 더 낮추라고 하지 않는다
                        continue
                    a, d, s, d0, s0 = look(k, n)
                    if todo and not only and not any(helps(q, k, n, a, d, s) and cut(q, a) >= (0 if high and k == "RW" else much.get(q, 0)) for q in todo):
                        continue                       # 고른 문제를 거의 못 고치면서 다른 이득으로 올라온 것도 뺀다
                    if not only and any(q in felt and wrong(q, k, n, d, s) for q in CHOSEN) and not any(helps(q, k, n, a, d, s) for q in felt):
                        continue                       # 최고 속도를 원하는데 윙을 더 세우는 식의 거꾸로 된 변경은 확실히 배웠을 때만
                    if not only and felt and not todo and any(undo(q, k, n, a, d, s) for q in felt) and not any(helps(q, k, n, a, d, s) for q in felt):
                        continue                       # 덤으로 고르는 것이 고른 문제를 되돌리면 안 된다
                    if not E and not only and felt & FRONT and not todo and any(d.get(q, 0.0) > SMALL[q] for q in FRONT):
                        continue                       # 앞이 안 돈다고 했으면 다른 코너에서라도 앞을 더 둔하게 하는 것은 덤으로 고르지 않는다(계산이 없는 차)
                    if not E and not only and not last and start[k] != home[k] and not stray(k, n) and not owed(k, n, a, d, s) \
                            and any(spoils(q, k, n, a, d, s) or (start[k] - home[k]) * n < 0 and back(q, k, n, d, s) for q in felt):
                        continue                       # 계산이 없는 차: 추천으로 이미 옮긴 항목을, 함께 고른 다른 문제를 키우면서 다시 옮기지 않는다(되돌리는 쪽은 조금만 키워도). 그러면 카드마다 올렸다 내렸다 한다
                    if not E and not only and not last and k == "RT" and n > 0 and any(d[q] > -2 * s[q] for q in loose):
                        continue                       # 계산이 없는 차: 뒤가 불안하다고 했으면 직선 속도 때문에 리어 타이어 압력을 올리지 않는다(올리면 덜 미끄러진다는 근거가 뚜렷하면 다르다). 시속 0.1km쯤 얻고, 어느 코너에서나 뒤가 더 미끄러진다
                    if not E and not only and k == "FW" and n > 0 and any(total(q, k, n) > SMALL[q] for q in loose):
                        continue                       # 계산이 없는 차: 뒤가 불안하다고 했으면, 이 카드 전체로 그 문제가 눈에 띄게 커지는데 프론트 윙을 올리지는 않는다(1.5.0은 그때 프론트 윙을 내렸다)
                    if soft and todo and (d["lap"] > s["lap"] or any(d.get(q, 0.0) > SMALL[q] for q in WHERE) or any(d.get(q, 0.0) > SMALL[q] + 1e-9 if q in CHOSEN else spoils(q, k, n, a, d, s) for q in felt)
                                          or kept is not None and (undone(k, n) or hurt(k, n, a, d)) and not owed(k, n, a, d, s)):
                        continue                       # 조금만 돕는 항목은 값이 들지 않을 때만 권한다: 랩타임을 잃거나, 어느 미끄럼을 눈에 띄게 키우거나, 함께 고른 문제를 키우거나(최고 속도와 제동은 눈에 띌 때만), 앞서 고친 것을 되돌리면 뺀다
                    sore, cure = hurt(k, n, a, d), any(d.get(q, 0.0) < 0 if only else helps(q, k, n, a, d, s) for q in felt)
                    if kept is not None and not cure and (undone(k, n) or sore and d["lap"] + (0 if E else s["lap"]) > -WORTH):
                        continue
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
                        for q in sorted(felt):         # 계산하지 않는 문제(잠김, 마모)를 골랐으면 그 효과와 오차도 함께 따진다
                            if q in d and not calc(q):
                                gf += w[q] * (sev(q, mm) - sev(q, a))
                                o = mm.get("wearR" if q == "wearF" else "wearF") or 1.0
                                e0 = math.hypot(e0, w[q] * s[q] / (self.lev[q][1] - self.lev[q][0] if q in self.lev else .4 * o))
                    else:
                        g -= w["lap"] * d["lap"] / .12
                    if wr:
                        ra, rd, rs, *_ = ride(k, n, rm, race_E)
                        slow = slow or bool(race_E) and over(k, n, a, d, s, rd, lost_r)      # 레이스 주행으로 계산해도 느려지면 안 된다
                        g -= .6 * self.score(ra, wr)
                        if race_E and E:
                            g1, e1 = self.worth(rm, ra, rd, rs, dict(wr, lap=0.0))
                            g0, e0 = g0 + .3 * g1, e0 + .3 * e1
                    if E:
                        g += g0
                        p = chance(g0 + gf, e0)
                        if todo and not out and (not self.second or p > self.second[4]):
                            self.second = (k, n, d0, s0, p)
                        if only:
                            pass                       # 권한 것을 계속 권할지는 카드 전체의 점수로 정한다(Engine.advice)
                        elif any(helps(q, k, n, a, d, s) for q in felt):
                            if p < (.5 if free(d) else .55) and not (high and k == "RW"):      # 고른 문제를 줄이는 것은 절반보다 조금만 나아도 해 볼 만하다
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
                    if g > 0 and not (soft and todo):  # 프론트 윙 몫으로 한 번 더 볼 때는 값이 들지 않는 변경만 보므로, 많이 옮긴 항목이라고 이득을 줄여 보지 않는다
                        g *= fade(k, n)
                    g -= COST.get(k, .015) + .012 * abs(n) / max(MOVES[k])
                    if anchor and gap > .1:            # 내가 빨랐던 셋업 쪽이면 가산(안정성에 여유가 있을 때 더)
                        far = (anchor[k] - cur[k]) / STEP[k]
                        if far * n > 0 and abs(far) >= 1 and abs(n) <= abs(far) + 1:
                            g += (.10 + .30 * slack) * min(1, gap / .35) * min(1.0, abs(n) / max(2, abs(far) * .4)) * (1 if k in TURN else .25) * (.5 if E else 1)
                    if slack and gap > .1 and not E:   # 안정적인데 느리면 앞이 더 도는 쪽을 산다
                        if k == "RW" and n < 0:        # 윙은 안정감의 바탕이라 나중에 뺀다
                            g -= .15
                        g -= 1.6 * slack * min(1, gap / .3) * (.5 * d.get("mid_us_slow", 0) + .5 * d.get("mid_us_mid", 0) + .6 * d.get("in_us", 0))
                    if envelope:                       # 정해 둔 범위를 벗어날수록 조심한다
                        lo2, hi2 = envelope[k]
                        out0, out1 = max(lo2 - cur[k], cur[k] - hi2, 0), max(lo2 - v, v - hi2, 0)
                        # 계산이 없는 차에서 범위 안으로 돌아온다는 것만으로는 이득이 아니다(아는 효과는 모두 손해인데 권하게 된다)
                        g -= .30 * (out1 - out0 if E else max(0.0, out1 - out0)) / STEP[k] / max(MOVES[k])
                    if slow:
                        if E and any(helps(q, k, n, a, d, s) for q in felt) and g >= (-.3 if todo else need) and (not self.costly or g > self.costly[4]):
                            self.costly = (k, n, d0, s0, g)
                        if E and not (felt or out) and g > need and not over(k, n, a, d, s, None, 0.0) and not (wr and race_E and over(k, n, a, d, s, rd, 0.0)):
                            self.full = True
                        continue
                    if bar:
                        if g > need:
                            self.held.add(k)
                        continue
                    if past(k, n, 1):
                        g -= .25
                    if last:
                        if g >= -.3:                   # 고를 만했으면(남은 문제가 있을 때의 문턱 least) 그것이 줄이는 고른 문제를 적어 둔다. 미끄럼은 눈에 띄게 줄어들 때만: 계산한 변화가 SMALL보다 작으면 시험 주행에서 방향도 반밖에 안 맞았다
                            ok |= {q for q in todo if helps(q, k, n, a, d, s) and cut(q, a) >= much.get(q, 0) and (q not in WHERE or d[q] <= -SMALL[q])}
                        continue
                    row.append((k, n, g, d, s, a, p if E else None, d0, s0, sore if cure else set(), cure and kept is not None and undone(k, n)))
                for i, j in ((i, j) for i in (0, 1) for j in (0, 1)):
                    L_ = [c for c in row if bool(c[9] or c[10]) == i and (not j or free(c[3]))]
                    top = max(L_, key=lambda c: c[2], default=None)
                    if top:
                        tops[i][j].append((math.inf if high and k == "RW" else top[2],
                                           max((c for c in L_ if c[1] * top[1] > 0 and c[2] >= top[2] - ALIKE), key=lambda c: abs(c[1])) if E and todo else top))
            if last:
                if ok:                                 # 프론트 윙을 내리면 나아질 수 있지만 권하지 않는다. 화면이 그렇게 적으므로, 다시 보는 동안 프론트 윙이 남긴 것은 지운다
                    self.fwkept |= ok
                    self.second, self.costly, self.held = mark
                elif mark[0] or mark[1]:               # 왜 못 권하는지는 전과 같이 남긴다. 다른 항목이 남긴 것이 있으면 그것만 남긴다: 섞이면 프론트 윙 때문에 적는 "랩타임을 잃습니다"가 다른 항목에도 해당하는 말이 된다
                    self.second, self.costly = mark[:2]
                if not E and ok & STABLE and not soft:      # 계산이 없는 차: 뒤 문제를 프론트 윙만큼은 못 줄여도 눈에 띄게 줄이는 다른 항목이 있으면 그것을 권한다. 1.5.0은 그것을 프론트 윙과 함께 덤으로 권했다
                    soft, last = ok & STABLE, None
                    continue
                if last == "stop":
                    break
                todo, last, soft = set(), None, set()  # 전처럼 나머지에서 고른다
                continue
            if only and not (tops[0][0] or tops[1][0]):      # 이제는 권하면 안 되는 변경이다
                break
            if not (tops[0][0] or tops[1][0]) and todo and out:      # 남은 문제를 풀 항목이 없으면 나머지에서 고른다. 그 전에 프론트 윙 내리기를 본다
                last = "more"
                continue
            least = -math.inf if only else .03 if soft and todo else -.3 if todo else need if not out and cont is None else max(NEED[2], .3 * (out[0][2] if out else cont)) if not felt else .03
            best, most_ = [], []
            for L_, F_ in tops:
                c = max((x for x in L_ if x[1][2] >= least), key=lambda x: x[0], default=(0, None))[1]
                most_.append(eases(c) if c else 0.0)
                if c and felt and c[0] == "RW" and c[1] > 0 and not free(c[3]):      # 뒤 윙을 세우면 직선에서 잃는다. 그 대신 할 만한 다른 항목이 있으면 그것부터
                    c = max((x for x in F_ if x[1][2] >= least and instead(x[1], c)), key=lambda x: x[0], default=(0, c))[1]
                best.append(c)
            # 앞 셋업에서 고른 문제를 건드리지 않는 것이 먼저다. 그것으로는 지금 고른 문제를 절반도 못 줄이면 다른 쪽을 권하고, 다시 커질 수 있다고 적는다
            best = best[1] if best[1] and (not best[0] or todo and not (high and best[0][0] == "RW") and most_[0] < .5 * eases(best[1])) else best[0]
            if not best and todo != left0 and todo and not out:      # 지난번에 못 고친 문제를 이번에도 못 고치면 고른 것 모두에서 찾는다
                todo = set(left0)
                continue
            if not best and todo:                      # 고른 문제를 줄일 것이 달리 없다: 멈추기 전에 프론트 윙 내리기를 본다
                last = "stop"
                continue
            if not best:
                break
            k, n, g, d, s, a, p, d0, s0, sore, _ = best
            high = False
            if sore:
                self.again[k] = sore
            out.append((k, n, g, d0, s0, p))
            dl = max(0.0, toll(d) if E else d["lap"] - s["lap"])
            lost += dl
            grants.append(room * min(1.0, max((1.0 if q in felt else sev(q, mm) for q in STABLE if q in d and helps(q, k, n, a, d, s)), default=0.0)) if dl > 0 else 0.0)
            cur[k] = round(cur[k] + n * STEP[k], 1)
            left0 = {q for q in left0 if not helps(q, k, n, a, d, s)}
            todo = todo & left0 or set(left0)
            mm = a
            if wr:
                rm, rd, *_ = ride(k, n, rm, race_E)
                lost_r += max(0.0, toll(rd)) if race_E else 0.0
            done[IDX[k]] += n
        self.left = left0
        self.end = dict(setup=cur, m=mm, rm=rm if wr else None, done=done, lost=lost, lost_r=lost_r, grants=grants)
        return out

    def reason(self, m, p, w, felt, E):
        """계산으로 고른 항목의 이유: 점수에 가장 크게 기여한 것부터. felt: 고른 문제 가운데 이번 추천이 줄이는 것. 화면에 적는 변화는 계산한 그대로다"""
        k, n, g, d0, s0, c = p
        x = [0.0] * N
        x[IDX[k]] = n
        d, s = self.exits(E, m, x, d0, s0)
        L = [(-w[q] * self.need(q, m[q] + d[q] / 2) * d[q] / SCALE[q], q) for q in SCALE if q in d and w.get(q)]
        L.append((-w["lap"] * d["lap"] / .12, "lap"))
        for q in ("spin", "lockF", "lockR", "tf", "tr", "wearF", "wearR"):
            if q in d and w.get(q) and k in PRIOR[q]:  # 원래 관계가 있는 항목만 이유로 든다
                b = {**m, q: m[q] + d[q]}
                L.append((w[q] * (severity(q, m[q], self.lev, m) - severity(q, b[q], self.lev, b)), q))
        least = lambda q: LITTLE if q in WHERE else .005 if q == "lap" else SMALL.get(q, .005)
        own = lambda v, q: q in felt and v > 0 and (q not in SCALE or d[q] < -max(least(q), .5 * s[q]))
        L = sorted((y for y in L if abs(d[y[1]]) >= least(y[1]) or own(*y)), key=lambda y: (own(*y), y[0]), reverse=True)
        floor = GROUP[k] in ("height", "susp") and E.low < 2 and E.delta(x)["low"] > .3
        gain, loss = [x for x in L if x[0] > .02], sorted(x for x in L if x[0] < -.02)
        top = gain[0][1] if gain else None
        dec = lambda q: round(d0[q], 5 if q == "lap" else 2)      # 랩타임은 항목 옆에 적는 값과 같은 자리까지 줘야 화면에서 같은 수가 된다. 반올림은 화면에서 한 번만 한다
        eff = [dict(zip(("name", "d"), told(q, dec(q))), unit=UNIT[q], good=good) for L_, good in ((gain[:2], True), (loss[:1], False)) for _, q in L_ if dec(q)]
        why = ("바닥이 노면에 끌려 잃는 속도를 줄입니다." if floor else "직선에서 더 빨라집니다." if d["st"] <= .5 * d["lap"] else "코너를 조금 더 빠르게 돌 수 있습니다.") if top == "lap" \
            else CURE[top] if top else "조금 나아질 수 있지만, 효과가 작아 달려 봐야 압니다."
        short, src = "랩타임 줄이기" if top == "lap" else SHORT[top] if top else "효과 작음", f"게임에서 잰 값으로 내 {E.n}랩을 계산"
        if top in SPIN and top != "out_slow" and d[top] - d0[top] < min(0.0, d0[top]):      # 계산보다 시험에서 잰 것이 큰 까닭이면 그렇게 말한다. 2단 코너에서는 시험해도 달라지지 않았다
            why += f" 시속 130km 코너를 트랙션 컨트롤 없이 풀스로틀로 나가는 시험에서는 이만큼 바꾸면 뒤가 약 {max(1, round(-100 * n * E.exit[k]))}% 덜 미끄러졌습니다."
            src = "트랙션 컨트롤을 끄고 게임에서 시험한 값"
        elif top not in SPIN and n * E.exit.get(k, 0.0) > .05:      # 고를 때 세는 손해는 숨기지 않는다
            why += f" 대신 트랙션 컨트롤 없이 풀스로틀로 탈출하면 뒤가 더 미끄러질 수 있습니다(시속 130km 코너 시험에서 약 {round(100 * n * E.exit[k])}%)."
        return dict(why=why, short=short, src=src, metric=top, eff=eff)

    def explain(self, car, purpose, setup, m, p, bias=0.0, slack=0.0, gap=0.0, anchor=None, real=None, felt=(), E=None):
        """고른 항목 하나를 말로 푼다."""
        k, n, g, d, s, c = p
        m = capped(m, self.lev, E)
        w = weights(purpose, bias, 0.0, felt)
        row = dict(k=k, name=NAME[k], frm=fmt(k, setup[k]), to=fmt(k, round(setup[k] + n * STEP[k], 1)), n=n)
        if E:
            return dict(row, p=round(c, 2), lap=round(d["lap"], 5), st=round(d["st"], 5), sd=round(s["lap"], 5), **self.reason(m, p, w, felt, E))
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
        tries = []
        for q in CHOSEN:                               # 효과가 확실하지 않아도 이것 때문에 골랐다면 그렇게 말한다
            if q in d and PRIOR[q].get(k, (0,))[0] * n < 0 and not any(y == q for _, y, _ in gain):
                e = w[q] * min(.8 * s[q], 1.0) / (self.lev[q][1] - self.lev[q][0])
                if e > .03:                            # 나빠질 것으로 나오면 이득으로 적지 않는다
                    gain.append((e, q, d[q])) if d[q] < 0 else tries.append((e, q))
        gain.sort(key=lambda x: (x[1] in felt, x[0]), reverse=True)
        loss.sort(reverse=True)
        test = max(tries)[1] if tries and not gain else None      # 달리 좋아지는 것이 없으면 시험이라고 한다
        top = gain[0][1] if gain else test
        far = anchor and (anchor[k] - setup[k]) * n > 0
        if not top and far and gap > .1:
            why = f"{'탈출은 안정적인데 ' if slack > .15 else ''}내 최고 기록보다 {real if real is not None else gap:.2f}초 느립니다. 그때 셋업({fmt(k, anchor[k])}) 쪽으로 조금 돌립니다."
            src, short = "내 최고 기록", "내 최고 기록 쪽으로"
        elif not top:
            turn = slack and any(d.get(q, 0) < -.03 for q in ("mid_us_mid", "mid_us_slow", "in_us"))      # 정말 앞이 더 도는 변경일 때만 그렇게 말한다
            why = "안정성에 여유가 있어 앞이 더 잘 돌도록 바꿉니다." if turn else "작은 문제들을 고르게 줄입니다."
            src, short = "일반적인 경향", "앞이 더 돌게" if turn else "작은 문제 고르게 줄이기"
        else:
            why, short = TRY[top] if test else (CURE[top], SHORT[top])
            code = PRIOR[top].get(k, (0, 0, "G"))[2]
            src = {"M": "게임에서 직접 잰 값", "D": "주행 기록 통계"}.get(code, "일반적인 경향")
        if not gain and slack:
            gain = [(1, q, d[q]) for q in ("mid_us_mid", "mid_us_slow", "in_us") if d.get(q, 0) < -.03]
        q = top or "mid_us_mid"
        if not test and self.model.moved(car, q, IDX[k]) > .25:
            src = "이 차로 달리며 배운 값"
        eff = [dict(zip(("name", "d"), told(q, round(dv, 2))), unit=UNIT[q], good=good) for L_, good in ((gain[:2], True), (loss[:1], False)) for _, q, dv in L_]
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


def steady(L_, s):
    """랩들 [(때, 초, ...)]에서 실수한 랩을 뺀 것: 가운데 랩(두 랩이면 빠른 랩)보다 SLIPUP * s 넘게 느린 것. s: 한 랩의 들쭉날쭉함(sway)

    가장 빠른 랩에서 재면 들쭉날쭉한 셋업은 가장 빠른 한 랩만 남아서, 느려졌는데도 빨라 보인다"""
    top = sorted(r[1] for r in L_)[(len(L_) - 1) // 2] + SLIPUP * s
    return [r for r in L_ if r[1] <= top]


def sway(sets):
    """셋업을 안 바꿔도 이 운전자의 랩이 얼마나 들쭉날쭉한지: 한 랩의 표준편차(초). sets: 셋업마다 [(때, 초, 타이어 나이)]

    이어서 달린 랩(FEW랩씩)이 그 평균에서 벗어난 정도만 모으므로 셋업의 차이는 섞이지 않는다. 처음 값(LAP)을 OWN랩만큼 본 것으로 치고 시작한다"""
    S, n, run = OWN * LAP ** 2, OWN, []
    for r in [*sorted((*r, i) for i, L_ in enumerate(sets) for r in L_), None]:
        if run and (r is None or r[-1] != run[-1][-1] or r[0] - run[-1][0] > SIT or len(run) == FEW):
            v = [x[1] for x in steady(run, LAP)]
            S, n, run = S + sum((x - sum(v) / len(v)) ** 2 for x in v), n + len(v) - 1, []
        run.append(r)
    return (S / n) ** .5


def lapdiff(a, b, s=None):
    """셋업 a → b의 (랩타임 차이, 그 오차)"""
    return beside(a, b, s)[:2]


def beside(a, b, s=None):
    """셋업 a → b의 (랩타임 차이, 그 오차, 두 셋업에서 정말 견준 랩 수). 초. 견줄 랩이 없거나 타이어나 용도가 다르면 (None, None, (0, 0)). s: 이 운전자의 한 랩의 들쭉날쭉함(sway)

    같은 셋업이라도 그날 달릴수록 빨라지고 날마다 다르다. 그래서 a에서 b로(b에서 a로) 바꾼 곳마다 바로 앞 세 랩과 바로 뒤 세 랩(두 쪽 다 더 달렸으면 같은 수로 FEW랩까지)의 평균을 견주고, 바꾼 곳이 여럿이면 랩이 많은 곳을 더 무겁게 친다.
    뚜렷한 실수(steady)만 뺀다. 빠른 랩만 골라 견주면 랩이 많거나 들쭉날쭉한 쪽이 빨라 보인다.
    한자리에서 바꾼 적이 없으면 가장 가까운 두 날을 견준다. 레이스는 스틴트가 길어서 기름과 타이어 몫을 뺀 전체의 가운데 값끼리 견준다.
    트랙션 컨트롤을 켜거나 끈 두 셋업도 견주지 않는다."""
    if not a.get("laps") or not b.get("laps") or a["tyre"] != b["tyre"] or a["purpose"] != b["purpose"] or a.get("tc", 0) != b.get("tc", 0):
        return None, None, (0, 0)
    s, runs, T, part, d, age = s or LAP, [], [], {}, 0.0, 0.0
    for r in sorted([(*r, 0) for r in a["laps"]] + [(*r, 1) for r in b["laps"]]):
        if not runs or runs[-1][-1][-1] != r[-1] or r[0] - runs[-1][-1][0] > SIT:
            runs.append([])
        runs[-1].append(r)
    turns = [(q[0][0] - p[-1][0], p, q) for p, q in zip(runs, runs[1:]) if p[0][-1] != q[0][-1]]
    away = min(t[0] for t in turns)
    if a["purpose"] == "race":
        d, n = b["pace"] - a["pace"], (a["n"], b["n"])
        var = LAP ** 2 * (1 / n[0] + 1 / n[1]) * (1.6 if min(n) < 2 else 1) ** 2 + RACE ** 2
    else:
        for t, p, q in turns:
            if t <= max(SIT, away):
                k = min(FEW, max(3, min(len(p), len(q))))
                p, q = steady(p[-k:], s), steady(q[:k], s)
                T.append((len(p) * len(q) / (len(p) + len(q)), p, q))
        for w, *two in T:
            for L_ in two:
                z = (1 if L_[0][-1] else -1) * w / sum(t[0] for t in T) / len(L_)
                for r in L_:                           # part: 이 랩이 차이에 들어간 몫. 바꾼 곳 둘에 낀 랩은 더해서, 오차가 실제로 쓴 랩 수대로 나온다
                    d, age, part[r] = d + z * r[1], age + z * r[2], part.get(r, 0.0) + z
        n = tuple(sum(r[-1] == i for r in part) for i in (0, 1))
        var = (s * (SOLO if min(n) < 2 else 1)) ** 2 * sum(z * z for z in part.values())
    return d, (var + (WORN * age) ** 2 + (DAYS if away > LATE else DAY if away > SIT else STOP) ** 2) ** .5, n


def rough(a, b, k="few"):
    """견준 랩 수에 따른 잡음의 배율. 세 랩씩이면 1. few(미끄럼), stop(제동 거리): 그 가운데 일부 랩끼리만 견줬으면(Engine.even) 그 랩 수"""
    return ((1 / a.get(k, a["n"]) + 1 / b.get(k, b["n"])) / (2 / 3)) ** .5


SEEN = 2.5                                                  # 결과에 적는 줄: 오차의 이만큼 배 넘게 달라진 것만. 실제 랩에서 2로 두면 셋업이 그대로여도 네 번에 한 번 줄이 나온다


def verdict(a, b, adv, purpose, bias=0.0, clean=None, s=None, err=None):
    """앞 셋업(a) → 지금 셋업(b)의 실제 결과. a,b: dict(m, pace, laps, n, setup), clean: 운전 차이를 뺀 미끄럼 변화, s: 이 운전자의 한 랩의 들쭉날쭉함(sway), err: 코너나 랩마다의 흩어짐에서 구한 오차"""
    w, clean, err = weights(purpose, bias), clean or {}, err or {}
    b = dict(b, m={**b["m"], **{k: a["m"][k] + d if k.startswith("mid") else max(0.0, a["m"][k] + d) for k, d in clean.items() if k in a["m"] and k in b["m"]}})
    for k in CHOSEN:
        w.pop(k)
    sc, sf = rough(a, b, "n"), rough(a, b)
    rows = []
    for k in LABEL:
        if k in a["m"] and k in b["m"] and k in adv.lev and k not in CHOSEN:
            d = b["m"][k] - a["m"][k]
            e = math.hypot((CLEAN if k in clean else NOISE)[k] * (sf if k in WHERE else sc), err.get(k, 0.0))
            if abs(d) > SEEN * e and max(severity(k, a["m"][k], adv.lev, a["m"]), severity(k, b["m"][k], adv.lev, b["m"])) > 0:
                rows.append(dict(name=LABEL[k], a=round(a["m"][k], 2), b=round(b["m"][k], 2), unit=UNIT[k], good=d < 0))
    for k, nm, u, sign in (("vmax", "최고 속도", "km/h", 1), ("brk", "제동 거리(풀 브레이크 300→200km/h)", "m", -1)):
        if a["m"].get(k) and b["m"].get(k) and (k, purpose) != ("vmax", "race"):      # 레이스의 최고 속도는 앞차의 바람과 추월 모드가 셋업보다 크게 바꾼다
            d = b["m"][k] - a["m"][k]
            if abs(d) > (.8 * NOISE["top"] * sc if k == "vmax" else SEEN * math.hypot(NOISE[k] * rough(a, b, "stop"), err.get(k, 0.0))):      # 최고 속도는 같은 셋업이면 거의 같다
                rows.append(dict(name=nm, a=round(a["m"][k], 1), b=round(b["m"][k], 1), unit=u, good=d * sign > 0))
    dl, e, used = beside(a, b, s)
    both = {k: y for k, y in w.items() if k in a["m"] and k in b["m"]}      # 한쪽에서만 잰 것(1.2까지의 랩에는 휠스핀이 없다)은 견주지 않는다
    # 휠스핀, 잠김, 타이어는 셋업이 그대로여도 랩마다 크게 달라진다. 잰 그대로 쓰지 않고 이 결과까지 배운 값으로 본다(judge와 같다)
    x = delta(a["setup"], b["setup"])
    mb = {**b["m"], **{k: max(0.0, a["m"][k] + adv.model.car(a["car"])[k].predict(x)[0]) for k in both if k not in WHERE and k != "lap"}}
    car = adv.score(a["m"], both) - adv.score(mb, both)            # 랩타임을 뺀, 차의 움직임만의 결과
    seen = dl is not None and abs(dl) > e                          # 운전만으로도 생길 만한 차이는 세지 않는다
    j = car - (w["lap"] * dl / .25 if seen else 0)
    if seen:
        rows.insert(0, dict(name="랩타임", a=None, b=None, d=round(dl, 3), unit="초", good=dl < 0))
    # 움직임이 나아 보여도 느려졌으면 좋아졌다고 하지 않고, 움직임이 나빠 보여도 빨라졌으면 나빠졌다고 하지 않는다
    state = "good" if j > .25 and (dl is None or dl < -e * SHOWN) else "bad" if j < -.25 and (dl is None or dl > e * SHOWN) else "same"
    ch = [dict(k=k, name=NAME[k], frm=fmt(k, a["setup"][k]), to=fmt(k, b["setup"][k])) for k in KEYS if a["setup"][k] != b["setup"][k]]
    return dict(state=state, rows=rows, changes=ch, dlap=round(dl, 3) if dl is not None else None, err=e, used=used, j=round(j, 2), car=round(car, 2))


def judge(v, a, b, adv, purpose, bias, E, x, F=None, clean=None, err=None):
    """verdict의 결과(v)를 계산한 변화와 함께 다시 본다. E, F: 앞 셋업(a)과 지금 셋업(b)에서 계산한 변화, x: 바꾼 칸 수, clean: 운전 차이를 뺀 미끄럼 변화, err: 그 변화마다 코너끼리의 흩어짐에서 구한 오차

    같은 셋업으로 세 랩씩 달려도 랩타임은 0.25초쯤 달라진다. 잰 차이만 보면 좋은 변경도 넷에 하나는 나빠진 것으로 보인다."""
    w, sc = weights(purpose, bias), rough(a, b)
    d, s, clean, err = E.both(F, x) if F else dict(E.delta(x, False)), E.sd(x), clean or {}, err or {}
    for q in WHERE:
        if q in d and q in a["m"] and q in b["m"]:
            d[q], s[q] = fuse(d[q], s[q], *((clean[q], math.hypot(CLEAN[q] * sc, err.get(q, 0.0))) if q in clean else (b["m"][q] - a["m"][q], NOISE[q] * sc)))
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
    # 재 보니 뚜렷이 느리다: 계산이 뭐라고 하든 나빠진 것이다. 지금 셋업을 한 랩만 견줬으면(다른 날 더 달렸어도) 그 랩이 실수였는지 모른다. 앞 셋업은 한 랩만 견줬어도 된다: 실수로는 느려지기만 한다
    lost = up is not None and up > LOST * v["err"] and min(a["n"], v["used"][1]) > 1
    state = "good" if g > .1 and p >= CLEAR and (up is None or up < -SHOWN * v["err"]) else "bad" if lost or g < -WORSE and p <= 1 - CLEAR and (up is None or up > 0) else "same"
    return dict(v, state=state, luck=v["state"] == "bad" and state != "bad", p=round(p, 2), lap=round(d["lap"], 3))
