"""차의 움직임 계산. 바퀴 하중, 타이어 한계, 미끄럼각을 힘의 균형으로 구한다.

일반적인 경향("윙을 올리면 안정") 대신, 내가 방금 달린 랩의 코너마다 "이 항목을 바꾸면 얼마나 달라지나"를 직접 계산하기 위한 것이다.
차의 숫자는 모두 data/car*.json 에 있다. 게임에서 셋업 하나하나를 바꿔 가며 같은 구간을 달려 잰 값이고, 다음 시즌 게임은 같은 방법으로 재서 파일만 더하면 된다."""
import glob
import json
import math
import os
import zlib

from .const import STEP

G = 9.81
V_ = (15., 35., 60., 95.)                                    # 타이어 표의 속도(m/s)
U_ = (0., .3, .5, .6, .7, .75, .8, .85, .9, .95, 1., 1.1, 1.3)      # 한계 사용률 칸
NU = len(U_)
# 차고가 폭 1만큼 흔들릴 때 바닥에 닿는 깊이의 평균. 칸 0.1, t = (기준 높이 - 평균 차고) / 폭, -4부터 6까지
HIT = [math.exp(-t * t / 2) / math.sqrt(2 * math.pi) + t * .5 * (1 + math.erf(t / math.sqrt(2))) for t in (i / 10 - 4 for i in range(101))]


def hit(t):
    if t <= -4:
        return 0.
    if t >= 5.9:
        return t
    t = (t + 4) * 10
    i = int(t)
    return HIT[i] + (HIT[i + 1] - HIT[i]) * (t - i)


def lerp(x, xs, ys):
    if x <= xs[0]:
        return ys[0]
    for i in range(1, len(xs)):
        if x <= xs[i]:
            return ys[i - 1] + (ys[i] - ys[i - 1]) * (x - xs[i - 1]) / (xs[i] - xs[i - 1])
    return ys[-1]


class Car:
    """한 시즌 차의 성질. 숫자는 게임에서 잰 것"""

    def __init__(self, spec):
        self.P, self.name, self.cap, self.ang = spec, spec["name"], {}, {}
        self.fix = {k: (*v, 0, 1e9)[:4] for k, v in spec.get("lap", {}).items()}
        self.front = self.fix.pop("front", (FRONT,))[0]
        self.fade = spec.get("fade", 0.0)                     # 빨라질수록 출력이 주는 것 가운데 속도 때문인 몫(나머지는 배터리가 끊기는 자리 때문이다)
        for ax in "FR":
            self._tyre(ax)

    def push(self, u):
        """시속 u에서 같은 자리를 조금 더 빨리 지날 때 잃는 미는 힘. 출력이 고르면 출력 그대로이고, 빨라질수록 출력이 주면 그만큼 더 잃는다(kW)"""
        x, y = self.P["power"]
        return lerp(u, x, y) - self.fade * u * (lerp(u + 6, x, y) - lerp(u - 6, x, y)) / 12

    def extra(self, a, b):
        """셋업 a → b에서 계산이 보지 못하는 랩타임(초). 실제 랩타임으로 확인한 값의 범위 안에서만 더한다"""
        at = lambda s, k, lo, hi: max(lo, min(hi, s[k])) / STEP[k]
        return sum(t * (at(b, k, lo, hi) - at(a, k, lo, hi)) for k, (t, _, lo, hi) in self.fix.items())

    # ---- 타이어: 하중, 좌우 하중 차이, 속도마다 버티는 옆힘의 한계와 그때까지의 미끄럼각
    def _tyre(self, ax):
        D0, Dz, Dzz, B0, Bz, C, E, Sh, _, _, Dv, Bv, Dvv, _ = self.P["tyre"][ax]
        da, na = .25, 53
        sin, atan = math.sin, math.atan
        keep = {}

        def curve(z, v):
            """하중 z(N)인 바퀴 하나: 미끄럼각 -13~13도의 옆힘"""
            k = (round(z, 3), v)
            if k not in keep:
                q, w = z / 1000 - 3.5, (v - 50) / 25
                D, B, o = z * (D0 + Dz * q + Dzz * q * q) * (1 + Dv * w + Dvv * w * w), B0 * math.exp(Bz * q + Bv * w), []
                for s in (1, -1):
                    r = []
                    for i in range(na):
                        x = B * (s * i * da + Sh)
                        r.append(D * sin(C * atan(x - E * (x - atan(x)))))
                    o.append(r)
                keep[k] = o
            return keep[k]
        cap, ang = [], []
        for v in V_:
            c1, a1 = [], []
            for e in range(10):
                c2, a2 = [], []
                for f in range(2, 21):
                    F = f * 1000.
                    yo, yi = curve(max(F * (1 + e / 10) / 2, 150.), v)[0], curve(max(F * (1 - e / 10) / 2, 60.), v)[1]
                    y = [a - b for a, b in zip(yo, yi)]
                    j = min(max(1, max(range(na), key=y.__getitem__)), na - 2)
                    y0, y1, y2 = y[j - 1], y[j], y[j + 1]
                    t = (y0 - y2) / (2 * (y0 - 2 * y1 + y2))
                    pk = y1 - .25 * (y0 - y2) * t
                    c2.append(pk / F)
                    a2.append(self._angles([q / pk for q in y[:j + 1 if t > 0 else j]] + [1.], [i * da for i in range(j + 1 if t > 0 else j)] + [(j + t) * da], ax))
                c1.append(c2)
                a1.append(a2)
            cap.append(c1)
            ang.append(a1)
        self.cap[ax], self.ang[ax] = cap, ang

    def _angles(self, u, a, ax):
        """사용률 → 미끄럼각. 한계 근처는 사용률 1%에도 크게 튀므로, 계산한 사용률의 오차 폭만큼 고르게 편다"""
        w = [1 - math.sqrt(max(0., 1 - min(1., x))) for x in u]          # 한계 근처까지 고르게 이으려고 바꾼 눈금
        for i in range(1, len(w)):
            w[i] = max(w[i], w[i - 1] + 1e-9)
        s = self.P["edge"][ax][2]
        E, W, out = (-1.5, -.75, 0., .75, 1.5), (.0958, .2226, .2949 + .0683, .2226, .0958), []
        for x in U_:
            k = s * min(1., x / .7)
            out.append(sum(q * lerp(1 - math.sqrt(max(0., 1 - min(1., max(0., x + e * k)))), w, a) for e, q in zip(E, W)))
        return tuple(out)

    # ---- 셋업 하나의 상수
    def setup(self, s):
        P, f, z = self.P, s["FRH"] - 20., s["RRH"] - 45.
        ks, kr, fw, rw = (s["FS"] - 41) / 10, (s["RS"] - 41) / 10, (s["FW"] - 45) / 10, (s["RW"] - 20) / 10
        a, b, r, h, y, d, e = P["rideF"], P["rideR"], P["roll"], P["share"], P["yaw"], P["drag"], P["diff"]
        L = []
        for m in "01":
            p, q = P["loadF" + m], P["loadR" + m]
            L.append((p[0] + p[1] * fw + p[2] * rw, *p[3:], q[0] + q[1] * fw + q[2] * rw, *q[3:],
                      d[m][0] + d[m][1] * fw + d[m][2] * rw, d[m][3], d[m][4]))
        fa, ra, tf, tr = s["FA"] - 4, s["RA"] - 8, s["FT"] - 29.5, s["RT"] - 20.5
        return dict(                                          # 차고: 그대로인 값, 옆 가속, 앞뒤 가속, 앞 하중, 뒤 하중, 브레이크, 위아래 가속
            a=(a[0] + a[1] * f + a[2] * z + a[7] * ks + a[12] * kr + a[13] * tf + a[14] * tr, a[8], a[9] / G,
               (a[3] + a[4] * ks + a[5] * f + a[6] * z) / 1000, (a[10] + a[11] * kr) / 1000, a[15], a[16]),
            b=(b[0] + b[1] * z + b[2] * f + b[7] * kr + b[10] * tr + b[13] * z * kr, b[8], b[9] / G,
               (b[3] + b[4] * kr + b[5] * z + b[6] * f) / 1000, b[11], b[12]),
            L=L, roll=((r[0] + r[1] * f / 10 + r[2] * z / 10) / G, r[3] / 10 / G, r[4] / 10 / G),
            share=h[0] + h[1] * fa + h[2] * ra + h[3] * ks + h[4] * kr + h[5] * fa * ra / 10 + h[6] * f / 10 + h[7] * z / 10 + h[8] * tf + h[9] * tr,
            bb=s["BB"] / 100, on=e["on"], brake=lerp(s["off"], e["off"], e["brake"]), coast=lerp(s["off"], e["off"], e["coast"]))

    def run(self, S, R, f=None, at=None, slip=True, loads=False, want=None):
        """셋업 S로 R(달린 길)을 지날 때의 [앞 사용률, 뒤 사용률, 항력계수, 앞 미끄럼각, 뒤 미끄럼각, 앞 차고, 뒤 차고].
        f: 속도를 곱할 값들, at: 계산할 점의 번호만. 나머지는 None
        want: (앞, 뒤) 미끄럼각을 주면, 미끄럼각 대신 그 각이 나오는 사용률을 돌려준다

        R.oF, R.oR: 기준 주행에서 정한 사용률 보정. 셋업이 바꾼 사용률을 여기에 그대로 더해 미끄럼각을 읽는다."""
        P, wd, M = self.P, self.P["wd"], R.M
        a0, a1, a2, a3, a4, a5, a6 = S["a"]
        b0, b1, b2, b3, b5, b6 = S["b"]
        a0, b0 = a0 + R.hF, b0 + R.hR
        r0, r1, r2 = S["roll"]
        sh, bb, on, dbr, dco = S["share"], S["bb"], S["on"], S["brake"], S["coast"]
        y0, y1, y2, y3, y4 = P["yaw"]                           # 앞바퀴의 옆힘 몫, 회전 가속, 뒤 좌우 힘 차이(제동, 구동), 앞뒤 가속
        rf, lat = P["slide"]["front"], P["slide"]["lat"]
        pull, rise, y4 = R.pull, R.rise, y4 / G
        e0, e1 = P["eng"]
        ef, er = P["ell"]
        kf, kr = R.kF, R.kR
        qf, qr = R.qF, R.qR
        cF, cR, aF, aR = self.cap["F"], self.cap["R"], self.ang["F"], self.ang["R"]
        n, sqrt = len(R.v), math.sqrt
        gF, gR = R.oF, R.oR
        t = P["floor"]                                          # 바닥이 노면에 닿으면 그만큼 바퀴가 하중을 잃는다
        (w0, w1), (s0, s1), (z0, z1), (z2, z3), mu = t["h"], t["s"], t["F"], t["R"], t["mu"]
        t0, t1 = w0 + 4 * s0, w1 + 4 * s1
        out = [[None] * n for _ in range(7)]
        oU, oV, oD, oA, oB, oh, oH = out
        for i in range(n) if at is None else at:
            v, ax, ay, yd, gv = R.v[i], R.ax[i], R.ay[i], R.yd[i], R.gv[i]
            if f is not None:
                q = f[i]
                v *= q
                q *= q
                ax *= q
                ay *= q
                yd *= q
                gv *= q
            (p0, p3, p4, p5, p6, p7, p8, p9, q0, q3, q4, q5, q6, q7, q8, q9, q10, d0, d3, d4) = S["L"][R.mo[i]]
            v2 = v * v / 1000
            g2 = (ay / G) ** 2
            st = M * G * (1 + gv)
            vf, vr = v2 * qf, v2 * qr
            sF, sR = wd * st + vf * p0 + p8 * ax + p9 * g2, (1 - wd) * st + vr * (q0 + q10 * R.sl[i]) + q8 * ax + q9 * g2
            hF, hR = a0 + a1 * g2 + a2 * ax + a5 * R.br[i] + a6 * gv, b0 + b1 * g2 + b2 * ax + b5 * R.br[i] + b6 * gv
            F, Z = sF, sR
            # 차고 ↔ 다운포스 ↔ 바닥이 받치는 힘: 서로 물려 있어 몇 번 되풀이하면 멈춘다
            for k in range(80):
                h, H = hF + a3 * F + a4 * Z, hR + b3 * Z
                low = h < t0 or H < t1
                x, y = ((h if h > 0 else 0.) - 14) / 10, ((H if H > 0 else 0.) - 18) / 10
                xx, yy, xy = x * x, y * y, x * y
                nf = sF + vf * (p3 * x + p4 * y + p5 * xx + p6 * yy + p7 * xy)
                nr = sR + vr * (q3 * x + q4 * y + q5 * xx + q6 * yy + q7 * xy)
                if low:                                         # 바닥이 닿으면 조금씩 옮겨야 출렁이지 않고, 더 오래 걸린다
                    x, y, q = s0 * hit((w0 - h) / s0), s1 * hit((w1 - H) / s1), .4 if k < 15 else .2
                    nf, nr = F + q * (nf - z0 * x - z1 * y - F), Z + q * (nr - z2 * x - z3 * y - Z)
                if nf < 500:
                    nf = 500.
                if nr < 500:
                    nr = 500.
                x = nf - F + nr - Z if (nf > F) == (nr > Z) else nf - F - nr + Z
                F, Z = nf, nr
                if -3 < x < 3:
                    break
            low, H, drag = hF + a3 * F + a4 * Z, hR + b3 * Z, 0.
            if low < t0 or H < t1:
                drag = mu * ((z0 + z2) * s0 * hit((w0 - low) / s0) + (z1 + z3) * s1 * hit((w1 - H) / s1)) / (v * v)       # 바닥이 끌리는 저항
            if loads:
                oU[i], oV[i] = F, Z
                continue
            h, H = low if low > 0 else 0., H if H > 0 else 0.
            D = d0 + d3 * (h - 14) / 10 + d4 * (H - 18) / 10 + drag
            T = ay * (r0 + r1 * h + r2 * H)                     # 좌우로 옮겨 가는 하중
            dF, dZ = sh * T, (1 - sh) * T
            fx = M * ax + D * v * v + pull[i] * ay + rise[i]
            w = fx + e0 + e1 / v                                # 제동: 앞은 BB만큼, 엔진 브레이크는 뒤만
            ff = bb * w if w < 0 else 0.
            if ff > -rf:                                        # 굴러가는 앞바퀴의 저항
                ff = -rf
            fr = fx - ff
            if fr < 0:
                k = 0. if w > 0 else min(1., -w / 2000)
                dx = y2 * (dbr * k + dco * (1 - k)) * abs(dZ) / Z * fr
            else:
                dx = y3 * on * abs(dZ) / Z * fr
            n_ = M * lat * ay                                   # 옆힘 전체
            nf = n_ * (y0 + y4 * ax) + y1 * yd + dx
            nr = n_ - nf
            if nf < 0:
                nf = 0.
            if nr < 0:
                nr = 0.
            # 표에서 한계를 읽는다(속도, 좌우 차이, 하중)
            if v < 35:
                k, w = 0, (v - 15) / 20
            elif v < 60:
                k, w = 1, (v - 35) / 25
            else:
                k, w = 2, (v - 60) / 35
            w = 0. if w < 0 else 1. if w > 1 else w
            z = []
            for ax, L, d, n_, x_, ell, km, cap, ang, of in ((0, F, dF, nf, ff, ef, kf, cF, aF, gF), (1, Z, dZ, nr, fr, er, kr, cR, aR, gR)):
                x = L / 1000 - 2
                x = 0. if x < 0 else 17.999 if x > 17.999 else x
                a = int(x)
                x -= a
                y = abs(d) / L * 10
                y = 8.999 if y > 8.999 else y
                b = int(y)
                y -= b
                k0, k1, k2, k3 = (1 - x) * (1 - y), x * (1 - y), (1 - x) * y, x * y
                A, B, A2, B2 = cap[k][b], cap[k][b + 1], cap[k + 1][b], cap[k + 1][b + 1]
                c = ((A[a] * k0 + A[a + 1] * k1 + B[a] * k2 + B[a + 1] * k3) * (1 - w) + (A2[a] * k0 + A2[a + 1] * k1 + B2[a] * k2 + B2[a + 1] * k3) * w) * L * km
                u, t = n_ / c, x_ / (ell * c)
                U = sqrt(u * u + t * t)
                z.append(U)
                if want:
                    A, B, A2, B2, x = ang[k][b], ang[k][b + 1], ang[k + 1][b], ang[k + 1][b + 1], want[ax][i] * U / u if u > .05 else 0.
                    p3 = m = 0
                    while m < NU - 2:
                        m += 1
                        p0, p3 = p3, (A[a][m] * k0 + A[a + 1][m] * k1 + B[a][m] * k2 + B[a + 1][m] * k3) * (1 - w) + (A2[a][m] * k0 + A2[a + 1][m] * k1 + B2[a][m] * k2 + B2[a + 1][m] * k3) * w
                        if p3 >= x:
                            break
                    z.append(U_[m - 1] + (U_[m] - U_[m - 1]) * min(1., max(0., (x - p0) / max(p3 - p0, 1e-6))))
                elif slip:                                      # 합친 힘이 전체 미끄럼을 정하고, 옆 미끄럼각은 그중 옆힘의 몫이다
                    x = U + of[i] if of else U
                    if x < .3:
                        m, t = 0, x / .3 if x > 0 else 0.
                    elif x < .5:
                        m, t = 1, (x - .3) / .2
                    elif x < .7:
                        m = 2 if x < .6 else 3
                        t = (x - U_[m]) * 10
                    elif x < 1:
                        m = min(9, 4 + int((x - .7) * 20))
                        t = (x - U_[m]) * 20
                    else:
                        m = 10 if x < 1.1 else 11
                        t = min(1., (x - U_[m]) / (U_[m + 1] - U_[m]))
                    A, B, A2, B2 = ang[k][b], ang[k][b + 1], ang[k + 1][b], ang[k + 1][b + 1]
                    p0 = (A[a][m] * k0 + A[a + 1][m] * k1 + B[a][m] * k2 + B[a + 1][m] * k3) * (1 - w) + (A2[a][m] * k0 + A2[a + 1][m] * k1 + B2[a][m] * k2 + B2[a + 1][m] * k3) * w
                    m += 1
                    p3 = (A[a][m] * k0 + A[a + 1][m] * k1 + B[a][m] * k2 + B[a + 1][m] * k3) * (1 - w) + (A2[a][m] * k0 + A2[a + 1][m] * k1 + B2[a][m] * k2 + B2[a + 1][m] * k3) * w
                    z.append((p0 + (p3 - p0) * t) * (u / U if U > 1e-6 else 0.))
            if slip or want:
                oU[i], oA[i], oV[i], oB[i] = z
            else:
                oU[i], oV[i] = z
            oD[i], oh[i], oH[i] = D, low, H
        return out


def _mean(a, w):
    """앞뒤 w칸까지의 평균"""
    n, acc = len(a), [0.0]
    for x in a:
        acc.append(acc[-1] + x)
    return [(acc[min(n, i + w + 1)] - acc[max(0, i - w)]) / (min(n, i + w + 1) - max(0, i - w)) for i in range(n)]


def _grad(a, h):
    n = len(a)
    return [(a[min(n - 1, i + 1)] - a[max(0, i - 1)]) / (h * (min(n - 1, i + 1) - max(0, i - 1))) for i in range(n)]


def climb(y, h):
    """높이에서 구한 경사(1m 가는 동안 오르는 높이)"""
    return [max(-.2, min(.2, x)) for x in _grad(_mean(y, 2), h)]


def _quant(a, q):
    a = sorted(a)
    i = (len(a) - 1) * q
    k = int(i)
    return a[k] + (a[min(k + 1, len(a) - 1)] - a[k]) * (i - k)


PW = 14                                                       # 앞과 뒤 가운데 먼저 한계에 닿는 쪽을 부드럽게 고르는 정도
# 앞 그립이 늘거나 줄어도 속도에는 그만큼 다 나타나지 않는다. 뒤가 버텨 주는 만큼만 밀어붙이기 때문이다.
# 24개 트랙의 프로 셋업 48개(더 바꿔도 빨라지지 않아야 한다)에서 .2~.35. 뒤 그립과 저항은 계산 그대로 쓴다.
# 같은 사람이 셋업만 바꿔 달린 113쌍으로는 가려지지 않았다(앞 그립의 몫 .1±.3): 그 셋업들은 계산상 랩타임 차이가 거의 없었다(절반이 0.006초 안)
# 차의 숫자 파일에 "lap"이 있으면 그 값을 쓴다: front 는 이 몫, 항목 이름은 계산에 더할 한 칸당 랩타임(초). 저마다 [값, 오차]
FRONT = .25


class Ride:
    """내가 달린 랩 하나(5m 간격). 같은 사람이 같은 길을 다른 셋업으로 달리면 어떻게 되는지 계산한다.

    kF, kR: 이 랩의 노면·타이어에서 앞뒤 그립의 배율. 잰 미끄럼각에 맞춘다.
    qF, qR: 이 차의 앞뒤 다운포스 배율. 잰 바퀴 하중에 맞춘다(논이퀄 차는 저마다 다르다).
    hF, hR: 계산한 앞뒤 차고에 더할 값(mm). 잰 차고에 맞춘다."""

    def __init__(self, car, g, setup, fuel=None, road=None, step=5.0):
        self.car, self.g, self.A, self.h = car, g, setup, step
        self.S = car.setup(setup)
        self.kF = self.kR = self.qF = self.qR = 1.0
        self.hF = self.hR = 0.0
        self.oF = self.oR = None
        self.M = car.P["M0"] + (fuel if fuel is not None else 7.0)
        n = self.n = len(g["v"])
        v = self.v = [max(12.0, x / 3.6) for x in g["v"]]
        self.th, self.br = g["th"], g["br"]
        self.g_ok = bool(g.get("gl")) and any(g["gl"])
        if self.g_ok:                                         # 게임이 보내는 가속도 센서 값
            self.ax = [x * G for x in g["gg"]]
            y = [x * G for x in g["gl"]]
            gv = list(g["gv"])
            r = _mean([abs(x) for x in g["yr"]], 1)
        else:                                                 # 예전 랩: 지나간 자리와 속도로 구한다
            x, z = _mean(g["x"], 1), _mean(g["z"], 1)
            dx, dz = _grad(x, step), _grad(z, step)
            a, off = [], 0.0
            for i in range(n):
                q = math.atan2(dz[i], dx[i]) + off
                while a and q - a[-1] > math.pi:
                    q, off = q - 2 * math.pi, off - 2 * math.pi
                while a and q - a[-1] < -math.pi:
                    q, off = q + 2 * math.pi, off + 2 * math.pi
                a.append(q)
            k = _mean(_grad(a, step), 2)
            u = _mean(v, 1)
            self.ax = [p * q for p, q in zip(u, _grad(u, step))]
            y = [p * p * q for p, q in zip(u, k)]
            r = [p * abs(q) for p, q in zip(u, k)]
            kv = (road or {}).get("kv") or []
            gv = [c * p * p / G for c, p in zip(kv, v)] if len(kv) >= n else [0.0] * n
        self.ay = [abs(q) for q in y]
        # 바퀴가 이겨 내야 하는 힘: 옆으로 미끄러지는 타이어의 저항 = 앞 옆힘 x (조향각 + 앞 미끄럼각) + 뒤 옆힘 x 뒤 미끄럼각, 그리고 경사와 구름 저항
        s, L = car.P["slide"], car.P["slide"]["L"]
        f0 = self.f0 = car.P["yaw"][0]
        self.wk = s["k"] * s["lat"] * self.M
        af, ar = ([min(.14, abs(x) * math.pi / 180) for x in _mean(g[k], 1)] for k in ("sf", "sr"))
        turn = [x / u for x, u in zip(r, v)]                  # 1m 가는 동안 도는 각
        self.wt = [self.wk * f0 * L * x for x in turn]
        self.pull = [t + self.wk * (2 * f0 * a + (1 - 2 * f0) * b) for t, a, b in zip(self.wt, af, ar)]
        up = climb(g["y"], step) if any(g.get("y") or ()) else (road or {}).get("up") or []
        self.rise = [s["rest"] + self.M * G * x for x in up[:n]] if len(up) >= n else [s["rest"]] * n
        if not self.g_ok:                                     # 속도에서 구한 가속은 나아가는 방향이라, 차가 보는 방향으로 바꾼다
            self.ax = [x + y * max(0., b - car.P["wd"] * L * t) for x, y, b, t in zip(self.ax, self.ay, ar, turn)]
        self.gv = [max(-.9, min(2.5, x)) for x in gv]
        self.yd = [max(-4.0, min(4.0, p * q)) for p, q in zip(v, _grad(_mean(r, 1), step))]
        self.sl = [min(8.0, abs(x)) for x in _mean(g["sr"], 1)]       # 뒤가 옆으로 미끄러지면 뒤 다운포스가 준다
        self.mo = self._mode(g.get("sm"), (road or {}).get("sm") or [])
        self.turn = [i for i in range(n) if self.ay[i] > 1.3 * G and v[i] > 19]
        self.base = None

    def _mode(self, sm, zone):
        """액티브 윙이 직선 모드인 곳. 신호가 없는 예전 랩은 이 트랙에서 잰 구간, 그것도 없으면 달린 모양으로 짐작한다"""
        n = self.n
        if sm and any(sm):
            return [1 if x > .5 else 0 for x in sm]
        if len(zone) >= n:
            return [1 if zone[i] > .5 and self.br[i] < .1 else 0 for i in range(n)]
        m = [self.th[i] > .95 and self.br[i] < .05 and self.ay[i] < 1.9 * G and self.v[i] > 50 for i in range(n)]
        out, i = [0] * n, 0
        while i < n:
            j = i
            while j < n and m[j]:
                j += 1
            if (j - i) * self.h >= 120:
                while j < n and self.th[j] > .5 and self.br[j] < .05:      # 한번 열리면 발을 뗄 때까지 열려 있다
                    j += 1
                out[i + 4:j] = [1] * (j - i - 4)
            i = max(j, i + 1)
        return out

    def fit(self):
        """이 랩의 다운포스·차고·그립을 잰 값에 맞춘다"""
        c, g, P = self.car, self.g, self.car.P
        if g.get("lf") and any(g["lf"]):
            at = [i for i in range(0, self.n, 2) if self.v[i] > 45 and not self.mo[i] and self.gv[i] < .6]
            for _ in range(2):
                if len(at) < 30:
                    break
                self._height(at)
                o = self._loads(at)
                for ax, key, wd in (("F", "lf", P["wd"]), ("R", "lr", 1 - P["wd"])):
                    q = P["load" + ax + "0"]
                    a = b = 0.0
                    for i, m in zip(at, o[ax]):
                        rest = wd * self.M * G * (1 + self.gv[i]) + q[8] * self.ax[i] + q[9] * (self.ay[i] / G) ** 2
                        a += (g[key][i] - rest) * (m - rest)
                        b += (m - rest) ** 2
                    k = "q" + ax
                    setattr(self, k, max(.6, min(1.5, getattr(self, k) * a / b)) if b else 1.0)
        if any(x > .3 for x in map(abs, g["sr"])) and len(self.turn) > 40:
            for ax, key, j in (("kF", "sf", 3), ("kR", "sr", 4)):
                T = [abs(g[key][i]) for i in self.turn]
                lo, hi = .75, 1.35
                for _ in range(11):
                    setattr(self, ax, (lo + hi) / 2)
                    o = c.run(self.S, self, at=self.turn)[j]
                    if _quant([o[i] - t for i, t in zip(self.turn, T)], .5) > 0:
                        lo = (lo + hi) / 2
                    else:
                        hi = (lo + hi) / 2
                setattr(self, ax, (lo + hi) / 2)
        return self

    def _height(self, at):
        o = self.car.run(self.S, self, at=at, slip=False)
        for ax, key, j in (("hF", "fh", 5), ("hR", "rh", 6)):
            m = self.g.get(key)
            d = [m[i] - o[j][i] for i in at if m[i] > 2] if m else []          # 바닥에 닿은 곳은 0으로 잘려 있어 뺀다
            if len(d) > 20:
                setattr(self, ax, max(-6.0, min(6.0, getattr(self, ax) + _quant(d, .5))))

    def _loads(self, at):
        o = self.car.run(self.S, self, at=at, slip=False, loads=True)
        return dict(F=[o[0][i] for i in at], R=[o[1][i] for i in at])

    def ready(self):
        """같은 셋업으로 달릴 때의 사용률과, 속도·가속을 조금 바꿨을 때 사용률이 얼마나 변하는지"""
        if self.base:
            return self
        c, n, h, g = self.car, self.n, .004, self.g
        o = c.run(self.S, self)
        # 지금 한계의 어디쯤에 있는지: 1에 가깝게 계산된 사용률은 대부분 계산 오차라서 줄여 읽고, 잰 미끄럼각에서 거꾸로 구한 사용률과 섞는다
        m = c.run(self.S, self, at=self.turn, want=[[abs(x) for x in g[k]] for k in ("sf", "sr")])
        for name, ax, j, k in (("oF", "F", 0, 3), ("oR", "R", 1, 4)):
            b, q, _, w = c.P["edge"][ax]
            s = [0.0 if x < b else (q - 1) * (x - b) for x in o[j]]
            for i in self.turn:
                s[i] += w * (m[k][i] - o[j][i] - s[i])
            setattr(self, name, s)
        self.base = o = c.run(self.S, self)
        U, V = o[0], o[1]
        t = [i for i in range(n) if self.ay[i] > 1.6 * G] or list(range(n))
        self.lf = _quant([U[i] for i in t], .9)
        self.lr = max(_quant([V[i] for i in t], .95), .93 * self.lf)
        self.e0 = self._e(U, V)
        f = [1 + h] * n
        keep, self.ax = self.ax, [x / (1 + h) ** 2 for x in self.ax]          # 속도만 바꾸고 앞뒤 가속도는 그대로
        a = c.run(self.S, self, f)
        self.ax = [x + .3 for x in keep]
        b = c.run(self.S, self, slip=False)
        self.ax = keep
        self.ev = [(x - y) / (h * v) for x, y, v in zip(self._e(a[0], a[1]), self.e0, self.v)]
        self.ea = [(x - y) / .3 for x, y in zip(self._e(b[0], b[1]), self.e0)]
        self.vp = _grad(self.v, self.h)
        self.W = self._slide(o)
        f = (1 + h) ** 2
        w = [(x * f - y + t * q * (f - 1)) / (h * v) for x, y, t, q, v in zip(self._slide(a), self.W, self.wt, self.ay, self.v)]
        self.K = [c.push(v * 3.6) * 1e3 / (self.M * v * v) + (2 * D * v + x) / self.M for v, D, x in zip(self.v, o[2], w)]
        self.full = [self.th[i] > .97 and self.br[i] < .02 and self.e0[i] < .95 for i in range(n)]
        # 브레이크를 끝까지 밟은 직선 제동은 그립이 아니라 브레이크 힘이 정한다
        self.stop = [self.br[i] > .9 and self.e0[i] < .93 and self.v[i] > 40 for i in range(n)]
        # 벽이나 다른 차에 부딪힌 곳: 한계를 훌쩍 넘었거나, 브레이크를 밟지 않았는데 크게 느려졌다(페달에서 발을 떼도 2g보다 크게 느려지지 않는다).
        # 타이어가 낸 힘이 아니므로 셋업이 달라져도 여기서 달라지는 속도는 없다고 본다. 앞에서 달라진 것은 그대로 이어진다
        self.hit = [self.e0[i] > 1.3 or self.e0[i] > .5 and not self.full[i] and self.br[i] < .04 and self.ax[i] < (-1.5 if self.th[i] > .5 else -3) * G for i in range(n)]
        return self

    def _slide(self, o):
        """미끄럼각에 따라 달라지는 저항(N)"""
        a, b = 2 * self.f0 * self.wk * math.pi / 180, (1 - 2 * self.f0) * self.wk * math.pi / 180
        return [y * (a * p + b * q) for y, p, q in zip(self.ay, o[3], o[4])]

    def _e(self, U, V):
        lf, lr = self.lf, self.lr
        return [((a / lf) ** PW + (b / lr) ** PW) ** (1 / PW) for a, b in zip(U, V)]

    def to(self, S):
        """셋업 S로 바꿨을 때 곳마다 속도가 얼마나 달라지나(m/s). 운전자는 뒤 한계를 지금과 같은 만큼 쓰고, 앞은 front 만큼만 따라간다고 본다.
        코너를 지금 속도 그대로 돌 때의 변화는 still에 남는다: 직선에서 얻거나 잃는 것만이다."""
        self.ready()
        o = self.last = self.car.run(S, self)
        n, v, M = self.n, self.v, self.M
        u = [a + self.car.front * (b - a) for a, b in zip(self.base[0], o[0])]
        de = [a - b for a, b in zip(self._e(u, o[1]), self.e0)]
        dD = [((a - b) * x * x + p - q) / M for a, b, x, p, q in zip(o[2], self.base[2], v, self._slide(o), self.W)]
        self.still = self._run([0.0] * n, dD)
        return self._run(de, dD)

    def _run(self, de, dD):
        """한계 사용률이 de, 끄는 힘이 dD(m/s²)만큼 달라졌을 때 곳마다의 속도 변화"""
        n, h, v, M = self.n, self.h, self.v, self.M
        ev, ea, vp, K, e0, full, hit = self.ev, self.ea, self.vp, self.K, self.e0, self.full, self.hit
        L, x = [0.0] * n, 0.0
        for _ in (0, 1):                                      # 두 바퀴 돌아 출발선의 속도까지 이어지게 한다
            for i in range(n):
                g = v[i] / h
                if hit[i]:
                    pass
                elif full[i]:
                    q = g + vp[i] + K[i]
                    if q > 0:
                        x = (g * x - dD[i]) / q
                elif ea[i] > .002:
                    q = ev[i] + ea[i] * vp[i]
                    g *= ea[i]
                    x = (g * x - de[i]) / (g + (q if q > 2e-4 else 2e-4))
                elif e0[i] > .5 and (ev[i] > 3e-3 or e0[i] < 1.1):      # 한계를 넘었는데 속도에 따라 사용률이 늘지 않는 곳도 부딪힌 자리다
                    x = -de[i] / (ev[i] if ev[i] > 3e-3 else 3e-3)
                L[i] = x
        out, x, D0 = [0.0] * n, L[0], self.base[2]
        for j in range(2 * n - 1, -1, -1):
            i = j % n
            g = v[i] / h
            if self.stop[i]:
                x = (g * x + dD[i]) / max(g - vp[i] - 2 * D0[i] * v[i] / M, .5 * g)
            elif self.br[i] > .04 and ea[i] < -.002:
                q = ev[i] + ea[i] * vp[i]
                g *= -ea[i]
                x = x if hit[i] else (g * x - de[i]) / (g + (q if q > 2e-4 else 2e-4))
            else:
                x = L[i]
            out[i] = x
        return out

    def time(self, dv, a=0, b=None):
        """구간 a~b(칸)의 시간 변화(초)"""
        v, h = self.v, self.h
        return -sum(dv[i] / (v[i] * v[i]) for i in range(a, self.n if b is None else b)) * h

    def drive(self, S, dv, at=None):
        """그 속도로 달릴 때의 사용률·미끄럼각·차고"""
        return self.car.run(S, self, [1 + max(-.05, min(.05, d / v)) for d, v in zip(dv, self.v)], at)


def load(folder):
    """{팀 번호: Car}. 잰 숫자가 있는 차만. 없으면 빈 사전이고, 그런 차는 일반적인 경향으로 추천한다"""
    out = {}
    for f in sorted(glob.glob(os.path.join(folder, "car*.json"))):
        with open(f, "rb") as h:
            b = h.read()
        s = json.loads(b)
        c = Car(s)
        c.id = f"{zlib.crc32(b):08x}"                         # 숫자가 바뀌면 예전 계산을 다시 하려고
        for t in s["teams"]:
            out[t] = c
    return out
