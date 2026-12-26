"""시험 주행들 → 차의 숫자(프로그램의 data/car*.json).

순서: 차고 → 축 하중 → 바닥 닿음 → 좌우 이동 → 앞뒤 힘의 균형 → 항력 → 제동 배분 → 디프 → 타이어.
특징의 순서는 coach/physics.py 가 읽는 순서와 같다. 하나를 고치면 둘 다 고친다."""
from math import erf, pi, sqrt

import numpy as np

from signals import WHEELS, good, settle, smooth

G = 9.81
# 주행으로 맞추지 않는 값. 새 차면 다시 본다(README 참고)
BASE = dict(name="F1 26", fmt=2026, teams=list(range(476, 487)),
            M0=768.0,                                         # 기름을 뺀 무게(kg)
            wd=.443,                                          # 멈춰 있을 때 앞바퀴가 받치는 비율
            ell=[1.0, 1.15],                                  # 앞, 뒤 타이어가 앞뒤로 낼 수 있는 힘 / 옆으로 낼 수 있는 힘
            power=[[0, 60, 100, 150, 185, 215, 250, 275, 290, 305, 320], [200, 300, 420, 530, 570, 605, 600, 590, 540, 450, 390]],   # 속도별 바퀴 출력(kW)
            fade=.6,                                          # 같은 자리를 더 느리게 지날 때 출력이 위의 표를 따라 달라지는 몫(0: 그대로, 1: 표대로)
            edge=dict(F=[.90, .4, .06, 1.], R=[.90, .4, .06, .35]),    # 한계 근처를 읽는 법: 계산한 사용률을 줄여 읽는 곳과 정도, 오차 폭, 잰 미끄럼각을 믿는 정도
            brk=24200.0)                                      # 브레이크를 끝까지 밟을 때의 제동력(N)


# ---- 도구
def lsq(A, y, w=None):
    w = np.ones(len(y)) if w is None else w
    b = np.linalg.lstsq(A * w[:, None], y * w, rcond=None)[0]
    return b, y - A @ b


def cols(L, n):
    return np.c_[tuple(np.broadcast_to(np.asarray(x, float), (n,)) for x in L)]


def newton(f, p, huber, it):
    """레벤버그-마쿼트. f(p) 를 0 에 가깝게"""
    p, lam = np.array(p, float), 1e-2
    cost = lambda r: np.where(abs(r) < huber, .5 * r * r, huber * (abs(r) - .5 * huber)).sum()
    r = f(p)
    c = cost(r)
    for _ in range(it):
        J = np.empty((len(r), len(p)))
        for i in range(len(p)):
            h = max(1e-6, abs(p[i]) * 1e-4)
            q = p.copy()
            q[i] += h
            J[:, i] = (f(q) - r) / h
        hw = np.minimum(1, huber / np.maximum(abs(r), 1e-12))
        A, b, ok = (J * hw[:, None]).T @ J, J.T @ (r * hw), False
        for _ in range(8):
            q = p + np.linalg.solve(A + lam * np.diag(np.diag(A) + 1e-12), -b)
            rq = f(q)
            cq = cost(rq)
            if np.isfinite(cq) and cq < c:
                ok = True
                break
            lam *= 4
        if not ok:
            break
        done = (c - cq) < 1e-7 * c
        p, r, c = q, rq, cq
        lam = max(1e-7, lam / 4)
        if done:
            break
    return p


def climb(q):
    """오르막 기울기"""
    return np.clip(np.gradient(smooth(q["y"], 9)) * 60 / np.maximum(np.hypot(q["velx"], q["velz"]), 5), -.2, .2)


# ---- 특징. physics.Car.setup 과 같은 순서
def ride_front(f, z, L, Q, ks, kr, g2, ax, tf, tr, br, gv):
    """재는 자리가 앞바퀴보다 뒤에 있어서, 뒤가 가라앉으면 앞 차고도 내려간다"""
    return [1, f, z, L, L * ks, L * f, L * z, ks, g2, ax, Q, Q * kr, kr, tf, tr, br, gv]


def ride_rear(z, f, Q, kr, g2, ax, tr, br, gv):
    return [1, z, f, Q, Q * kr, Q * z, Q * f, kr, g2, ax, tr, br, gv, z * kr]


def aero(fw, rw, fh, rh):
    a, b = (fh - 14) / 10, (rh - 18) / 10
    return [1, fw, rw, a, b, a * a, b * b, a * b]


def scaled(s):
    """셋업 값 → (앞 차고, 뒤 차고, 앞 서스, 뒤 서스, 앞 윙, 뒤 윙, 앞 타이어 압력, 뒤). 기준은 physics.Car.setup 과 같다"""
    return (s["FRH"] - 20, s["RRH"] - 45, (s["FS"] - 41) / 10, (s["RS"] - 41) / 10, (s["FW"] - 45) / 10, (s["RW"] - 20) / 10,
            s["FT"] - 29.5, s["RT"] - 20.5)


def blocks(R, base, n=9, step=4, vmin=70):
    """모든 주행에서 고르게 뽑은 점들"""
    C = {}
    for i, (s, q) in enumerate(R):
        mo = q["wing"]
        g = good(q, 12) & settle(mo) & (q["v"] > vmin)
        k = np.where(np.convolve(g.astype(float), np.ones(n) / n, "same") > .999)[0][::step]
        a, o, S = lambda x: smooth(x, n)[k], np.ones(len(k)), lambda x: sum(q[x + w] for w in WHEELS)
        F, Z = q["FzFL"] + q["FzFR"], q["FzRL"] + q["FzRR"]
        d = dict(F=a(F), Z=a(Z), dFt=a(np.gradient(F)) * .06, dZt=a(np.gradient(Z)) * .06, sl=np.minimum(8, np.degrees(abs(a(q["aRL"] + q["aRR"])) / 2)), dF=a(q["FzFR"] - q["FzFL"]), dZ=a(q["FzRR"] - q["FzRL"]),
                 v=a(q["v"]) / 3.6, v2=a((q["v"] / 3.6) ** 2) / 1000, ax=a(q["gg"]) * G, ay=a(q["gl"]) * G, gv=a(q["gv"]),
                 fh=a(q["fh"]) * 1000, rh=a(q["rh"]) * 1000, mo=mo[k], br=a(q["br"]), th=a(q["th"]), Fx=a(S("Fx")), ld=a(q["ld"]),
                 FxF=a(q["FxFL"] + q["FxFR"]), FxR=a(q["FxRL"] + q["FxRR"]), dxR=a(q["FxRR"] - q["FxRL"]), dxF=a(q["FxFR"] - q["FxFL"]),
                 FyF=a(q["FyFL"] + q["FyFR"]), FyR=a(q["FyRL"] + q["FyRR"]), M=o * (base["M0"] + s["fuel"]), yd=a(q["awy"]),
                 up=a(climb(q)), turn=a(q["wy"]) / (a(q["v"]) / 3.6), af=a(q["aFL"] + q["aFR"]) / 2, ar=a(q["aRL"] + q["aRR"]) / 2, steer=a(q["delta"]))
        d.update({"s" + x: o * s[x] for x in ("FW", "RW", "off", "FS", "RS", "FA", "RA", "FRH", "RRH", "BB", "FT", "RT")})
        for x, y in d.items():
            C.setdefault(x, []).append(y)
    return {k: np.concatenate(v) for k, v in C.items()}


# ---- 바닥이 노면에 닿을 때
_x = np.linspace(-8, 8, 1601)
_c = np.array([.5 * (1 + erf(t / sqrt(2))) for t in _x])


def depth(h, h0, s):
    """바닥이 눌린 깊이(mm). 노면이 고르지 않아 폭 s 로 부드럽게 닿기 시작한다"""
    t = (h0 - h) / s
    return s * (np.exp(-t * t / 2) / sqrt(2 * pi) + t * np.interp(t, _x, _c))


class Points:
    """주행의 점들(셋업, 빠르기, 가속, 브레이크). 이것만으로 하중과 차고를 구한다"""

    def __init__(self, s, q, k, sm):
        o = np.ones(len(k))
        self.c = dict(set=np.array(scaled(s))[:, None] * o, fuel=s["fuel"] * o, v2=sm((q["v"] / 3.6) ** 2)[k], ax=sm(q["gg"])[k] * G, g2=sm(q["gl"] ** 2)[k],
                      gv=sm(q["gv"])[k], br=sm(q["br"])[k], sl=np.minimum(8, np.degrees(abs(sm(q["aRL"] + q["aRR"])[k]) / 2)))

    def __getattr__(self, k):
        return self.c[k]

    def pick(self, k):
        out = object.__new__(Points)
        out.c = {n: v[..., k] for n, v in self.c.items()}
        return out

    @staticmethod
    def join(L):
        out = object.__new__(Points)
        out.c = {n: np.concatenate([p.c[n] for p in L], -1) for n in L[0].c}
        return out


def heights(P, p, m, floor=None):
    """프로그램처럼 하중과 차고를 물려서 푼 값: (앞 차고, 뒤 차고, 앞 하중, 뒤 하중)"""
    n, (f, z, ks, kr, fw, rw, tf, tr), v2, ax, g2, gv = len(p.v2), p.set, p.v2, p.ax, p.g2, p.gv
    st, fl = (P["M0"] + p.fuel) * G * (1 + gv), floor or P.get("floor")
    Lf, Lr, a, b = (np.array(P[k]) for k in (f"loadF{m}", f"loadR{m}", "rideF", "rideR"))
    F, Z = np.full(n, 8000.), np.full(n, 9000.)

    def ride():
        return (cols(ride_front(f, z, F / 1000, Z / 1000, ks, kr, g2, ax / G, tf, tr, p.br, gv), n) @ a,
                cols(ride_rear(z, f, Z / 1000, kr, g2, ax / G, tr, p.br, gv), n) @ b)
    for i in range(80):
        h, H = ride()
        A = cols(aero(fw, rw, np.maximum(h, 0), np.maximum(H, 0)), n) * v2[:, None] / 1000
        nF, nZ = P["wd"] * st + np.c_[A, ax, g2] @ Lf, (1 - P["wd"]) * st + np.c_[A, ax, g2, p.sl * v2 / 1000] @ Lr
        if fl:
            x, y = depth(h, fl["h"][0], fl["s"][0]), depth(H, fl["h"][1], fl["s"][1])
            nF, nZ = nF - fl["F"][0] * x - fl["F"][1] * y, nZ - fl["R"][0] * x - fl["R"][1] * y
        q = .4 if i < 15 else .2
        F, Z = np.maximum(500, F + q * (nF - F)), np.maximum(500, Z + q * (nZ - Z))
    return *ride(), F, Z


def fit_floor(P, R):
    """닿기 시작하는 높이, 노면이 고르지 않은 폭, 바닥이 앞뒤 바퀴의 하중을 덜어 가는 정도(N/mm)"""
    L, sm = {0: [], 1: []}, lambda x: np.convolve(x, np.ones(5) / 5, "same")
    for s, q in R:
        g = good(q, 8) & (q["v"] > 110)
        for m in L:
            k = np.where(g & (q["wing"] == m))[0][::3]
            if len(k) >= 20:
                y = np.array([sm(q["FzFL"] + q["FzFR"])[k], sm(q["FzRL"] + q["FzRR"])[k], sm(q["fh"])[k] * 1000, sm(q["rh"])[k] * 1000])
                L[m].append((Points(s, q, k, sm), y))
    for m, v in L.items():                                    # 바닥 가까이만, 모드마다 많아야 2500점
        p, y = Points.join([a for a, _ in v]), np.concatenate([b for _, b in v], 1)
        h, H, _, _ = heights(P, p, m)
        k = np.where((h < 9) | (H < 9))[0]
        k = k[::max(1, len(k) // 2500)]
        L[m] = p.pick(k), y[:, k]

    def floor(x):
        return dict(h=[x[0], x[2]], s=[max(.3, x[1]), max(.3, x[3])], F=[100 * x[4], 100 * x[5]], R=[100 * x[6], 100 * x[7]])

    # 처음 믿음(F1 26에서 잰 값)과 그 폭. 뒤 바닥은 닿기 시작하는 높이와 단단한 정도가 서로 맞바뀌어도 비용이 같아서, 이것이 없으면 다시 뽑을 때마다 크게 튄다
    seen, wide = np.array([3.6, 1.2, -.3, 1.9, 5.5, 2.5, 3.4, 4.7]), np.array([2., .5, 1.5, .7, 3., 2., 2., 3.])

    def miss(x):
        o = [3 * (np.array(x) - seen) / wide]
        for m, (p, (F, Z, fh, rh)) in L.items():
            h, H, f, z = heights(P, p, m, floor(x))
            o += [(f - F) / 250, (z - Z) / 250, (np.maximum(h, 0) - fh) / 1.5, (np.maximum(H, 0) - rh) / 2]
        return np.concatenate(o)
    return floor([float(v) for v in newton(miss, seen, 3., 12)])


# ---- 항력, 제동, 디프
def fit_drag(P, R, n=15):
    """항력 = Cd(윙, 차고) v² + 마찰 x 바닥이 받친 하중 + 구름 저항 + 노면의 다른 점(장소마다 고정). 코너 모드 "0", 직선 모드 "1" """
    out, fl = {}, P["floor"]
    zF, zR = fl["F"][0] + fl["R"][0], fl["F"][1] + fl["R"][1]
    for m in (1, 0):
        rows = []
        for s, q in R:
            g = good(q, 10) & settle(q["wing"]) & (q["wing"] == m) & (q["br"] < .01) & (abs(q["gl"]) < .6) & (q["v"] > (170 if m else 90))
            k = np.where(np.convolve(g.astype(float), np.ones(n) / n, "same") > .999)[0][::5]
            if len(k) < 3:
                continue
            a, sp, u = lambda x: smooth(x, n)[k], q["v"] / 3.6, np.hypot(q["vx"], q["vz"])
            if abs(np.median(u) - np.median(sp)) <= 2:
                sp = u
            v2, (_, _, _, _, fw, rw, _, _) = a(sp ** 2), scaled(s)
            h, H, _, _ = heights(P, Points(s, dict(q, v=sp * 3.6), k, lambda x: smooth(x, n)), m)
            o = np.ones(len(k))
            rows.append(np.c_[(a(sum(q["Fx" + w] for w in WHEELS)) - (P["M0"] + s["fuel"]) * a(np.gradient(sp) * 60 + G * climb(q))) / v2, v2, np.floor((q["ld"][k] + 1200) / 25),
                              fw * o, rw * o, (np.maximum(h, 0) - 14) / 10, (np.maximum(H, 0) - 18) / 10,
                              zF * depth(h, fl["h"][0], fl["s"][0]) + zR * depth(H, fl["h"][1], fl["s"][1])])
        X = np.vstack(rows)
        y, v2, lost, F = X[:, 0], X[:, 1], X[:, 7], X[:, 3:7]
        u, b = np.unique(X[:, 2], return_inverse=True)
        D = np.zeros((len(y), len(u)))
        D[np.arange(len(y)), b] = 1e3 / v2
        if m:                                                 # 바닥의 마찰과 구름 저항은 자료가 많은 직선 모드에서 정한다
            F = np.c_[F, lost / v2, 1e3 / v2]
        else:
            y = y - fl["mu"] * lost / v2 - rest / v2
        nf, W = F.shape[1], v2 / v2.mean()
        A = np.c_[np.ones(len(y)), F, D]
        tie = np.r_[0, 1., np.zeros(nf - 1), np.full(len(u), .1)]             # 앞 윙의 항력과 노면의 다른 점은 자료가 말하지 않으면 0
        c = np.linalg.lstsq(np.vstack([A * W[:, None], np.diag(tie)]), np.r_[y * W, np.zeros(A.shape[1])], rcond=None)[0]
        out[str(m)] = c[:5].tolist()
        if m:
            fl["mu"], rest = float(min(.8, max(0., c[5]))), float(1e3 * min(.6, max(0., c[6])))
    return out, rest


def fit_slide(P, D, rest):
    """코너에서 타이어가 옆으로 미끄러지며 차를 잡아당기는 힘 = k x (앞 옆힘 x (조향각 + 앞 미끄럼각) + 뒤 옆힘 x 뒤 미끄럼각) + rest"""
    af, ar, fw, rw, m = abs(D["af"]), abs(D["ar"]), (D["sFW"] - 45) / 10, (D["sRW"] - 20) / 10, D["mo"].astype(int)
    t, on = abs(D["ay"]) > 1.3 * G, (D["th"] > .5) & (D["br"] < .01)
    L = np.linalg.lstsq(np.c_[D["turn"], D["af"], D["ar"]][t], D["steer"][t], rcond=None)[0][0]          # 조향각 = L x 도는 각 + 앞 미끄럼각 - 뒤 미끄럼각
    c = np.array([P["drag"]["0"], P["drag"]["1"]])[m]
    drag = c[:, 0] + c[:, 1] * fw + c[:, 2] * rw + c[:, 3] * (D["fh"] - 14) / 10 + c[:, 4] * (D["rh"] - 18) / 10
    y = D["Fx"] - D["M"] * (D["ax"] + G * D["up"]) - drag * D["v2"] * 1000
    x = abs(D["FyF"]) * (abs(L * D["turn"]) + 2 * af - ar) + abs(D["FyR"]) * ar
    May = D["M"] * abs(D["ay"])
    return dict(k=float((x[t] @ (y[t] - rest)) / (x[t] @ x[t])), L=float(abs(L)), rest=rest, front=float(-np.median(D["FxF"][on])), lat=float((abs(D["FyF"] + D["FyR"])[t] @ May[t]) / (May[t] @ May[t])))


def fit_yaw(D):
    """앞바퀴가 맡는 옆힘 = 몫 x 전체 + 회전 가속 + 뒤 좌우 힘 차이(발을 뗐을 때, 가속할 때) + 앞뒤 가속.
    기울어진 노면에 속지 않게, 같은 자리(10m)를 지난 주행끼리만 견준다"""
    S, slow = D["FyF"] + D["FyR"], D["FxR"] < 0
    s = np.sign(S)
    X, y = np.c_[abs(S), D["yd"] * s, abs(S) * D["ax"] / G, D["dxF"] * s * (D["br"] > .02), D["dxR"] * s], D["FyF"] * s

    def same(k, X, y):
        b = np.unique(np.floor(D["ld"][k] / 10), return_inverse=True)[1]
        n = np.bincount(b)
        away = lambda x: (x - (np.bincount(b, x) / n)[b])[n[b] >= 6]
        return lsq(np.stack([away(x) for x in X[k].T], 1), away(y[k]))[0]
    ok = abs(S) > 4000
    dx = [same(ok & q, X, y)[4] for q in (slow & (D["th"] < .05), ~slow)]
    y = y - X[:, 4] * np.where(slow, *dx)
    c = same(ok, X[:, :4], y)
    c[0] += (X[ok, 0] @ (y - X[:, :4] @ c)[ok]) / (X[ok, 0] @ X[ok, 0])
    return [float(x) for x in (c[0], c[1], *dx, c[2])]


def fit_brake(D):
    """앞 제동 = BB% x 제동력. 나머지는 뒤, 거기에 엔진 브레이크(뒤만) = a + b/v"""
    k = (D["th"] < .05) & (D["br"] > .02) & (D["Fx"] < -6000)
    return [float(x) for x in lsq(np.c_[np.ones(k.sum()), 1 / D["v"][k]], D["FxF"][k] / (D["sBB"][k] / 100) - D["Fx"][k])[0]]


def fit_diff(D):
    """디프가 만드는 뒷바퀴 좌우 힘 차이 / (좌우 하중 차이의 비율 x 앞뒤 힘)"""
    dx, r, fx, k0 = D["dxR"] * np.sign(D["dZ"]), abs(D["dZ"]) / D["Z"], D["FxR"], abs(D["ay"]) > G
    k = k0 & (D["th"] > .9) & (fx > 3000) & (D["mo"] == 0)
    out = dict(on=float((dx[k] * r[k] * fx[k]).sum() / ((r[k] * fx[k]) ** 2).sum()), off=[10., 22., 45., 70., 100.])
    for name, q, first in (("brake", k0 & (D["br"] > .05) & (D["th"] < .05) & (fx < -800), (.32, .40, .58, .70)),
                           ("coast", k0 & (D["th"] < .05) & (D["br"] < .03) & (fx < -150), (.58, 1.0, 1.3, 1.6))):
        v = []
        for a, p in zip((20, 45, 70, 100.), first):           # 덜 잰 칸은 처음 값(first) 쪽으로
            z = q & (abs(D["soff"] - a) < 6)
            n = int(z.sum())
            v.append((-(dx[z] * r[z] * abs(fx[z])).sum() / ((r[z] * fx[z]) ** 2).sum() * n + p * 60) / (n + 60) if n > 25 else p)
        out[name] = [float(v[0] - .02)] + [float(x) for x in v]
    return out


# ---- 타이어
SIDE = dict(FL=1, FR=-1, RL=1, RR=-1)
FIRST = np.array([1.65, -.08, .012, .27, -.13, 1.5, -.8, .15, .8, 1., 0, 0, 0, .55])


def tyre(p, a, sr, z, v):
    """(옆힘, 앞뒤 힘). a: 미끄럼각(도), sr: 미끄럼 비율(%), z: 하중(N), v: 속도(m/s)

    kx: 미끄럼 비율 1%가 미끄럼각 몇 도와 같은지. 앞뒤 힘을 낼 때(kx)보다 옆힘을 깎을 때(ky)가 작다"""
    D0, Dz, Dzz, B0, Bz, C, E, Sh, kx, Dx, Dv, Bv, _, ky = p
    zz, vv, a = z / 1000 - 3.5, (v - 50) / 25, a + Sh
    D, B = z * (D0 + Dz * zz + Dzz * zz * zz) * (1 + Dv * vv), B0 * np.exp(Bz * zz + Bv * vv)

    def g(s):                                                 # 합친 미끄럼 s 에서 (힘 / 한계) / s
        x = B * s
        return np.sin(C * np.arctan(x - E * (x - np.arctan(x)))) / s
    return D * g(np.sqrt(a * a + (ky * sr) ** 2) + 1e-9) * a, D * Dx * g(np.sqrt(a * a + (kx * sr) ** 2) + 1e-9) * kx * sr


def fit_tyre(R, axle):
    """같은 곳끼리만 비교해서(장소마다 다른 노면 배율) 하중과 속도에 따른 그립을 잰다"""
    out, W = [], ("FL", "FR") if axle == "F" else ("RL", "RR")
    for s, q in R:
        g = good(q)
        for j, w in enumerate(W):
            a, z = np.degrees(q["a" + w]) * SIDE[w], q["Fz" + w]
            k = np.where(g & (z > 600) & (abs(a) > .8) & (abs(a) < 13) & (q["v"] > 60))[0][::2]
            out.append(np.c_[a[k], q["sr" + w][k] * 100, z[k], -q["Fy" + w][k] * SIDE[w], q["Fx" + w][k], q["v"][k] / 3.6, np.floor((q["ld"][k] + 1200) / 12) + 1000 * j])
    X = np.vstack(out)
    u, b = np.unique(X[:, 6], return_inverse=True)
    a, sr, z, Fy, Fx, v = X[:, :6].T
    e, free = np.zeros(len(u)), np.arange(len(FIRST)) != 12

    def full(q):
        p = FIRST.copy()
        p[free] = q
        return p
    q = FIRST[free].copy()
    for _ in range(6):
        m = 1 + e[b]

        def miss(q):
            y, x = tyre(full(q), a, sr, z, v)
            return np.concatenate([(y * m - Fy) / z, .6 * (x * m - Fx) / z])
        q = newton(miss, q, .10, 12)
        y = tyre(full(q), a, sr, z, v)[0]
        num, den = np.bincount(b, (Fy - y) * y / z ** 2, len(u)), np.bincount(b, (y / z) ** 2, len(u))
        e = num / (den + 4 * np.median((y / z) ** 2))
        e -= np.average(e, weights=den)
    return full(q).tolist()


def car(R, base=BASE):
    """주행들 [(셋업, 프레임 표)] → 차의 숫자"""
    P, D = dict(base), blocks(R, base)
    n, d = len(D["v"]), D
    f, z, ks, kr, fw, rw, tf, tr = scaled({k[1:]: v for k, v in D.items() if k[0] == "s" and k[1:].isupper() or k == "soff"})
    g2, ax, gv = (d["ay"] / G) ** 2, d["ax"], d["gv"]
    # 하중이 빠르게 변할 때의 댐퍼 힘(dFt, dZt)과 튀는 노면(gv²)은 함께 맞추기만 하고 버린다
    for k, y, A, damp in (("rideF", d["fh"], ride_front(f, z, d["F"] / 1000, d["Z"] / 1000, ks, kr, g2, ax / G, tf, tr, d["br"], gv), d["dFt"]),
                          ("rideR", d["rh"], ride_rear(z, f, d["Z"] / 1000, kr, g2, ax / G, tr, d["br"], gv), d["dZt"])):
        u = y > 1.                                            # 바닥에 닿은 곳은 0으로 잘려 있어 뺀다
        P[k] = lsq(np.c_[cols(A, n), damp][u], y[u])[0][:-1].tolist()
    st, w = d["M"] * G * (1 + gv), 1 / np.sqrt(np.maximum(d["v2"], .6))
    A0 = np.c_[cols(aero(fw, rw, d["fh"], d["rh"]), n) * d["v2"][:, None], ax, g2]
    for m in (0, 1):
        k = (d["mo"] == m) & (d["fh"] > 3.5) & (d["rh"] > 1.5)
        for a, y, s0, c in (("F", d["F"], P["wd"], 0), ("R", d["Z"], 1 - P["wd"], m == 0)):
            b = lsq(np.c_[A0, d["sl"] * d["v2"] * c, d["dFt"] + d["dZt"], gv * gv][k], (y - s0 * st)[k], w[k])[0].tolist()
            P[f"load{a}{m}"] = b[:10] + [b[10] * c] * (a == "R")
    P["floor"] = fit_floor(P, R)
    k, gl, T = (abs(d["ay"]) > 8) & (d["v"] > 20), d["ay"] / G, d["dF"] + d["dZ"]
    P["roll"] = lsq(cols([gl, gl * f / 10, gl * z / 10, gl * d["fh"] / 10, gl * d["rh"] / 10], n)[k], T[k])[0].tolist()
    fa, ra = d["sFA"] - 4, d["sRA"] - 8
    P["share"] = lsq((cols([1, fa, ra, ks, kr, fa * ra / 10, f / 10, z / 10, tf, tr], n) * T[:, None])[k], d["dF"][k])[0].tolist()
    P["yaw"] = fit_yaw(D)
    P["drag"], rest = fit_drag(P, R)
    P["slide"], P["eng"], P["diff"] = fit_slide(P, D, rest), fit_brake(D), fit_diff(D)
    P["tyre"] = {a: fit_tyre(R, a) for a in "FR"}
    return P
