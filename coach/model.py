"""셋업 항목이 움직임에 주는 영향. 처음 값은 게임에서 잰 값과 일반적인 경향이고, 내 주행으로 계속 고친다."""
from .const import KEYS, STEP, is_eq

N = len(KEYS)
IDX = {k: i for i, k in enumerate(KEYS)}

# 한 칸(±1, 디프 5%, 압력 0.5psi) 올릴 때의 변화: (평균, 확신 폭, 출처)
#  M=2026-12-24 게임에서 직접 잰 값(몬차, 약 130km/h 풀스로틀 탈출)  D=주행 기록 통계  G=일반적인 경향
PRIOR = {
    "out_slow": dict(RA=(.18, .09, "M"), RS=(.04, .025, "M"), RW=(-.02, .04, "M"), FA=(-.12, .07, "M"), FW=(.05, .05, "M"),
                     FRH=(-.2, .12, "M"), RRH=(.28, .12, "M"), RT=(.24, .12, "M"), on=(.04, .07, "M"), off=(0, .05, "M")),
    "out_mid": dict(RA=(.22, .06, "M"), RS=(.048, .015, "M"), RW=(-.08, .035, "M"), FA=(-.16, .05, "M"), FW=(.115, .04, "M"),
                    FRH=(-.28, .1, "M"), RRH=(.31, .1, "M"), RT=(.10, .1, "G"), on=(.05, .05, "M"), off=(-.02, .05, "M")),
    "out_fast": dict(RA=(.12, .08, "G"), RS=(.03, .025, "G"), RW=(-.09, .04, "M"), FA=(-.10, .07, "G"), FW=(.09, .05, "G"),
                     FRH=(-.2, .12, "G"), RRH=(.22, .12, "G"), RT=(.08, .1, "G"), on=(.02, .05, "G")),
    "in_rear": dict(off=(-.12, .07, "G"), RA=(.10, .06, "G"), RS=(.02, .02, "G"), RW=(-.05, .03, "G"), FA=(-.08, .05, "G"),
                    FW=(.05, .04, "G"), BB=(-.18, .1, "G"), RRH=(.12, .1, "G"), FRH=(-.10, .1, "G"), RT=(.08, .08, "G")),
    "in_us": dict(off=(.10, .05, "D"), FA=(.07, .05, "G"), RA=(-.04, .04, "G"), FW=(-.05, .03, "G"), BB=(.10, .08, "G"),
                  FS=(.01, .015, "G"), FRH=(.05, .06, "G"), RRH=(-.05, .06, "G"), RW=(.02, .02, "G"), FT=(.03, .05, "G")),
    "mid_us_slow": dict(RA=(-.05, .035, "G"), FA=(.05, .035, "G"), FW=(-.035, .025, "G"), RW=(.02, .02, "G"), RS=(-.012, .012, "G"),
                        FRH=(.10, .06, "G"), RRH=(-.08, .06, "G"), on=(.05, .045, "G"), FT=(.04, .05, "G"), FS=(.008, .012, "G")),
    "mid_us_mid": dict(RA=(-.05, .03, "M"), FA=(.05, .03, "M"), FW=(-.05, .025, "M"), RW=(.03, .02, "M"), RS=(-.012, .01, "M"),
                       FRH=(.10, .05, "M"), RRH=(-.08, .05, "M"), on=(.03, .04, "G"), FT=(.04, .05, "G"), FS=(.008, .012, "G")),
    "mid_us_fast": dict(FW=(-.07, .03, "G"), RW=(.05, .03, "G"), FA=(.05, .04, "G"), RA=(-.04, .03, "G"), FRH=(.08, .06, "G"),
                        RRH=(-.07, .06, "G"), FT=(.03, .05, "G"), RS=(-.008, .01, "G")),
    "spin": dict(on=(.01, .012, "G"), RA=(.008, .008, "M"), RS=(.002, .003, "M"), RT=(.012, .012, "M"), RRH=(.01, .012, "M"),
                 RW=(-.003, .005, "M"), FA=(-.005, .007, "M")),
    "lockF": dict(BB=(.03, .02, "G"), FT=(.005, .012, "G")),
    "lockR": dict(BB=(-.03, .02, "G"), off=(-.004, .006, "G")),
    "tf": dict(FT=(.8, .5, "G"), FW=(.08, .08, "G"), FA=(.2, .2, "G")),
    "tr": dict(RT=(.8, .5, "G"), RA=(.15, .15, "G"), RW=(-.04, .08, "G"), on=(.15, .2, "G")),
    "wearF": dict(FT=(.015, .02, "G"), FW=(.002, .003, "G"), FA=(.006, .007, "G"), BB=(.006, .008, "G")),
    "wearR": dict(RT=(.015, .02, "G"), RA=(.006, .006, "G"), RW=(-.002, .003, "G"), on=(.006, .008, "G"), RS=(.0015, .002, "G")),
    # 300→200km/h 제동 거리(m)
    "brk": dict(RW=(-.12, .10, "G"), FW=(-.12, .12, "G"), BB=(-.10, .35, "G"), FT=(.30, .35, "G"), RT=(.20, .30, "G"),
                FRH=(.15, .30, "G"), RRH=(.05, .25, "G"), off=(-.05, .12, "G")),
    # 최고 속도 손해(km/h). 윙은 2026년 차의 계산에서 한 칸에 0.1쯤. 2025년 차는 직선에서 윙이 눕지 않아 더 클 수 있어 폭을 넓게 둔다
    "top": dict(RW=(.12, .12, "G"), FW=(.06, .08, "G"), RRH=(.12, .15, "G"), FRH=(.06, .12, "G"), RT=(-.10, .15, "G"), FT=(-.08, .12, "G")),
    "lap": {},
}
# 표에 없는 항목의 확신 폭(효과가 거의 없다고 보되, 기록이 쌓이면 바뀔 수 있게)
LOOSE = dict(out_slow=.05, out_mid=.04, out_fast=.05, in_rear=.04, in_us=.03, mid_us_slow=.02, mid_us_mid=.02, mid_us_fast=.02, spin=.004, brk=.05, top=.03,
             lockF=.006, lockR=.006, tf=.12, tr=.12, wearF=.003, wearR=.003, lap=.02)
LAP_SD = dict(FW=.012, RW=.014, on=.02, off=.016, FS=.006, RS=.006, FA=.018, RA=.018, FRH=.04, RRH=.04, BB=.03, FT=.02, RT=.025)
# 한 번의 비교에서 생기는 측정 오차. 휠스핀은 운전에 따라 랩마다 크게 달라서(한 랩에 0.25초쯤), 같은 셋업을 세 랩씩 견줘도 0.2초쯤 다르다
NOISE = dict(out_slow=.7, out_mid=.6, out_fast=.7, in_rear=.7, in_us=.4, mid_us_slow=.4, mid_us_mid=.35, mid_us_fast=.35, spin=.2, brk=1.6, top=1.8,
             lockF=.08, lockR=.08, tf=2.0, tr=2.0, wearF=.08, wearR=.08, lap=.22)
METRICS = tuple(PRIOR)
LAPS = ("lap", "lapr")                                  # 랩타임에서 배우는 것
# 계산(effect)이 놓친 몫을 바꿔 본 결과에서 배운다: 앞뒤 그립(로그)과 랩타임(초). 한 칸에 이 정도까지 어긋날 수 있다고 본다.
# 셋업을 크게 바꾼 시험 주행에서 계산이 놓친 그립은 모두 합쳐도 0.6%였고, 어느 한 항목 때문이라고 할 만한 것은 없었다
GRIP_SD = dict(FW=.0003, RW=.0002, on=.0005, off=.0004, FS=.0002, RS=.0002, FA=.0004, RA=.0004, FRH=.0008, RRH=.0006, BB=.0006, FT=.0008, RT=.0008)
# 진입 때 뒤가 미끄러지는 정도는 실제 주행에서 계산보다 셋업에 조금 더 크게 반응했다(연석, 급하게 꺾는 동작). 그 차이도 내 랩에서 배운다
IN_SD = dict(FW=.02, RW=.012, on=.016, off=.03, FS=.012, RS=.01, FA=.03, RA=.024, FRH=.06, RRH=.04, BB=.04, FT=.03, RT=.03)
FIX = dict(gF=GRIP_SD, gR=GRIP_SD, lapr={k: .35 * v for k, v in LAP_SD.items()}, inr=IN_SD)
# 운전 차이를 계산으로 뺀 비교(Effect.compare)의 측정 오차. 같은 셋업으로 달린 랩을 둘로 나눠 견주어 쟀다. 그냥 견줄 때(NOISE)보다 훨씬 작다
CLEAN = dict(out_slow=.5, out_mid=.4, out_fast=.25, in_rear=.3, in_us=.2, mid_us_slow=.6, mid_us_mid=.3, mid_us_fast=.3)
NOISE.update(gF=.0065, gR=.0065, lapr=NOISE["lap"], inr=CLEAN["in_rear"])


class Belief:
    """항목별 효과의 평균과 불확실성(정규분포). 관측이 들어올 때마다 고친다."""

    def __init__(self, metric):
        pr = {k: (0.0, v) for k, v in FIX[metric].items()} if metric in FIX else PRIOR[metric]
        self.m = [0.0] * N
        self.P = [[0.0] * N for _ in range(N)]
        for k, i in IDX.items():
            mu, sd = pr[k][:2] if k in pr else (0.0, LAP_SD[k] if metric == "lap" else LOOSE[metric])
            self.m[i] = mu
            self.P[i][i] = sd * sd
        self.n = 0

    def copy(self, widen=0.0):
        b = Belief.__new__(Belief)
        b.m = self.m[:]
        b.P = [r[:] for r in self.P]
        b.n = self.n
        if widen:
            for i in range(N):
                b.P[i][i] *= 1 + widen
        return b

    def update(self, x, y, noise):
        """x: 항목별 칸 수 변화, y: 실제 변화"""
        nz = [i for i in range(N) if x[i]]
        if not nz:
            return
        Px = [sum(self.P[i][j] * x[j] for j in nz) for i in range(N)]
        S = sum(x[i] * Px[i] for i in nz) + noise * noise
        e = y - sum(self.m[i] * x[i] for i in nz)
        lim = 3.5 * S ** .5                        # 사고·실수 랩 같은 튀는 값은 누른다
        e = max(-lim, min(lim, e))
        for i in range(N):
            self.m[i] += Px[i] * e / S
        for i in range(N):
            for j in range(N):
                self.P[i][j] -= Px[i] * Px[j] / S
        self.n += 1

    def predict(self, x):
        nz = [i for i in range(N) if x[i]]
        mu = sum(self.m[i] * x[i] for i in nz)
        var = sum(x[i] * self.P[i][j] * x[j] for i in nz for j in nz)
        return mu, max(0.0, var) ** .5


def delta(a, b):
    """셋업 a→b 를 칸 수로"""
    return [(b[k] - a[k]) / STEP[k] for k in KEYS]


class Model:
    """차마다 따로 배운다: 다른 논이퀄 차에서 배운 것 → 불확실성을 넓혀 → 이 차에서 배운 것. 이퀄과 논이퀄은 서로 섞지 않는다."""

    def __init__(self, seeds=()):
        base = {m: Belief(m) for m in (*METRICS, *FIX)}
        for x, y in seeds:                          # 예전 주행 기록(차 정보 없음)의 랩타임 차이
            base["lap"].update(x, y, NOISE["lap"] * 1.6)
        base["lap"].n = 0
        self.base = base
        self.obs = []                               # (차, 바꾼 칸 수, 변화, 오차 배율, 랩타임의 오차 배율)
        self.cache = {}

    def add(self, car, x, dy, scale=1.0):
        self.obs.append((car, x, dy, scale, scale))
        self.cache.clear()

    def reset(self, obs):
        self.obs = list(obs)
        self.cache.clear()

    def car(self, car):
        if car in self.cache:
            return self.cache[car]
        out = {}
        for m, b0 in self.base.items():
            b = b0.copy()
            for c, x, dy, *sc in self.obs:
                if c != car and not is_eq(c) and not is_eq(car) and dy.get(m) is not None:
                    b.update(x, dy[m], NOISE[m] * 1.4 * sc[m in LAPS])
            b = b.copy(widen=.6)
            b.n = 0
            for c, x, dy, *sc in self.obs:
                if c == car and dy.get(m) is not None:
                    b.update(x, dy[m], NOISE[m] * sc[m in LAPS])
            out[m] = b
        self.cache[car] = out
        return out

    def table(self, car):
        """화면용: 항목 하나를 한 칸 올렸을 때의 효과"""
        M = self.car(car)
        rows = []
        for k in KEYS:
            i = IDX[k]
            r = dict(k=k)
            for m in METRICS:
                src = PRIOR[m].get(k, (0, 0, ""))[2]
                r[m] = dict(v=round(M[m].m[i], 4), sd=round(M[m].P[i][i] ** .5, 4), src=src,
                            moved=self.moved(car, m, i))
            rows.append(r)
        return rows

    def moved(self, car, m, i):
        """처음 값보다 확신이 얼마나 늘었나(0~1)"""
        b0, b1 = Belief(m), self.car(car)[m]
        a = b0.P[i][i]
        return round(1 - min(1.0, b1.P[i][i] / a), 2) if a else 0.0
