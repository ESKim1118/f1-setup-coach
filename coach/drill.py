"""코칭: 저장된 랩의 5m 기록에서 코너마다 조작 수치를 뽑고, 빠른 통과와 보통 통과의 차이를 말로 만든다.

셋업이 달라도 같은 트랙의 깨끗한 랩을 모두 모아서 본다: 한 셋업으로 두세 랩씩만 달리면 셋업마다 따로는 운전을 볼 랩이 모자란다.
셋업을 권하지도 읽지도 않는다(셋업 때문일 수 있는 코너는 onesided와 flags로 가린다)."""
import math

STEP = 5
MIN = 5             # 이만큼의 통과가 있어야 말한다
MOST = 20           # 모으는 랩의 수(최근 것부터). 더 모으면 처음의 느린 랩이 보통 통과를 끌어내린다
# (수치, 빠른 통과와 이만큼 달라야 말한다, 단위)
TOL = dict(bk=10, pk=.08, rel=10, trail=10, vmin=3, on=10, full=15, coast=10, fix=1, vex=4, off_ap=1.0)


def med(a):
    a = sorted(a)
    n = len(a)
    return None if not n else a[n // 2] if n % 2 else (a[n // 2 - 1] + a[n // 2]) / 2


def mad(a):
    m = med(a)
    return None if m is None else 1.4826 * med([abs(x - m) for x in a])


def marks(tr, cm):
    """한 랩의 코너마다 조작 수치. tr: 저장된 5m 기록, cm: 코너 지도"""
    v, th, br, t = tr["v"], tr["th"], tr["br"], tr["t"]
    st = tr.get("st") if any(tr.get("st") or ()) else None      # 1.3 이전의 랩에는 핸들 기록이 없다
    n, out = len(v), []
    for i, c in enumerate(cm):
        ia, ib, ip = int(c["a"] / STEP), min(n - 1, int(c["b"] / STEP)), min(n - 1, int(c["p"] / STEP))
        lo, hi = max(ia, ip - 12), min(ib, ip + 12)
        if hi - lo < 2:
            out.append(None)
            continue
        im = min(range(lo, hi + 1), key=lambda q: v[q] + abs(q - ip) * STEP * .03)
        r = dict(vmin=round(v[im], 1), pmin=(im - ip) * STEP, thmin=round(min(th[lo:hi + 1]), 2))
        # 제동: 가장 느린 곳에서 뒤로 가며 찾는다(analyze.brake_points와 같은 규칙)
        q, back = min(im + 1, n - 1), int(cm[i - 1]["p"] / STEP) + 4 if i else 0
        near = max(back, ia - 12)
        while q > near and br[q] < .1:
            q -= 1
        s, gap = (q if br[q] >= .1 else None), 0
        e = q
        while s is not None and q > back and gap < 4:
            q -= 1
            s, gap = (q, 0) if br[q] >= .05 else (s, gap + 1)
        if s is not None and (ip - s) * STEP > 0:
            while e < n - 1 and br[e + 1] >= .05:
                e += 1
            z = br[s:e + 1]
            pk = max(z)
            last = max(k for k, x in enumerate(z) if x >= .8 * pk)
            r.update(bk=(ip - s) * STEP, pk=round(pk, 2), ramp=next(k for k, x in enumerate(z) if x >= .9 * pk) * STEP, rel=(len(z) - 1 - last) * STEP,
                     trail=sum(1 for k in range(s, e + 1) if abs(st[k]) > .1) * STEP if st else None, v0=round(v[s]), off=(e - ip) * STEP)
        else:
            e = None
            lift = next((k for k in range(im, max(ia, im - 40), -1) if th[k] > .95), None)      # 브레이크 없이 발만 뗀 코너
            r.update(bk=None, lift=(ip - lift) * STEP if lift is not None else None)
        on = next((k for k in range(im, ib + 1) if th[k] > .2), ib)
        full = next((k for k in range(im, ib + 1) if th[k] > .9), ib)
        r.update(on=(on - im) * STEP, full=(0 if th[im] > .9 else max(0, full - ip)) * STEP)      # 풀스로틀은 브레이크처럼 지도의 정점에서 잰다(다 밟은 채 지나는 코너는 0). 랩마다 가장 느린 곳이 달라도 같은 자리를 가리킨다
        r["coast"] = sum(1 for k in range((e if e is not None else im) + 1, on) if th[k] < .05 and br[k] < .05) * STEP
        # 핸들 고쳐 잡기: 돌리던 방향이 뚜렷하게(0.04 넘게) 되돌아간 횟수. 가장 느린 곳 앞뒤 80m
        if st:
            a0, b0, fix, d, ext = max(ia, im - 16), min(ib, im + 16), 0, 0, st[max(ia, im - 16)]
            for k in range(a0 + 1, b0 + 1):
                x = st[k]
                if d >= 0 and x > ext or d <= 0 and x < ext:
                    if d == 0:
                        d = 1 if x > ext else -1
                    ext = x
                elif abs(x - ext) > .04:
                    fix, d, ext = fix + 1, -d, x
            r["fix"] = max(0, fix - 1)                      # 들어가며 한 번, 풀며 한 번은 누구나 한다
        r["vex"] = round(v[min(ib, im + 16)], 1)
        ta = t[ia] + (t[min(n - 1, ia + 1)] - t[ia]) * (c["a"] / STEP - ia)
        tb = t[ib] + ((t[ib + 1] - t[ib]) * (c["b"] / STEP - ib) if ib + 1 < n else 0)
        r["tt"] = round(tb - ta)
        out.append(r)
    return out


def offsets(tr, ref):
    """기준 랩의 주행선에서 옆으로 벗어난 거리(m, +는 진행 방향의 오른쪽... 부호는 기준에 대해 일정). 5m마다"""
    x, z, rx, rz = tr["x"], tr["z"], ref["x"], ref["z"]
    n, out = min(len(x), len(rx)), []
    for i in range(n):
        a, b = max(0, i - 1), min(n - 1, i + 1)
        tx, tz = rx[b] - rx[a], rz[b] - rz[a]
        h = math.hypot(tx, tz) or 1.0
        best = None
        for j in range(max(0, i - 4), min(n, i + 5)):      # 같은 거리 칸이 조금 어긋나도 가장 가까운 자리에서 잰다
            dx, dz = x[j] - rx[i], z[j] - rz[i]
            along = (dx * tx + dz * tz) / h
            if best is None or abs(along) < best[0]:
                best = (abs(along), (dx * tz - dz * tx) / h)
        out.append(round(best[1], 2))
    return out


def delta(tr, ref):
    """기준 랩보다 늦은 시간(초)을 5m마다"""
    n = min(len(tr["t"]), len(ref["t"]))
    return [round((tr["t"][i] - ref["t"][i]) / 1000, 3) for i in range(n)]


# ---- 여러 랩을 모아 코너마다 무엇을 연습할지
SAY = 8             # 이만큼의 통과가 있어야 무엇을 바꿀지 말한다(MIN부터는 잃는 시간과 잃는 곳만)
WIN = 12            # 잃는 곳을 찾는 창: 60m
RHO, SIDE = .5, .75   # 통과가 적으면 상관이 우연히도 크게 나온다. tell()은 max(RHO, 1.8/√통과 수)를 넘어야 말한다(8번 0.64, 10번 0.57, 13번부터 0.5)
LOSS = (.05, .006)  # cause.LOSS와 같다
TELL = (            # (수치, 달라야 하는 크기, 종류, 클 때의 말, 작을 때의 말, 단위)   종류: c 조작, o 결과
    ("bk", 10, "c", "브레이크를 {d}m 일찍: 정점 {a}m 앞 → {b}m 앞", "브레이크를 {d}m 늦게: 정점 {a}m 앞 → {b}m 앞"),
    ("pk", .08, "c", "브레이크를 더 세게: 최대 {a}% → {b}%", "브레이크를 덜 세게: 최대 {a}% → {b}%"),
    ("rel", 10, "c", "브레이크를 더 천천히 떼기: {a}m → {b}m에 걸쳐", "브레이크를 더 빨리 떼기: {a}m → {b}m에 걸쳐"),
    ("trail", 10, "c", "브레이크를 밟은 채 더 깊이 돌기: {a}m → {b}m", "돌면서 밟는 브레이크 줄이기: {a}m → {b}m"),
    ("thmin", .08, "c", "스로틀을 덜 떼기: 가장 뗐을 때 {a}% → {b}%", "스로틀을 더 떼기: 가장 뗐을 때 {a}% → {b}%"),
    ("coast", 10, "c", "", "브레이크와 가속 사이에 발을 떼고 가는 거리 줄이기: {a}m → {b}m"),
    ("full", 15, "c", "풀스로틀을 {d}m 늦게: 정점 뒤 {a}m → {b}m", "풀스로틀을 {d}m 일찍: 정점 뒤 {a}m → {b}m"),
    ("fix", 1, "c", "", "핸들 고쳐 잡기 줄이기: {a}번 → {b}번"),
    ("vmin", 3, "o", "최저 속도 {d}km/h 높게: {a} → {b}km/h", "더 줄이고 돌기: 최저 속도 {a} → {b}km/h"),
    ("vex", 4, "o", "탈출 속도 {d}km/h 높게: {a} → {b}km/h", ""),
)


def rank(a):
    o, r, i = sorted(range(len(a)), key=lambda k: a[k]), [0.0] * len(a), 0
    while i < len(o):
        j = i
        while j + 1 < len(o) and a[o[j + 1]] == a[o[i]]:
            j += 1
        for k in range(i, j + 1):
            r[o[k]] = (i + j) / 2
        i = j + 1
    return r


def rho(a, b):
    """순위 상관(-1~1). 한쪽이 모두 같으면 0"""
    x, y = rank(a), rank(b)
    mx, my = sum(x) / len(x), sum(y) / len(y)
    d = (sum((p - mx) ** 2 for p in x) * sum((q - my) ** 2 for q in y)) ** .5
    return sum((p - mx) * (q - my) for p, q in zip(x, y)) / d if d else 0.0


def fast(L, i, t):
    """이 코너를 빨리 지난 통과 셋 중 하나(적어도 둘)와 나머지. 탈출 속도를 버린 통과는 빠른 쪽에 넣지 않는다(cause.best_pass와 같은 이유)"""
    vx = med([r["corners"][i]["vex"] for r in L])
    ok = sorted((r for r in L if r["corners"][i]["vex"] >= vx - 5), key=lambda r: t(r, i))
    F = ok[:max(2, -(-len(L) // 3))]
    return F, [r for r in L if r not in F]


def where(F, R, T, c):
    """보통 통과가 빠른 통과보다 가장 많이 늦어지는 60m. 정점에서의 거리(m), 거기서 잃는 시간, 속도·스로틀·브레이크의 차이"""
    n = min(len(T[r["id"]]["t"]) for r in F + R)
    ia, ib, ip = int(c["a"] / STEP), min(n - 1, int(c["b"] / STEP)), int(c["p"] / STEP)
    if ib - ia <= WIN:
        return None
    cum = lambda G, k: med([(T[r["id"]]["t"][k] - T[r["id"]]["t"][ia]) / 1000 for r in G])
    d = [cum(R, k) - cum(F, k) for k in range(ia, ib + 1)]
    j = max(range(len(d) - WIN), key=lambda k: d[k + WIN] - d[k])
    k0, k1 = ia + j, ia + j + WIN
    avg = lambda G, key: med([sum(T[r["id"]][key][k0:k1]) / WIN for r in G])
    vF, vR, bF, thF, thR = avg(F, "v"), avg(R, "v"), avg(F, "br"), avg(F, "th"), avg(R, "th")
    zone = "start" if c["a"] == 0 and k1 * STEP < 250 else "brake" if bF > .1 else "straight" if (k0 - ip) * STEP > 250 and thF > .97 and thR > .97 else "power" if thF > .5 else "turn"
    return dict(a=(k0 - ip) * STEP, b=(k1 - ip) * STEP, d=round(d[j + WIN] - d[j], 3), all=round(d[-1], 3), v=[round(vF), round(vR)], th=[round(thF, 2), round(thR, 2)], zone=zone,
                even=d[j + WIN] - d[j] < .4 * d[-1])


def tell(L, F, R, M, i, t):
    """빠른 통과와 보통 통과가 뚜렷하게 다른 수치. 조작을 결과(속도)보다 먼저, 둘까지"""
    out = []
    for k, tol, kind, more, less in TELL:
        G_ = F, R, L
        if k == "fix" and any(M[r["id"]][i].get(k) is None for r in L):      # 드문 신호로 받은 랩에서는 고쳐 잡은 횟수만 세지 못한다. 센 랩끼리 견준다
            G_ = [[r for r in G if M[r["id"]][i].get(k) is not None] for G in G_]
            if len(G_[2]) < SAY or min(map(len, G_)) < 2:
                continue
        a, b, v = ([M[r["id"]][i].get(k) for r in G] for G in G_)
        if None in v:
            continue
        mF, mR = med(a), med(b)
        mid, x = (mF + mR) / 2, rho(v, [t(r, i) for r in G_[2]])
        side = sum(1 for q in a if (q - mid) * (mF - mR) > 0) / len(a)
        text = more if mF > mR else less
        if abs(mF - mR) >= tol and abs(x) >= max(RHO, 1.8 / len(v) ** .5) and (x < 0) == (mF > mR) and side >= SIDE and text:
            f = (lambda q: round(q * 100)) if k in ("pk", "thmin") else (lambda q: 5 * round(q / 5)) if k in ("bk", "rel", "trail", "coast", "full") else round      # 거리는 표처럼 5m 단위로
            out.append(dict(k=k, kind=kind, frm=f(mR), to=f(mF), raw=[mR, mF], rho=round(x, 2), text=text.format(d=abs(f(mF) - f(mR)), a=f(mR), b=f(mF))))
    out.sort(key=lambda q: (q["kind"] != "c", -abs(q["rho"])))
    return out[:2]


def plan(L, T, M, cm, t, flags=None):
    """코칭 화면의 전부. L: 견줄 수 있는 깨끗한 랩(시간순), T: 랩 번호 → 5m 기록, M: 랩 번호 → marks, t(r, i): 코너 시간(초), flags: 코너 이름 → 지금 셋업의 셋업 문제들(그대로 setup에 싣는다. 있으면 순위에서 반만 센다)"""
    if not L:
        return dict(n=0, corners=[], top=[])
    best, C = min(L, key=lambda r: r["ms"]), []
    # 두 기록(ideal, goal)은 달린 그대로의 코너 시간으로 잇는다: 닳은 타이어의 몫을 뺀 시간(t)을 이으면 한 번도 달린 적 없는 기록이 된다
    for i, c in enumerate(cm):
        P = [r for r in L if i < len(r["corners"]) and r["corners"][i] and M.get(r["id"]) and M[r["id"]][i]]
        o = dict(n=c["n"], cls=c["c"], of=len(P), lose=None, say=len(P) >= SAY, setup=(flags or {}).get(c["n"]) or [])
        if len(P) >= MIN:
            F, R = fast(P, i, t)
            vx = med([r["corners"][i]["vex"] for r in P]) - 5
            braw = min(r["corners"][i]["tt"] for r in P if r["corners"][i]["vex"] >= vx) / 1000      # 달린 그대로의 가장 빠른 시간(fast()처럼 탈출 속도를 버린 통과는 뺀다)
            v, b = [t(r, i) for r in P], min(F, key=lambda r: t(r, i))
            m = med(v)
            ref = med([t(r, i) for r in F])             # 견주는 쪽은 빠른 통과들의 가운데 값(표의 '빠른 통과'). 가장 빠른 통과 하나와 견주면 랩이 늘수록 운 좋은 통과만큼 저절로 커진다
            o.update(lose=round(max(0.0, m - ref), 3), sd=round(mad(v), 3), left=round(t(best, i) - t(b, i), 3) if best in P else None, second=max(braw, sorted(r["corners"][i]["tt"] for r in P)[1] / 1000), braw=braw, bestt=t(b, i),
                     best_id=b["id"], fast=[r["id"] for r in F], big=m - ref >= max(LOSS[0], LOSS[1] * m), where=where(F, P, T, c),
                     tell=tell(P, F, R, M, i, t) if len(P) >= SAY else [], one=onesided(F, P), p=c["p"], a=c["a"], b=c["b"],
                     vals={k: [med([M[r["id"]][i][k] for r in G if M[r["id"]][i].get(k) is not None]) for G in (F, R)] for k in ("bk", "pk", "rel", "trail", "vmin", "full", "vex", "fix", "thmin")})
            q, w = o["vals"], o["where"]
            low = [med([min(T[r["id"]]["th"][int(c["a"] / STEP):int(c["p"] / STEP) + w["b"] // STEP + 1]) for r in G]) for G in (F, R)] if w else []      # 코너 구간의 처음부터 가장 많이 잃는 60m의 끝까지 가장 뗐을 때(정점 앞뒤 60m 밖에서 뗀 발도 본다)
            o["flat"] = q["bk"] == [None, None] and None not in q["thmin"] + low and min(q["thmin"] + low) >= .95      # 브레이크 없이 다 밟은 채 지나는 코너
        C.append(o)
    full = all(o["lose"] is not None for o in C)
    def ours(o):                                        # 운전으로 고칠 수 있는 차이인지: 직선에서 벌어진 것은 탈출 속도가 달랐을 때만, 출발선 바로 뒤는 빼고, 한 셋업에서만 빨랐던 것도 뺀다
        if not o.get("big") or o["one"] or o.get("flat"):      # 다 밟은 채 지나는 코너도 뺀다: 그 코너에서 운전으로 고칠 것이 없다
            return False
        z, v = (o["where"] or {}).get("zone"), o["vals"]["vex"]
        return z != "start" and (z != "straight" or None not in v and v[0] - v[1] >= 3)
    top = sorted((o for o in C if ours(o)), key=lambda o: -o["lose"] * (.5 if o["setup"] else 1))[:3]
    return dict(n=len(L), sets=len({r["skey"] for r in L}), best=best["ms"] / 1000, best_id=best["id"], median=med([r["ms"] / 1000 for r in L]),
                ideal=round(sum(o["braw"] for o in C), 3) if full else None, goal=round(sum(o["second"] for o in C), 3) if full else None,
                corners=C, top=[o["n"] for o in top])


def onesided(F, P):
    """빠른 통과가 거의 한 셋업에서만 나왔는지(전체의 60%가 안 되는 셋업이 빠른 통과의 80% 이상). 그러면 운전이 아니라 셋업 차이일 수 있다"""
    return any(sum(r["skey"] == s for r in F) >= .8 * len(F) and sum(r["skey"] == s for r in P) <= .6 * len(P) for s in {r["skey"] for r in F})


def check(p, r, M, cm, t):
    """방금 랩이 연습할 코너에서 어땠는지: 가장 빠른 통과보다 잃은 시간과, 말한 수치를 해냈는지"""
    out, m = [], M.get(r["id"])
    for i, o in enumerate(p["corners"]):
        if o["n"] in p["top"] and m and m[i] and i < len(r["corners"]) and r["corners"][i]:
            f = lambda k, v: round(v * 100) if k in ("pk", "thmin") else round(v)
            out.append(dict(n=o["n"], d=round(t(r, i) - o["bestt"], 3), was=o["lose"],
                            did=[dict(k=x["k"], v=f(x["k"], m[i][x["k"]]), ok=abs(m[i][x["k"]] - x["raw"][1]) <= abs(m[i][x["k"]] - x["raw"][0])) for x in o["tell"] if m[i].get(x["k"]) is not None]))
    return out
