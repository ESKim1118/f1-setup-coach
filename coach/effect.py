"""내가 달린 랩에서 "이 항목을 몇 칸 바꾸면 얼마나 달라지나"를 구한다.

랩마다: 그 랩의 속도·조작 그대로 차의 계산을 돌려 잰 미끄럼각에 맞춘 뒤, 항목을 하나씩 위아래로 바꿔 다시 달리게 해 본다.
셋업마다: 그 셋업으로 달린 랩들의 결과를 평균 내고, 바꿔 본 결과에서 배운 보정을 더한다."""
import math

from . import analyze as A
from .const import KEYS, STEP
from .model import NOISE
from .physics import G, Ride, climb

VERSION = 9
SLIP = ("rs_out", "rs_in", "us_in", "us_mid")
FIT = ("kF", "kR", "qF", "qR")                                 # 랩마다 맞추는 앞뒤 그립과 앞뒤 다운포스
W = len(SLIP) + 2                                             # 코너마다 미끄럼 넷, 시간, 그 가운데 직선에서 달라지는 몫
PLAIN = "v", "t", "th", "br", "sr", "sf", "x", "z"            # 센서 신호를 받지 않던 버전의 랩에도 있는 신호
RAW = ("lap", "top", "brk", "low")                            # 랩타임(초), 최고 속도 손해(km/h), 제동 거리(m), 가장 낮은 앞 차고(mm)
EXTRA = (*RAW, "st", "loss")                                  # st: 랩타임 가운데 직선에서 달라지는 몫, loss: 코너에서 버는 것을 하나도 세지 않은 랩타임
# 늘어난 그립 가운데 코너를 더 빨리 도는 데 쓰는 몫. 나머지는 덜 미끄러지는 데 쓴다. 직선에서 잃는 시간은 틀림없이 잃지만, 코너에서 버는 시간은 그만큼 더 밀어붙여야 생긴다.
# 그래서 직선의 손해와 코너의 손해는 그대로 세고, 코너의 이득은 이만큼만 센다. SPREAD: 실제로 쓰는 몫이 0과 1 사이 어디인지 모르는 만큼의 오차
USE, SPREAD = .5, .29
# 위아래로 이만큼(칸) 바꿔 계산하고 그 사이는 곡선으로 잇는다. 여기 없는 온 스로틀 디프는 계산에서 달라지는 것이 없다
SPAN = dict(FW=10, RW=15, off=4, FS=10, RS=12, FA=4, RA=5, FRH=2, RRH=3, BB=3, FT=2, RT=2)
FLAT = "on", "FT", "RT"                                       # 게임에서 재 봐도 코너와 랩타임이 거의 같았던 항목(타이어 압력은 한 칸에 0.005초쯤)
# 대표 수치가 어느 값을 보는지. analyze.metrics 와 같은 정의
WHERE = dict(out_slow=(0, ("slow",)), out_mid=(0, ("mid",)), out_fast=(0, ("fast",)), in_rear=(1, A.CLASSES), in_us=(2, A.CLASSES),
             mid_us_slow=(3, ("slow",)), mid_us_mid=(3, ("mid",)), mid_us_fast=(3, ("fast",)))
# 한 칸에 랩타임이 이만큼(초) 넘게 달라진다는 계산은 쓰지 않는다(여기 없는 항목은 .1): 벽에 부딪힌 랩처럼 타이어의 힘으로 설명되지 않는 랩이다. 실제 랩과 아주 극단적인 셋업에서 나온 가장 큰 값의 세 배쯤
WILD = dict(FRH=.25, RRH=.45)
REL = .35                                                     # 계산한 변화의 크기가 이 비율만큼 틀릴 수 있다. 시험 주행에서 계산과 실제를 견준 값. 미끄럼은 바꿔 본 결과에서 줄여 간다(size)
GAIN = .3, .6                                                 # 미끄럼 배율: 처음 값이 이만큼 틀릴 수 있다, 한 랩 한 코너에서 잰 값의 오차(°)
RIDE = dict(FRH=1.5, RRH=2.0)                                 # 계산한 차고는 이만큼(칸) 어긋날 수 있다. 바닥이 닿기 시작하는 곳이 그만큼 앞뒤로 움직인다


def corr(a, b):
    n = len(a)
    p, q = sum(a) / n, sum(b) / n
    x, y = sum((i - p) ** 2 for i in a), sum((i - q) ** 2 for i in b)
    return sum((i - p) * (j - q) for i, j in zip(a, b)) / (x * y) ** .5 if x and y else 0.0


def shape(a, b):
    """계산과 잰 값의 모양이 맞는 정도. 한두 번 크게 미끄러진 자리(차이가 큰 10%)는 빼고 본다"""
    L = sorted(zip(a, b), key=lambda p: abs(p[0] - p[1]))[:max(3, int(.9 * len(a)))]
    return corr([x for x, _ in L], [y for _, y in L])


class Lap:
    """잰 미끄럼각에 맞춘 랩 하나. 셋업을 바꿔 다시 달리게 해 본다. 모양이 맞지 않는 랩(신호가 비었거나 사고가 난 랩)은 ok가 거짓이다"""

    def __init__(self, car, g, cm, setup, fuel=None, road=None):
        self.ok, self.car, self.cm, self.setup, n = False, car, cm, setup, len(g["v"])
        if n < 100 or not cm or not any(x > .3 for x in g["sr"]):
            return
        r = self.r = Ride(car, g, setup, fuel, road).fit()
        if len(r.turn) < 40:
            return
        o = r.ready().base
        self.cor = [shape([o[j][i] for i in r.turn], [abs(g[k][i]) for i in r.turn]) for j, k in ((3, "sf"), (4, "sr"))]
        if min(self.cor) < .45 or not all(.78 < k < 1.3 for k in (r.kF, r.kR)):
            return
        st = g["st"] if any(g.get("st") or ()) else [.2 if a > .0008 * v * v else 0.0 for a, v in zip(r.ay, r.v)]
        self.pt = A.parts(dict(d=[i * r.h for i in range(n)], v=g["v"], th=g["th"], br=g["br"], st=st, gl=A.lateral(g, r.h)), cm)
        self.at = sorted({q for p in self.pt if p for k in "EMX" for q in p[k]})
        self.cut = [(int(c["a"] / r.h), min(n, int(c["b"] / r.h))) for c in cm]
        self.hard = [i for i in range(1, n - 1) if min(r.br[i - 1:i + 2]) >= .85 and 195 <= g["v"][i] <= 310]
        self.fast = [i for i in range(n) if r.v[i] > 40]
        # 최고 속도를 볼 자리마다의 속도. 기록은 1km/h로 반올림돼 있어 앞뒤 25m를 고르게 한다. 제동 구간은 밟는 자리가 함께 옮겨져서 뺀다
        ok = [b < .05 for b in r.br] if min(r.br) < .05 else [True] * n
        near = lambda i: [r.v[j % n] for j in range(i - 5, i + 6) if ok[j % n]]
        self.free = [(i, sum(near(i)) / len(near(i))) for i in range(n) if ok[i]]
        self.base = self.values(o, [0.0] * n, o[5])
        self.ok = True

    def values(self, o, dv, h, same=None, still=None):
        """코너마다 미끄럼 넷, 시간, 직선 몫. 그 뒤에 RAW. same, still: 코너를 지금 속도 그대로 돌 때의 미끄럼과 속도 변화"""
        r, hard, out = self.r, self.hard, []
        for p, (a, b) in zip(self.pt, self.cut):
            s, z = (A.slip(x[3], x[4], p) if p else {} for x in (o, same or o))
            out += [None if s.get(k) is None or z.get(k) is None else USE * s[k] + (1 - USE) * z[k] for k in SLIP] + [r.time(dv, a, b), r.time(still or dv, a, b)]
        v = [x + y for x, y in zip(r.v, dv)]
        dec = sum(v[i - 1] ** 2 - v[i + 1] ** 2 for i in hard) / (4 * r.h * len(hard)) if len(hard) > 5 else 0
        return out + [r.time(dv), -3.6 * max(x + dv[i] for i, x in self.free), 1929.0 / dec if dec > 5 else None, A.quant([h[i] for i in self.fast], .02)]

    def shift(self, S):
        """차의 셋업 값이 S라면 얼마나 달라지나"""
        dv = self.r.to(S)
        same, still = self.r.last, self.r.still
        return [None if x is None or y is None else x - y for x, y in zip(self.values(self.r.drive(S, dv, self.at), dv, same[5], same, still), self.base)]

    def to(self, setup):
        """다른 셋업으로 달렸다면 얼마나 달라지나. 여러 항목을 한꺼번에 크게 바꿔도 그 셋업 그대로 계산한다"""
        v = self.shift(self.car.setup(setup))
        v[W * len(self.cm)] += self.car.extra(self.setup, setup)
        return v


def rerun(L, to):
    """랩 L을 다른 셋업들 그대로 다시 달리게 한 결과. to: {이름: 셋업} → {이름: [칸 수, 변화]}"""
    return {k: [[round((s[q] - L.setup[q]) / STEP[q], 2) for q in KEYS], [None if x is None else round(x, 5) for x in L.to(s)]] for k, s in to.items()}


def driven(L):
    """랩에 맞춘 그립·다운포스(k)와, 실제로 달린 속도와 조작으로 계산한 미끄럼(own)"""
    own = [None if x is None or i % W >= len(SLIP) else round(x, 3) for i, x in enumerate(L.base[:W * len(L.cm)])]
    return dict(k=[round(getattr(L.r, k), 4) for k in FIT], own=own)


def sane(b, part=1):
    """랩 하나의 계산(compute)이 믿을 만한 크기인지. part: WILD의 이만큼까지"""
    return all(abs(b["eff"][k][0][W * b["n"]] or 0) < part * WILD.get(k, .1) for k in SPAN)


def kept(b):
    """저장해 둔 계산을 그대로 써도 되는지. 1.5.1까지는 부딪힌 자리를 가리지 않았다(hit가 없다). 그때의 계산에 보통 랩에서 드문 큰 값이 있으면 한 번 다시 계산한다"""
    return "to" in b and sane(b, 1 if "hit" in b else .2)


def compute(car, g, cm, setup, fuel=None, road=None, to=None, ground=None):
    """랩 하나에서 항목마다의 효과. to: 그대로 다시 달리게 해 볼 다른 셋업들. 쓸 수 없는 랩은 None

    plain: 센서 신호를 빼고 다시 맞춘 것. 센서로 맞춘 그립은 같은 랩에서도 몇 % 달라서, 센서가 없는 랩과는 이것으로 견준다.
    이때 노면은 모든 랩이 같은 것(ground, 바뀌지 않는 노면)을 쓴다: 내 랩으로 고쳐 가는 road는 랩마다 달라서 그 차이가 셋업 차이로 보인다"""
    L = Lap(car, g, cm, setup, fuel, road)
    if not L.ok:
        return None
    r, eff = L.r, {}
    for k, m in SPAN.items():
        lo, hi = (L.to({**setup, k: setup[k] + s * m * STEP[k]}) for s in (-1, 1))
        eff[k] = [[None if x is None or y is None else round((y - x) / (2 * m), 6) for x, y in zip(lo, hi)],
                  [None if x is None or y is None else round((y + x) / (2 * m * m), 7) for x, y in zip(lo, hi)]]
    if not sane(dict(eff=eff, n=len(cm))):
        return None
    for k in FIT:                                             # 그립이나 다운포스가 1% 늘 때
        keep = getattr(r, k)
        setattr(r, k, keep * 1.01)
        eff[k] = [None if x is None else round(x, 5) for x in L.shift(r.S)]
        setattr(r, k, keep)
    m = g.get("fh")
    b = dict(driven(L), g=int(r.g_ok), hit=sum(r.hit), cor=[round(x, 2) for x in L.cor], n=len(cm), eff=eff, to=rerun(L, to or {}),
             low=[round(L.base[-1], 1), round(A.quant([m[i] for i in L.fast], .02), 1) if m and any(m) else None])
    if r.g_ok or road is not ground:
        L = Lap(car, {k: g[k] for k in PLAIN}, cm, setup, fuel, ground)
        b["plain"] = driven(L) if L.ok else None
    return b


def road(g, old=None, step=5.0):
    """이 트랙의 오르내림(세로 곡률 kv, 경사 up)과 직선 모드가 열리는 구간 sm. 센서 신호가 있는 랩마다 평균에 더한다"""
    if not any(g.get("gv") or ()) or not any(g.get("sm") or ()):
        return old
    kv = [x * G / max(12.0, v / 3.6) ** 2 for x, v in zip(g["gv"], g["v"])]
    w = min(old["n"], 7) if old and len(old["kv"]) == len(kv) else 0
    mix = lambda k, b: [round((p * w + q) / (w + 1), 6) for p, q in zip(old[k] if w else b, b)]
    return dict(n=w + 1, kv=mix("kv", kv), up=mix("up", climb(g["y"], step)), sm=mix("sm", g["sm"]))


def level(b, i, k):
    """실제로 달린 속도와 조작으로 계산한 미끄럼(b의 i번째). 랩마다 조금씩 다르게 맞춘 그립과 다운포스는 k(로그)로 통일한다"""
    return b["own"][i] + 100 * sum((x - math.log(y)) * (b["eff"][q][i] or 0) for x, y, q in zip(k, b["k"], FIT))


def plain(b):
    """센서 없이 맞춘 것으로 본 랩의 계산. 그렇게는 맞추지 못한 랩이면 None"""
    p = b.get("plain", b)
    return p and {**b, **p}


def gain(tracks, first):
    """계산한 미끄럼 차이가 이 사람의 랩에서는 몇 배로 나타나는지(미끄럼 넷). 셋업이 같은 랩끼리의 차이도 쓰므로 몇 랩만 달려도 배운다.

    tracks: 트랙마다 [(랩의 계산, 코너별로 잰 값)], first: 처음 값"""
    A_, B_ = [GAIN[0] ** -2] * len(SLIP), [x * GAIN[0] ** -2 for x in first]
    for L in tracks:
        if not all(b["g"] for b, _ in L):                     # 센서가 없는 랩이 섞였으면 모두 센서 없이 맞춘 것으로 견준다
            L = [(plain(b), c) for b, c in L if plain(b)]
        if len(L) < 2:
            continue
        k = [sum(math.log(b["k"][j]) for b, _ in L) / len(L) for j in range(len(FIT))]
        for i in range(W * L[0][0]["n"]):
            j, s = divmod(i, W)
            if s >= len(SLIP):
                continue
            v = [(level(b, i, k), c[j][SLIP[s]]) for b, c in L if b["own"][i] is not None and c[j] and c[j].get(SLIP[s]) is not None]
            if len(v) > 1:
                x, y = (sum(z) / len(v) for z in zip(*v))
                for p, q in v:                                # 한 번 크게 미끄러진 랩이 결과를 정하지 않게 3도에서 자른다
                    p, q = (max(-3.0, min(3.0, z)) for z in (p - x, q - y))
                    A_[s] += p * p / GAIN[1] ** 2
                    B_[s] += p * q / GAIN[1] ** 2
    return [max(.5 * x, min(2 * x, b / a)) for a, b, x in zip(A_, B_, first)]


def size(L):
    """셋업을 바꿨을 때의 미끄럼 변화가 계산한 것의 몇 배로 나타나는지와 그 오차. 한계까지 달리면 시험 주행보다 크게 나타난다.

    L: [(계산한 변화, 운전 차이를 뺀 잰 변화, 잰 값의 오차)]. 한 번의 비교에서 나온 수치들은 같은 랩의 것이라 절반만 믿는다"""
    a = b = REL ** -2
    for p, y, n in L:
        y = max(p - 3 * n, min(p + 3 * n, y))
        a += p * p / n / n / 2
        b += p * y / n / n / 2
    return b / a, a ** -.5


class Effect:
    """한 셋업에서 바꿀 때의 변화. x: 항목별 칸 수(KEYS 순서)

    bodies: 이 셋업 랩들의 compute 결과, agg: 코너별로 잰 값, B: 바꿔 본 결과에서 배운 것(그립 gF gR, 랩타임 lapr, 진입 때 뒤 inr)
    err: 차의 숫자를 잴 때 생긴 오차. 항목마다 한 칸에 [미끄럼 넷, 랩타임, 최고 속도, 제동, 차고]
    exit: 트랙션 컨트롤 없이 같은 조향과 풀스로틀로 코너를 나갈 때, 한 칸에 뒤가 더 미끄러지는 비율(게임에서 잰 것). 계산한 미끄럼에는 들어 있지 않다"""

    def __init__(self, bodies, agg, cm, B, err=None, gain=(1.0,) * len(SLIP), size=(1.0, REL), exit=None):
        self.exit = exit or {}
        self.B, self.cm, self.memo, self.err, self.big, self.laps, bodies = B, cm, {}, err or {}, size, bodies, bodies[:6]
        self.n, self.fits, self.last = len(bodies), {}, {}
        z = self.z = [*gain, 1.0, 1.0] * len(cm) + [1.0] * len(RAW)

        def mean(L):
            out = []
            for g, *v in zip(z, *L):
                v = [x for x in v if x is not None]
                out.append(g * sum(v) / len(v) if v else 0.0)
            return out
        self.eff = {k: [mean([b["eff"][k][j] for b in bodies]) for j in (0, 1)] for k in SPAN}
        self.grip = [mean([b["eff"][k] for b in bodies]) for k in FIT]
        to = {}                                               # 그 셋업 그대로 다시 달리게 해 본 결과. 있으면 항목별로 더한 것 대신 쓴다
        for x, v in (y for b in bodies for y in b["to"].values() if y):
            to.setdefault(self.key(x), []).append(v)
        self.known = {x: mean(v) for x, v in to.items()}
        self.size = W * len(cm)
        self.at = {}
        for q, (i, cls) in WHERE.items():
            L = [(W * j + i, a[SLIP[i]]) for j, (a, c) in enumerate(zip(agg, cm)) if a and a.get(SLIP[i]) is not None and c["c"] in cls]
            if L:
                self.at[q] = L
        self.now = {q: self._top(L, None) for q, L in self.at.items()}
        low = [b["low"][1] for b in bodies if b["low"][1] is not None]
        self.low = A.median(low) if low else A.median([b["low"][0] for b in bodies])
        self.sure = bool(low)                                 # 차고를 실제로 쟀는지

    @staticmethod
    def _top(L, v):
        L = sorted((b + v[i] for i, b in L) if v else (b for _, b in L), reverse=True)
        k = max(1, (len(L) + 1) // 2)
        return sum(L[:k]) / k

    def fit(self, sensor):
        """(이 셋업의 평균 그립(로그), 그 그립에 맞춰 실제로 달린 속도와 조작으로 계산한 미끄럼). sensor: 센서로 맞춘 것, 아니면 센서 없이 맞춘 것. 없으면 None"""
        if sensor not in self.fits:
            L = self.laps if sensor else [b for b in map(plain, self.laps) if b]
            k, own = [sum(math.log(b["k"][j]) for b in L) / len(L) for j in range(len(FIT))] if L else None, []
            for i in range(self.size):
                v = [level(b, i, k) for b in L if b["own"][i] is not None]
                own.append(self.z[i] * A.median(v) if v else None)
            self.fits[sensor] = (k, own) if L else None
        return self.fits[sensor]

    def alike(self, v):
        """두 셋업의 fit. 두 쪽 랩에 모두 센서가 있으면 센서로 맞춘 것끼리, 하나라도 없으면 센서 없이 맞춘 것끼리"""
        k = all(b["g"] for b in self.laps + v.laps)
        return self.fit(k), v.fit(k)

    def common(self, v):
        """{대표 수치: (이 셋업의 [(자리, 잰 값)], v의 것)}. 두 셋업에서 다 잰 코너만: 서로 다른 코너의 평균은 견줄 수 없다"""
        out = {}
        for q, L in self.at.items():
            z = dict(v.at.get(q, ()))
            L = [(i, b) for i, b in L if i in z]
            if L:
                out[q] = L, [(i, z[i]) for i, _ in L]
        return out

    def driver(self, v, x):
        """셋업 self → v(x칸)에서 잰 미끄럼 차이 가운데 운전(속도와 조작)이 달라서 생긴 몫. 셋업 몫을 뺀 나머지 계산이다. 견줄 수 있는 계산이 없으면 None"""
        A_, B_ = self.alike(v)
        if not A_ or not B_:
            return None
        p, q, out = self.raw(x, False), v.raw([-n for n in x], False), []
        for i, (a, b) in enumerate(zip(A_[1], B_[1])):
            if a is None or b is None:
                out.append(0.0)
                continue
            g = 50 * sum((n - m) * (r[i] + s[i]) for m, n, r, s in zip(A_[0], B_[0], self.grip, v.grip))      # 두 셋업의 그립을 가운데 값으로 맞춘다
            out.append(b - a - g - .5 * (p[i] - q[i]))
        return out

    def both(self, v, x):
        """셋업 self → v(x칸)의 변화: 두 셋업의 랩에서 따로 계산한 것의 가운데. 배운 보정은 빼고 본다"""
        p, q = self.raw(x, False), v.raw([-n for n in x], False)
        move = lambda L, y: self._top(L, y) - self._top(L, None)
        out = {k: .5 * (move(a, p) - move(b, q)) for k, (a, b) in self.common(v).items()}
        return {**out, **dict(zip(EXTRA, self.real([.5 * (a - b) for a, b in zip(p, q)])[self.size:]))}

    def compare(self, v, x):
        """{대표 수치: 잰 차이에서 운전 몫을 뺀 것}. self 셋업 → v 셋업"""
        D = self.driver(v, x)
        return {q: self._top([(i, y - D[i]) for i, y in b], None) - self._top(a, None) for q, (a, b) in self.common(v).items()} if D else {}

    def doubt(self, v, x):
        """compare의 값마다의 오차. 셋업의 몫은 코너마다 비슷하게 나타나고, 한 번 크게 미끄러진 것은 한두 코너만 크게 바꾼다: 코너마다 달라진 정도가 서로 얼마나 다른지에서 구한다"""
        D, out = self.driver(v, x), {}
        for q, (a, b) in self.common(v).items() if D else ():
            L = [y - D[i] - m for (i, y), (_, m) in zip(b, a)]
            u = sum(L) / len(L)
            out[q] = (sum((d - u) ** 2 for d in L) / (len(L) - 1) / ((len(L) + 1) // 2)) ** .5 if len(L) > 1 else NOISE[q]
        return out

    @staticmethod
    def key(x):
        return tuple(round(n, 2) + 0.0 for n in x)

    def one(self, k, n):
        """항목 하나를 n칸 바꿀 때. 계산해 둔 폭(SPAN)까지는 곡선으로, 그보다 크면 같은 비율로 늘린다(곡선은 멀리서 터무니없이 커진다)"""
        (a, b), m = self.eff[k], SPAN[k]
        c, t = (n, 1.0) if abs(n) <= m else (m if n > 0 else -m, abs(n) / m)
        return [t * (q * c + r * c * c) for q, r in zip(a, b)]

    def vector(self, x, learned=True, table=False):
        """코너마다의 변화와 랩 전체의 변화를 한 줄로. table: 항목별로 더한 것만 쓴다"""
        return self.real(self.raw(x, learned, table))

    def raw(self, x, learned=True, table=False):
        """vector와 같지만, 그립을 끝까지 쓴다고 본 시간 그대로. 맨 뒤는 배운 랩타임 보정"""
        at = (learned, table, *x)
        if at in self.last:
            return self.last[at]
        v = None if table else self.known.get(self.key(x))
        if v is None:
            v = [0.0] * (self.size + len(RAW))
            for k, n in zip(KEYS, x):
                if n and k in self.eff:
                    v = [p + q for p, q in zip(v, self.one(k, n))]
        if learned:
            v = [y if i % W >= len(SLIP) else y * self.big[0] for i, y in enumerate(v[:self.size])] + v[self.size:]
            for k, g in zip(("gF", "gR"), self.grip):
                e = 100 * self.B[k].predict(x)[0]
                if e:
                    v = [p + e * q for p, q in zip(v, g)]
        if len(self.last) > 7:                                # 바로 앞에서 쓴 것 몇 개만 기억한다(step이 같은 것을 거듭 쓴다)
            self.last = {}
        v = self.last[at] = [*v, self.B["lapr"].predict(x)[0] if learned else 0.0]
        return v

    def real(self, v):
        """그립을 끝까지 쓴다고 본 시간(raw)을 실제로 기대할 만한 시간으로 고친다. 코너마다 빨라지는 것은 USE만큼만, 느려지는 것과 직선에서 달라지는 것은 그대로 센다.

        얻는 것과 잃는 것을 다르게 세므로, 두 변화의 차이는 고치기 전의 값(raw)으로 구한 뒤에 고쳐야 한다"""
        *v, e = v
        st, lap, loss = 0.0, v[self.size], v[self.size]
        for i in range(len(SLIP), self.size, W):
            t, s = v[i], v[i + 1]
            st += s
            if t < s:
                v[i] = s + USE * (t - s)
                lap += v[i] - t
                loss += s - t
        v[self.size] = lap + e
        return v + [st, loss + e]

    def step(self, done, x):
        """이 셋업에서 이미 done칸 바꾼 곳에서 x칸을 더 바꿀 때의 변화를 한 줄로(vector와 같은 순서)"""
        return self.real([q - p for p, q in zip(self.raw(done, True, True), self.raw([a + b for a, b in zip(done, x)], True, True))]) if any(done) else self.vector(x)

    def move(self, done, x):
        """이 셋업에서 이미 done칸 바꾼 곳에서 x칸을 더 바꿀 때의 변화"""
        if not any(done):
            return self.delta(x)
        p, q = self.delta(done, True, True), self.delta([a + b for a, b in zip(done, x)], True, True)
        return {**{k: y - p[k] for k, y in q.items()}, **dict(zip(EXTRA, self.step(done, x)[self.size:]))}

    def delta(self, x, learned=True, table=False):
        """{대표 수치: 변화}. 랩타임은 lap, 가장 낮은 앞 차고는 low"""
        x = (learned, table, *x)
        if x not in self.memo:
            v = self.vector(x[2:], learned, table)
            d = {q: self._top(L, v) - self.now[q] for q, L in self.at.items()}
            d.update(zip(EXTRA, v[self.size:]))
            if learned and "in_rear" in d:
                d["in_rear"] += self.B["inr"].predict(x[2:])[0]
            self.memo[x] = d
        return self.memo[x]

    def sd(self, x):
        """그 변화의 오차: 계산식의 오차 + 차의 숫자를 잴 때의 오차 + 아직 덜 배운 만큼"""
        var, j = {}, dict({q: i for q, (i, _) in WHERE.items()}, lap=4, top=5, brk=6, low=7, st=4, loss=4)
        for i, n in enumerate(x):
            if n:
                one = [0.0] * len(x)
                one[i] = n
                k = KEYS[i]
                e, d = self.err.get(k) or [0.0] * 8, self.delta(one, False)
                bend = {}
                if k in RIDE:                                 # 차고가 어긋난 만큼 효과의 기울기가 달라진다
                    a, r = self.eff[k][1], 2 * max(-SPAN[k], min(SPAN[k], n)) * RIDE[k]
                    v = [*(r * y for y in a), 0.0]
                    bend = {q: self._top(L, v) - self.now[q] for q, L in self.at.items()}
                    bend.update(zip(EXTRA, self.real(v)[self.size:]))
                for q, y in d.items():
                    r = REL * y
                    if q in ("lap", "loss"):                  # 직선의 몫과 코너의 몫이 서로 지워져 0에 가까워도, 두 몫의 오차는 그대로 남는다
                        r = math.hypot(REL * d["st"], REL * (y - d["st"]), SPREAD / USE * (d["loss"] - d["lap"]) if q == "lap" else 0.0)
                    var[q] = var.get(q, 0.0) + (self.big[1] * y if q in WHERE else r) ** 2 + (n * e[j[q]]) ** 2 + bend.get(q, 0.0) ** 2
        for k, g in zip(("gF", "gR"), self.grip):
            e = 100 * self.B[k].predict(x)[1]
            v = [e * p for p in g]
            for q, L in self.at.items():
                var[q] = var.get(q, 0.0) + (self._top(L, v) - self.now[q]) ** 2
            for q in ("lap", "loss"):
                var[q] = var.get(q, 0.0) + v[self.size] ** 2
        for q, k in (("lap", "lapr"), ("loss", "lapr"), ("in_rear", "inr")):
            var[q] = var.get(q, 0.0) + self.B[k].predict(x)[1] ** 2
        return {q: v ** .5 for q, v in var.items()}

    def where(self, q, x):
        """이 변경이 수치 q를 많이 줄이는 코너부터 [(변화, 코너 번호)]. 그 수치에 들어가는(값이 큰 절반) 코너만 본다"""
        v, L = self.vector(x), sorted(self.at.get(q, ()), key=lambda p: -p[1])
        return sorted((v[i], self.cm[i // W]["n"]) for i, _ in L[:max(1, (len(L) + 1) // 2)])

    def corners(self, x, done=()):
        """[(코너 번호, 시간 변화, 그 가운데 직선 몫, 미끄럼 변화 넷)]. done: 이 셋업에서 이미 바꾼 칸. 거기서 x칸을 더 바꿀 때의 변화를 구한다"""
        v = self.step(done or [0.0] * len(x), x)
        return [dict(n=c["n"], t=v[W * j + len(SLIP)], st=v[W * j + W - 1], **dict(zip(SLIP, v[W * j:W * j + len(SLIP)]))) for j, c in enumerate(self.cm)]
