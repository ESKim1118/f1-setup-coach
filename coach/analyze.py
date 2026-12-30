"""랩에서 코너별 움직임을 뽑는다."""
import bisect
import math

CLASSES = ("slow", "mid", "fast")
CLASS_NAME = {"slow": "저속", "mid": "중속", "fast": "고속"}
# 이보다 크면 휠스핀으로 세는 뒷바퀴 슬립비. 미는 힘은 0.10~0.14에서 가장 크고 0.18을 넘으면 뚜렷이 준다(measure/README.md).
# 트랙션 컨트롤도 0.15~0.2를 일부러 유지하고 가끔 조금 넘긴다. 켜고 달린 랩(HELD)에서는 그것까지 놓친 것만 센다
SPIN, HELD = .2, .25
# 1초에 이보다 적게 받은 랩은 미끄럼 수치 넷을 이은 신호에서 잰다(reslip). 60Hz로 두고 받은 랩은 보통 53~60이 남지만(0.4m도 안 움직인 신호는 뺀다), 신호를 잃거나 아주 느리게 달리면 30대까지도 내려간다.
# 그런 랩도 이은 신호에서 재는 쪽이 다 받은 것에 가깝다(실제 녹화에서 셋에 하나를 잃으면 잡음의 0.1배, 받은 그대로는 2배 다르다). 어느 랩과 견줄 수 있는지는 이 문턱이 아니라 Engine.low가 가른다
LOW = 40


def klass(v):
    return "slow" if v < 120 else "mid" if v < 200 else "fast"


def quant(a, q):
    if not a:
        return 0.0
    a = sorted(a)
    i = (len(a) - 1) * q
    k = int(i)
    return a[k] + (a[min(k + 1, len(a) - 1)] - a[k]) * (i - k)


def median(a):
    return quant(a, 0.5)


def interp(xs, ys, x):
    i = bisect.bisect_left(xs, x)
    if i <= 0:
        return ys[0]
    if i >= len(xs):
        return ys[-1]
    a, b = xs[i - 1], xs[i]
    return ys[i] if b == a else ys[i - 1] + (ys[i] - ys[i - 1]) * (x - a) / (b - a)


MEAN = ("gl", "gg", "gv", "lf", "lr", "fh", "rh")           # 떨림이 커서 칸 안의 평균을 쓰는 신호(가속도 센서, 바퀴 하중, 차고)


def grid(s, length, step=5):
    """거리 간격이 같은 표로 바꾼다(비교·그래프용)."""
    n = int(length // step) + 1
    d = s["d"]
    out = {}
    for k in ("t", "v", "th", "br", "st", "sf", "sr", "yr", "x", "z", "y", "sm") + MEAN:
        if not s.get(k):
            continue
        ys, j, row = s[k], 0, []
        for i in range(n):
            x = i * step
            while j < len(d) - 1 and d[j] < x:
                j += 1
            if j == 0:
                row.append(ys[0] if k != "t" else ys[0] * (x / d[0] if d[0] > 0 else 1))
            else:
                a, b = d[j - 1], d[j]
                f = 0 if b == a else min(1.4, max(0.0, (x - a) / (b - a)))
                row.append(ys[j - 1] + (ys[j] - ys[j - 1]) * f)
        if k in MEAN:
            acc, lo, hi = [0.0], 0, 0
            for y in ys:
                acc.append(acc[-1] + y)
            for i in range(n):
                x = i * step
                while lo < len(d) and d[lo] < x - step:
                    lo += 1
                while hi < len(d) and d[hi] <= x + step:
                    hi += 1
                if hi - lo > 1:
                    row[i] = (acc[hi] - acc[lo]) / (hi - lo)
        out[k] = row
    return out


def wheels(s, length, step=5):
    """바퀴가 헛돌거나 잠긴 정도(슬립비)는 칸 안에서 가장 큰 값, 기어는 가장 가까운 값, 타이어 겉 온도는 사이값.
    휠스핀과 잠김으로 세는 기준을 나중에 바꿔도 다시 셀 수 있게 남긴다"""
    d, out = s["d"], {k: [] for k in ("wr", "wf", "g", "tf", "tr")}
    lo = 0
    for i in range(int(length // step) + 1):
        x = i * step
        while lo < len(d) - 1 and d[lo] < x - step / 2:
            lo += 1
        hi = lo + 1
        while hi < len(d) and d[hi] < x + step / 2:
            hi += 1
        j = min(range(max(0, lo - 1), hi), key=lambda q: abs(d[q] - x))
        for k in ("wr", "wf"):
            out[k].append(round(max(-3.0, min(3.0, max(s[k][lo:hi], key=abs))), 2))
        out["g"].append(s["g"][j])
        for k in ("tf", "tr"):
            out[k].append(round(s[k][j]))
    return out


def _smooth(a, w):
    n, out, acc = len(a), [], [0.0]
    for x in a:
        acc.append(acc[-1] + x)
    for i in range(n):
        lo, hi = max(0, i - w), min(n, i + w + 1)
        out.append((acc[hi] - acc[lo]) / (hi - lo))
    return out


def curvature(g, step=5):
    """도는 정도(1/m). 요레이트가 없으면 위치에서 구한다."""
    if any(abs(y) > 0.05 for y in g["yr"]):
        k = [y / max(8.0, v / 3.6) for y, v in zip(g["yr"], g["v"])]
    elif any(g["x"]):
        n, k = len(g["x"]), [0.0] * len(g["x"])
        for i in range(3, n - 3):
            ax, az = g["x"][i] - g["x"][i - 3], g["z"][i] - g["z"][i - 3]
            bx, bz = g["x"][i + 3] - g["x"][i], g["z"][i + 3] - g["z"][i]
            da = math.atan2(ax * bz - az * bx, ax * bx + az * bz)
            k[i] = da / (3 * step)
    else:
        k = [-abs(s) * 0.02 if s < 0 else abs(s) * 0.02 for s in g["st"]]
    return _smooth(k, 3)


def spun(g):
    """뒤가 돌아 버린 랩인지. 한계까지 밀어도 뒤 미끄럼각은 20도를 넘지 않는다"""
    return any(abs(x) > 35 and v > 40 for x, v in zip(g["sr"], g["v"]))


def corner_map(g, length, official=None, step=5):
    """코너 위치와 구간. official: [(이름, 위치 비율)]. 한 번 만들면 그 트랙에서 계속 쓴다."""
    k = curvature(g, step)
    n = len(k)
    ak = [min(abs(x), 0.03) for x in k]
    v = g["v"]
    pts = []
    if official:
        best = None
        for off in range(-200, 201, 5):
            idx = [int((f * length + off) / step) % n for _, f in official]
            sc = sum(ak[i] ** 0.5 for i in idx) - abs(off) * 2e-4
            if best is None or sc > best[0]:
                best = (sc, off)
        ps = [f * length + best[1] for _, f in official]
        for i, (name, _) in enumerate(official):
            lo = max(ps[i] - 70, (ps[i - 1] + ps[i]) / 2 if i else 0)
            hi = min(ps[i] + 70, (ps[i] + ps[i + 1]) / 2 if i + 1 < len(ps) else length - 5)
            a, b = max(0, int(lo / step)), min(n - 1, int(hi / step))
            if b <= a:
                continue
            # 가장 많이 도는 곳과 가장 느린 곳을 함께 본다
            vm = min(v[a:b + 1])
            j = max(range(a, b + 1), key=lambda q: ak[q] / 0.01 - (v[q] - vm) / 25)
            pts.append([name, j * step])
    else:
        i, num = 2, 0
        while i < n - 2:
            if ak[i] > 0.0022:
                j = i
                while j < n - 1 and ak[j] > 0.0015 and k[j] * k[i] > 0:
                    j += 1
                if (j - i) * step >= 25:
                    vm = min(v[i:j + 1])
                    q = max(range(i, j), key=lambda q: ak[q] / 0.01 - (v[q] - vm) / 25)
                    num += 1
                    pts.append([str(num), q * step])
                i = j + 1
            else:
                i += 1
    pts = [p for i, p in enumerate(pts) if i == 0 or p[1] - pts[i - 1][1] >= 15]
    # 구간 경계: 다음 코너의 제동(또는 발 떼기) 시작점, 가까우면 중간
    bounds = [0.0]
    for (_, a), (_, b) in zip(pts, pts[1:]):
        cut = (a + b) / 2
        if b - a > 110:
            q = int((b - 25) / step)
            while q * step > a + 40 and not (g["br"][q] < 0.03 and g["th"][q] > 0.9 and ak[q] < 0.0015):
                q -= 1
            if q * step > a + 40:
                cut = q * step
        bounds.append(float(cut))
    bounds.append(float(length))
    out = []
    for i, (name, p) in enumerate(pts):
        a, b = int(max(bounds[i], p - 60) / step), int(min(bounds[i + 1], p + 60) / step)
        vm = min(v[a:b + 1] or [v[min(n - 1, int(p / step))]])
        out.append(dict(n=name, p=float(p), a=bounds[i], b=bounds[i + 1], c=klass(vm), v=round(vm),
                        dir=1 if k[min(n - 1, int(p / step))] > 0 else -1))
    return out


def steer_sign(s):
    """조향과 회전 방향의 부호 관계."""
    a = sum(x * y for x, y, v in zip(s["st"], s["yr"], s["v"]) if v > 60)
    return 1 if a >= 0 else -1


def yaw_sign(s, cmap):
    """요 각속도의 부호가 코너 방향(dir)과 같은지(+1) 반대인지(-1)"""
    d, y, t = s["d"], s["yr"], 0.0
    for c in cmap:
        q = min(bisect.bisect_left(d, c["p"]), len(d) - 1)
        t += y[q] * c["dir"]
    return 1 if t >= 0 else -1


def lateral(g, step=5):
    """옆으로 쏠리는 힘(g)과 그 방향. 센서 신호가 없던 예전 랩은 지나간 자리로 구한다."""
    if any(g.get("gl") or ()):
        return g["gl"]
    return [k * (v / 3.6) ** 2 / 9.81 for k, v in zip(curvature(dict(g, yr=g.get("yr") or [0], st=g.get("st") or [0] * len(g["v"])), step), g["v"])]


def turn_in(s, cmap):
    """코너마다 차가 그 코너 쪽으로 돌기 시작한 자리. 구간이 시작될 때 아직 앞 코너 쪽으로 돌고 있는 코너에만 있고, 나머지는 None.

    붙어 있는 코너에서는 앞 코너의 미끄럼이 이 구간까지 이어진다. 그것을 이 코너의 것으로 세지 않으려고 쏠리는 방향이 바뀌는 자리를 찾는다.
    짧은 시케인처럼 구간이 끝날 때까지 바뀌지 않으면 구간의 끝이다(이 코너의 미끄럼은 잴 수 없다)."""
    d, lat = s["d"], s.get("gl")
    if not lat or not any(lat):
        return [None] * len(cmap)
    at = lambda x: min(bisect.bisect_left(d, x), len(d) - 1)
    side, out = 1 if sum(lat[at(c["p"])] * c["dir"] for c in cmap) >= 0 else -1, []
    for c in cmap:
        i0, i1, z = at(c["a"]), at(c["b"]), side * c["dir"]
        j, pull = i0, 0.0
        while j < i1 and min(lat[j] * z, lat[j + 1] * z) < 0 and d[j] <= c["p"] + 45:      # 연석에서 한 번 튄 값에 멈추지 않는다
            j, pull = j + 1, max(pull, -lat[j] * z)
        out.append(j if pull > .5 and d[j] <= c["p"] + 45 else None)          # 직선에서 조금 흔들린 것은 세지 않는다
    return out


def parts(s, cmap, few=0):
    """코너마다 진입·중간·탈출로 볼 신호의 번호. 실제로 달린 값과 계산한 값을 같은 자리에서 비교하려고 따로 구한다.

    E 진입, M 중간, X 탈출, S 휠스핀을 세는 자리(붙어 있는 코너에서 앞 코너와 이어지는 부분까지)
    few: 탈출에서 가속 페달을 밟은 신호가 이보다 많아야 그것만 본다. 아니면 안 밟은 것까지 본다"""
    d, v, th, br, st = (s[k] for k in ("d", "v", "th", "br", "st"))
    out = []
    for c, j in zip(cmap, turn_in(s, cmap)):
        i0, i1 = bisect.bisect_left(d, c["a"]), bisect.bisect_left(d, c["b"])
        i1 = min(i1, len(d) - 1)
        if i1 - i0 < 4:
            out.append(None)
            continue
        lo, hi = bisect.bisect_left(d, max(c["a"], c["p"] - 60)), bisect.bisect_left(d, min(c["b"], c["p"] + 60))
        lo, hi = min(lo, i1 - 1), max(min(hi, i1), min(lo, i1 - 1) + 1)
        ap = min(range(lo, hi), key=lambda q: v[q] + abs(d[q] - c["p"]) * 0.03)
        j = j or i0
        ent = [q for q in range(j, ap + 1) if abs(st[q]) > 0.05 and d[ap] - d[q] < 110 and th[q] < 0.95]
        mid = [q for q in range(j, i1 + 1) if abs(d[q] - d[ap]) <= 14]

        def leave(go):
            q, ex = go, []
            while q <= i1 and d[q] - d[go] < 170:
                if br[q] > 0.05 and d[q] - d[go] > 15:
                    break
                ex.append(q)
                if th[q] > 0.95 and abs(st[q]) < 0.03 and d[q] - d[go] > 25:
                    break
                q += 1
            on = [q for q in ex if th[q] > 0.15]
            return [q for q in (on if len(on) > few else ex) if v[q] > 35]
        X = leave(max(ap, j))
        out.append(dict(ap=ap, i0=i0, i1=i1, E=[q for q in ent if v[q] > 35], M=[q for q in mid if v[q] > 35], X=X, S=leave(ap) if j > ap else X))
    return out


def slip(af, ar, p):
    """한 코너의 미끄럼 수치 넷. af, ar: 앞/뒤 미끄럼각의 크기"""
    E, M, X = p["E"], p["M"], p["X"]
    return dict(us_in=median([af[q] - ar[q] for q in E]) if len(E) > 3 else None, rs_in=quant([ar[q] for q in E], .93) if len(E) > 3 else None,
                us_mid=median([af[q] - ar[q] for q in M]) if len(M) > 2 else None, rs_out=quant([ar[q] for q in X], .93) if len(X) > 3 else None)


def corners(s, cmap, spin=SPIN):
    """코너마다 진입/중간/탈출 수치. s는 원래 간격 그대로의 신호. spin: 휠스핀으로 세는 슬립비"""
    d, t, v, th, br, st = (s[k] for k in ("d", "t", "v", "th", "br", "st"))
    af, ar = [abs(x) for x in s["sf"]], [abs(x) for x in s["sr"]]
    has = any(x > 0.3 for x in ar)
    sg = steer_sign(s)
    ys = yaw_sign(s, cmap)
    gears = s.get("g") if any(s.get("g") or ()) else None
    out = []
    for c, p in zip(cmap, parts(s, cmap)):
        if not p:
            out.append(None)
            continue
        ap, i0, i1, E, S = p["ap"], p["i0"], p["i1"], p["E"], p["S"]
        r = dict(tt=round(interp(d, t, c["b"]) - interp(d, t, c["a"])), vmin=round(v[ap]),
                 vex=round(interp(d, v, min(c["b"], d[ap] + 80))), vend=v[i1])
        dt = [(t[q + 1] - t[q]) / 1000 for q in range(i0, i1)] + [0.0]
        dt = [min(0.1, max(0.0, x)) for x in dt]
        if has:
            r.update({k: None if x is None else round(x, 2) for k, x in slip(af, ar, p).items()})
            r["ov_out"] = round(sum(dt[q - i0] for q in S if ar[q] - af[q] > 1.5), 3)
            # 카운터 스티어: 차가 코너 방향으로 도는데(yr) 핸들은 반대이고, 뒤가 앞보다 확실히 더 미끄러질 때만
            cs = lambda q: (st[q] * s["yr"][q] * sg < 0 and abs(s["yr"][q]) > .15 and abs(st[q]) > .02
                            and ar[q] > 4.5 and ar[q] > af[q] + 1 and s["yr"][q] * c["dir"] * ys > 0)
            r["cs_in"] = round(sum(dt[q - i0] for q in E if cs(q)), 3)
            r["cs_out"] = round(sum(dt[q - i0] for q in S if cs(q)), 3)
            r["spin"] = round(sum(dt[q - i0] for q in S if s["wr"][q] > spin), 3)
            for k, x in (("sp15", .15), ("sp25", .25)):      # 기준을 다시 정할 때 쓰려고 남긴다. 아직 쓰지 않는다
                r[k] = round(sum(dt[q - i0] for q in S if s["wr"][q] > x), 3)
            r["lockF"] = round(sum(dt[q - i0] for q in range(i0, ap + 1) if br[q] > .2 and s["wf"][q] < -0.25), 3)
            r["lockR"] = round(sum(dt[q - i0] for q in range(i0, ap + 1) if br[q] > .2 and s["wr"][q] < -0.25), 3)
        full = next((q for q in range(ap, i1 + 1) if th[q] > .9), i1)
        r["thr"] = round(d[full] - d[ap])
        if gears:                                       # 가속을 시작할 때의 기어
            r["gear"] = next((gears[q] for q in S if th[q] >= .5), None)
        lifts, peak = 0, 0.0
        for q in range(ap, i1):
            if br[q] > .05:
                break
            if d[q] > c["b"] - 40:
                break
            peak = max(peak, th[q])
            if peak > .5 and th[q] < peak - .25:
                lifts += 1
                peak = th[q]
        r["lift"] = lifts
        out.append(r)
    return out


def reslip(s, cs, cmap):
    """드문 신호(LOW 미만)로 받은 랩: 코너마다 미끄럼 수치 넷만, 받은 신호 사이를 직선으로 이어 1/60초 간격으로 만든 신호에서 다시 잰다(cs를 고친다).

    받은 그대로는 짧은 진입과 탈출에 신호가 서너 개뿐이라 수치가 비거나 치우친다. 나머지 수치는 받은 그대로 둔다: 휠스핀이나 잠김처럼 시간을 세는 것은 사이를 이으면 짧게 나온다"""
    k = [round((b - a) * .06) for a, b in zip(s["t"], s["t"][1:])]
    k = [x if 1 < x <= 12 else 1 for x in k]                # 일시정지처럼 크게 빈 곳은 잇지 않는다
    f = {q: [a + (b - a) * (j / n) for a, b, n in zip(s[q], s[q][1:], k) for j in range(n)] + s[q][-1:] for q in ("d", "v", "th", "br", "st", "sf", "sr", "gl")}
    af, ar = [abs(x) for x in f["sf"]], [abs(x) for x in f["sr"]]
    for c, p in zip(cs, parts(f, cmap, 3)):                 # 3: slip()이 탈출을 재는 데 넷이 넘게 있어야 한다. 가속 페달을 놓는 사이의 이은 값 한두 개만 남으면 잴 수 없다
        if c and p and "rs_out" in c:                       # 미끄럼을 보내지 않은 랩에는 그 수치가 없다
            c.update({q: None if x is None else round(x, 2) for q, x in slip(af, ar, p).items()})


def part_slips(cs, g, cmap, step=5):
    """저장된 랩에서 앞 코너에 붙어 있는 코너의 미끄럼을 다시 구한다. 예전 버전은 앞 코너의 미끄럼까지 함께 셌다."""
    if not g or not cmap or not cs or len(cs) != len(cmap) or not any(g.get("sr") or ()):
        return cs
    lat = lateral(g, step)
    st = g["st"] if any(g.get("st") or ()) else [.2 if abs(a) * 9.81 > .0008 * (v / 3.6) ** 2 else 0.0 for a, v in zip(lat, g["v"])]
    s = dict(d=[i * step for i in range(len(g["v"]))], v=g["v"], th=g["th"], br=g["br"], st=st, gl=lat)
    for c, was, p in zip(cs, parts(dict(s, gl=None), cmap), parts(s, cmap)):
        if c and p and c.get("rs_out") is not None:           # 보는 자리가 달라진 수치만
            new = slip(g["sf"], g["sr"], p)
            c.update({k: None if new[k] is None else round(new[k], 2) for k, w in (("rs_out", "X"), ("rs_in", "E"), ("us_in", "E"), ("us_mid", "M")) if p[w] != was[w]})
    return cs


def true_ends(cs, t, cmap, ms, step=5):
    """첫 코너와 마지막 코너의 시간을 출발선(0초)과 확정된 랩타임에 맞춘다. 신호는 출발선에서 딱 끊기지 않아 최대 0.1초씩 빠진다."""
    if not cs or len(cs) != len(cmap) or len(cs) < 2:
        return cs

    def at(x):
        i = min(int(x / step), len(t) - 2)
        return t[i] + (t[i + 1] - t[i]) * (x / step - i)
    if cs[0]:
        cs[0]["tt"] = round(at(cmap[0]["b"]))
    if cs[-1]:
        cs[-1]["tt"] = round(ms - at(cmap[-1]["a"]))
    return cs


def brake_points(br, cmap, step=5):
    """코너마다 브레이크를 밟기 시작한 곳(정점에서 몇 m 앞). 안 밟았으면 None"""
    out = []
    for i, c in enumerate(cmap):
        q, lo = min(int(c["p"] / step) + 3, len(br) - 1), int(cmap[i - 1]["p"] / step) + 4 if i else 0
        near = max(lo, int(c["a"] / step) - 12)
        while q > near and br[q] < .1:
            q -= 1
        s, gap = q if br[q] >= .1 else None, 0
        while s is not None and q > lo and gap < 4:         # 잠깐 뗀 것은 이어진 것으로 본다
            q -= 1
            s, gap = (q, 0) if br[q] >= .05 else (s, gap + 1)
        d = None if s is None else round(c["p"] - s * step)
        out.append(d if d and d > 0 else None)
    return out


def let_go(th, s, lo):
    """s에서 lo까지 뒤로 가며, 스로틀을 다 밟고 있던 마지막 칸. 없으면 None"""
    return next((k for k in range(s, lo - 1, -1) if th[k] > .95), None)


def places(cs, tr, cmap, step=5):
    """탈출 속도(vex)와 풀스로틀(thr)을 지도의 정점에서 잰 같은 자리로 고친다(cs를 고친다): 정점 뒤 80m(구간이 짧으면 그 끝)의 속도, 정점에서 풀스로틀까지의 거리.
    랩마다의 가장 느린 곳에서 재면, 조금 늦게 돈 랩은 그만큼 뒤에서 재게 되어 같은 자리에서는 느린데도 빠르다고 나온다"""
    v, th, n = tr["v"], tr["th"], len(tr["v"])
    for c, m in zip(cs, cmap):
        x, ib, ip = min(m["b"], m["p"] + 80) / step, min(n - 1, int(m["b"] / step)), min(n - 1, int(m["p"] / step))
        lo, hi, k = max(math.ceil(m["a"] / step), ip - 12), min(ib, ip + 12), min(n - 2, int(x))
        if c and lo < hi and k >= 0:
            c["vex"] = round(v[k] + (v[k + 1] - v[k]) * min(1, x - k))
            q = min(range(lo, hi + 1), key=lambda q: v[q] + abs(q - ip) * step * .03)
            if m is not cmap[0] and q - math.ceil(m["a"] / step) < 3:      # 가장 느린 곳이 구간의 첫머리다: 앞 코너에서 나오며 밟은 스로틀을 이 코너의 것으로 세지 않는다
                q = max((z for z in range(q, hi + 1) if th[z] <= .5), default=q)
            while q > lo and th[q] > .9 and th[q - 1] > .9:      # 가장 느린 곳에서 이미 다 밟고 있었으면, 다 밟기 시작한 곳까지 뒤로 간다
                q -= 1
            c["thr"] = 0 if th[q] > .9 and q == lo else max(0, next((z for z in range(q, ib + 1) if th[z] > .9), ib) * step - round(m["p"]))


def braking(v, br, step=5):
    """브레이크를 끝까지 밟은 순간의 감속으로 구한 300→200km/h 제동 거리(m). 짧게만 끝까지 밟는 운전에도 맞게 고속 구간만 본다."""
    acc = []
    for i in range(1, len(v) - 1):
        if min(br[i - 1], br[i], br[i + 1]) >= .85 and 195 <= v[i] <= 310:
            a = ((v[i - 1] / 3.6) ** 2 - (v[i + 1] / 3.6) ** 2) / (4 * step)
            if a > 5:
                acc.append(a)
    if len(acc) < 6:
        return None
    acc.sort()
    k = len(acc) // 6                                  # 양 끝의 튀는 값은 뺀다
    acc = acc[k:len(acc) - k]
    return round(((300 / 3.6) ** 2 - (200 / 3.6) ** 2) / 2 / (sum(acc) / len(acc)), 1)


def summarize(s, cs, cmap):
    """랩 전체 수치."""
    r = dict(vmax=max(s["v"]), tf=round(sum(s["tf"]) / len(s["tf"]), 1), tr=round(sum(s["tr"]) / len(s["tr"]), 1))
    for k in ("spin", "lockF", "lockR", "cs_out", "cs_in"):
        r[k] = round(sum(c.get(k, 0) or 0 for c in cs if c), 3)
    r["lift"] = sum(c["lift"] for c in cs if c)
    return r


def aggregate(laps, cmap):
    """같은 셋업으로 달린 여러 랩을 코너별 중앙값으로 합친다. laps: [코너 목록]"""
    out = []
    for i, c in enumerate(cmap):
        rows = [L[i] for L in laps if i < len(L) and L[i]]
        if not rows:
            out.append(None)
            continue
        r = {}
        for k in rows[0].keys() | rows[-1].keys():
            v = [x[k] for x in rows if x.get(k) is not None]
            r[k] = (sum(v) / len(v) if k in ("ov_out", "cs_in", "cs_out", "spin", "lockF", "lockR", "lift") else median(v)) if v else None
        out.append(r)
    return out


def metrics(agg, cmap, sums, wear=None):
    """학습과 추천에 쓰는 대표 수치."""
    m = {}

    def mean(key, cls, pick=None):
        v = [a[key] for a, c in zip(agg, cmap) if a and a.get(key) is not None and c["c"] in cls]
        if not v:
            return None
        v.sort(reverse=True)
        top = v[:max(1, (len(v) + 1) // 2)] if pick == "top" else v      # 문제 코너 위주
        return sum(top) / len(top)

    for c in CLASSES:
        m["out_" + c] = mean("rs_out", (c,), "top")
    m["in_rear"] = mean("rs_in", CLASSES, "top")
    m["in_us"] = mean("us_in", CLASSES, "top")
    m["mid_us_slow"] = mean("us_mid", ("slow",), "top")
    m["mid_us_mid"] = mean("us_mid", ("mid",), "top")
    m["mid_us_fast"] = mean("us_mid", ("fast",), "top")
    for k in ("spin", "lockF", "lockR", "tf", "tr"):
        v = [x[k] for x in sums if x.get(k) is not None]
        m[k] = sum(v) / len(v) if v else None
    for k in ("vmax", "brk"):                          # 앞차 뒤에 붙은 랩 같은 튀는 값에 안 흔들리게 중앙값
        v = [x[k] for x in sums if x.get(k) is not None]
        m[k] = median(v) if v else None
    if m["vmax"]:
        m["top"] = -m["vmax"]                          # 다른 수치처럼 작을수록 좋게
    if wear:
        m["wearF"], m["wearR"] = wear
    return {k: round(v, 3) for k, v in m.items() if v is not None}
