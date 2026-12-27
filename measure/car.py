"""게임에서 차의 숫자를 재는 도구. 쓰는 순서는 같은 폴더의 README.md 에 있다.

python car.py plan [개수]                         달릴 셋업 목록을 만든다(plan.json)
python car.py record <녹화> [포트] [넘길 포트]      신호를 녹화한다. 끝낼 때는 stop 이라는 파일을 만든다
python car.py last <녹화> [계획 번호]               마지막 주행을 확인한다
python car.py fit <녹화> <결과.json> [coach.db]     차의 숫자를 구한다. coach.db: 내 랩으로 오차까지 잰다
python car.py test <녹화> <숫자.json> [트랙 번호]    계산이 실제와 맞는지 본다. 재지 않은 트랙의 주행이면 더 좋다
python car.py road <녹화> <roads.json>             트랙의 오르내림과 직선 모드 구간을 더한다"""
import json
import os
import random
import sqlite3
import sys
import zlib
from concurrent.futures import ProcessPoolExecutor

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import fit  # noqa: E402
import signals as sg  # noqa: E402
from coach import analyze as A, effect, physics  # noqa: E402
from coach.const import KEYS  # noqa: E402

# ---- 달릴 셋업. 가운데 셋업 하나와, 항목마다 시험할 값
CENTER = dict(FW=45, RW=15, on=100, off=60, FS=35, RS=30, FA=5, RA=8, FRH=21, RRH=44, BB=57, FT=28, RT=22)
LEVELS = dict(FW=[36, 43, 50, 50], RW=[0, 8, 16, 24, 33], on=[60, 80, 100, 100], off=[20, 45, 70, 100], FS=[20, 31, 41, 41], RS=[8, 15, 28, 41],
              FA=[1, 5, 10, 17], RA=[2, 8, 14, 21], FRH=[18, 20, 23, 27], RRH=[40, 43, 47, 53], BB=[54, 57, 60, 64], FT=[25, 27.5, 29.5], RT=[20.5, 22.5, 25])


def plan(n=36, seed=7):
    """적은 주행으로 항목마다의 효과가 가장 잘 갈라지는 셋업들. 한 번에 8개 이하만 바꾼다"""
    def z(s, k):
        a, b = min(LEVELS[k]), max(LEVELS[k])
        return 2 * (s[k] - a) / (b - a) - 1

    def feat(s):
        x = [1.0]
        for k in LEVELS:
            x.append(z(s, k))
            if k in ("RW", "FRH", "RRH", "RA", "FA", "RS"):
                x.append(z(s, k) ** 2 - .5)
        return np.array(x + [z(s, a) * z(s, b) for a, b in (("FRH", "RRH"), ("RW", "RRH"), ("FW", "FRH"), ("RA", "RS"), ("FA", "FS"))])
    rnd, f = random.Random(seed), feat(CENTER)
    X, out = np.outer(f, f) + np.eye(len(f)) * .05, [dict(CENTER)]
    for _ in range(n):
        c = []
        for _ in range(400):
            s = dict(out[-1])
            for k in rnd.sample(list(LEVELS), 8):
                s[k] = rnd.choice(LEVELS[k])
            f = feat(s)
            c.append((f @ np.linalg.solve(X, f), json.dumps(s)))
        out.append(json.loads(max(c)[1]))
        f = feat(out[-1])
        X += np.outer(f, f)
    return out + [dict(CENTER)]                               # 처음과 끝에 같은 셋업: 되풀이했을 때의 차이를 본다


def last(path, want=None):
    """마지막 주행이 쓸 만한지: 셋업, 거리, 노면 밖으로 나간 비율"""
    R = sg.split(path)
    if not R:
        return "주행이 없습니다."
    track, s, q = R[-1]
    bad = {k: (v, s[k]) for k, v in {**sg.FIXED, **(want or {})}.items() if abs(v - s[k]) > .06}
    off = np.mean(np.max([q["sf" + w] for w in sg.WHEELS], 0) > 1)
    return dict(track=track, runs=len(R), setup={k: s[k] for k in CENTER}, wrong=bad, metres=int(np.ptp(q["ld"])), frames=len(q["ld"]), off=round(float(off), 2),
                hz=round(1 / np.median(np.diff(q["w"]))), ok=bool(not bad and np.ptp(q["ld"]) > 2500 and off < .3))


# ---- 숫자와 그 오차
def laps(db, n=8):
    """내 랩 가운데 셋업마다 가장 빠른 것(오차를 재는 데 쓴다)"""
    c = sqlite3.connect(db)
    cm, roads, out = {t: json.loads(x) for t, x in c.execute("select track,corners from trackmap")}, {}, {}
    try:
        roads = {t: json.loads(zlib.decompress(x)) for t, x in c.execute("select track,body from road")}
    except sqlite3.OperationalError:
        pass
    for t, sk, st, tb, fuel in c.execute("select track,skey,setup,trace,fuel0 from laps where hidden=0 and clean=1 and trace is not null order by ms desc"):
        out[t, sk] = t, json.loads(st), json.loads(zlib.decompress(tb)), fuel
    return [(g, cm[t], s, fuel, roads.get(t)) for t, s, g, fuel in list(out.values())[-n:]]


def _again(a):
    """주행을 다시 뽑아(복원 추출) 숫자를 만들고, 내 랩에서 항목마다의 효과를 구한다"""
    folder, seed, db = a
    R, rnd = sg.load(folder), random.Random(seed)
    P = fit.car(R if seed < 1 else [R[rnd.randrange(len(R))] for _ in R])
    P["lap"], P["seen"] = LAP, SEEN
    if seed > 0:
        P["fade"] = max(0.0, rnd.gauss(P["fade"], FADE))
    c, L = physics.Car(P), laps(db) if db else []
    if seed < 0:                                              # 앞 그립이 랩타임에 나타나는 몫(front)이 오차만큼 다를 때
        c.front += LAP["front"][1]
    return P, [effect.compute(c, *x[:4], x[4]) for x in L]


# 주행으로는 잴 수 없는 랩타임 몫 [값, 오차]: 앞 그립이 랩타임에 나타나는 비율과, 항목 한 칸에 더할 초(README 의 5번). 뒤의 둘은 확인한 값의 범위
LAP = dict(front=[.2, .1], RRH=[-.018, .008, 0, 46])
FADE = .2                                                     # fit.py 의 BASE['fade'] 의 오차
# 계산한 미끄럼각 변화 가운데 실제로 나타나는 몫(탈출 뒤, 진입 뒤, 진입 앞, 중간 앞). test 가 보여 주는 기울기를 트랙 셋과 사람의 랩에서 함께 본 값
SEEN = [.9, 1., .75, .75]


def measure(path, db=None, again=20):
    folder = path + ".runs"
    R = sg.split(path)
    track = max({t for t, _, _ in R}, key=[t for t, _, _ in R].count)
    for f in os.listdir(folder) if os.path.isdir(folder) else []:
        os.remove(os.path.join(folder, f))
    sg.save([r for r in R if r[0] == track], folder)
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) // 2)) as ex:
        out = list(ex.map(_again, [(folder, q, db) for q in range(-1 if db else 0, again if db else 1)]))
    side = out.pop(0)[1] if db else None
    P, ref = out[0]
    if db:
        P["err"] = {}
        ok = [i for i in range(len(ref)) if all(e[i] for _, e in out)]
        for k in effect.SPAN:
            v = []
            for i in ok:
                a = np.array([[np.nan if x is None else x for x in e[i]["eff"][k][0]] for _, e in out[1:]], float).std(0, ddof=1)
                v.append([np.sqrt(np.nanmean(a[:-4].reshape(-1, effect.W)[:, q] ** 2)) for q in range(4)] + list(a[-4:]))
            e, t = np.sqrt(np.nanmean(np.array(v) ** 2, 0)), [side[i]["eff"][k][0][-4] - ref[i]["eff"][k][0][-4] for i in ok]
            e[4] = np.sqrt(e[4] ** 2 + np.mean(np.square(t)) + LAP.get(k, (0, 0))[1] ** 2)
            P["err"][k] = [float("%.3g" % x) for x in e]
    return P, len([r for r in R if r[0] == track])


def tidy(x):
    return [tidy(y) for y in x] if isinstance(x, list) else {k: tidy(v) for k, v in x.items()} if isinstance(x, dict) else float("%.6g" % x) if isinstance(x, float) else x


# ---- 계산이 맞는지
SLIP = effect.SLIP


def trace(s, q, off):
    """프로그램이 받는 것과 같은 신호로 바꾼다. off: 출발한 자리"""
    ld = np.maximum.accumulate(q["ld"])
    k = np.r_[True, np.diff(ld) > .05] & (q["v"] > 25) & (ld >= off)
    a, D = lambda n: q[n][k], 180 / np.pi
    sig = dict(d=ld[k] - off, t=(a("t") - a("t")[0]) * 1000, v=a("v"), th=a("th"), br=a("br"), st=a("st"), sf=D * (a("aFL") + a("aFR")) / 2, sr=D * (a("aRL") + a("aRR")) / 2,
               yr=a("wy"), x=a("x"), z=a("z"), y=a("y"), gl=a("gl"), gg=a("gg"), gv=a("gv"), lf=a("FzFL") + a("FzFR"), lr=a("FzRL") + a("FzRR"), fh=a("fh") * 1000, rh=a("rh") * 1000, sm=np.maximum(a("wing"), 0),
               wr=np.where(a("br") < .05, np.maximum(a("srRL"), a("srRR")), np.minimum(a("srRL"), a("srRR"))), wf=np.minimum(a("srFL"), a("srFR")))
    w = np.max([a("sf" + w) for w in sg.WHEELS], 0)
    return {n: v.tolist() for n, v in sig.items()}, (w == 4) | (w == 7)


def test(R, P):
    """재지 않은 주행을 맞혀 본다. 풀밭을 밟은 직후와 한계를 넘어 미끄러진 곳(9도 넘게)은 뺀다"""
    R = [(s, q) for s, q in R if (q["wing"] < 0).mean() < .02]          # 윙 상태를 모르는 주행은 뺀다
    car, off = physics.Car(P), max(q["ld"].min() for _, q in R) + 5
    end, X, cm = int(min(q["ld"].max() for _, q in R) - off) - 10, [], None
    clean = []                                                # 주행마다, 노면 위에서 한계 안으로 돈 자리
    for s, q in R:
        sig, dirt = trace(s, q, off)
        g, d = A.grid(sig, min(int(sig["d"][-1]), end + 400)), np.array(sig["d"])
        cm = cm or A.corner_map(g, end, None)
        r = physics.Ride(car, g, s, s["fuel"])
        near = lambda a, b: bool(dirt[(d > a - 150) & (d < b + 10)].any())
        T = r.turn = [i for i in r.turn if not near(i * 5, i * 5) and max(abs(g["sf"][i]), abs(g["sr"][i])) < 9]
        r.fit().ready()
        keep, load = (r.qF, r.qR, r.hF, r.hR), {}
        r.qF, r.qR, r.hF, r.hR = 1., 1., 0., 0.               # 이 랩에 맞추지 않은 값으로 하중과 차고를 본다
        o, h, k = car.run(r.S, r, loads=True), car.run(r.S, r, slip=False), [i for i in range(r.n) if g["v"][i] > 120 and min(g["lf"][i], g["lr"][i]) > 500]
        r.qF, r.qR, r.hF, r.hR = keep
        for n, a, b in (("앞 하중 %", o[0], "lf"), ("뒤 하중 %", o[1], "lr")):
            e = [100 * (a[i] / g[b][i] - 1) for i in k]
            load[n] = np.mean(e), np.std(e)
        for n, a, b in (("앞 차고 mm", h[5], "fh"), ("뒤 차고 mm", h[6], "rh")):
            e = [max(a[i], 0) - g[b][i] for i in k]
            load[n] = np.mean(e), np.std(e)
        slip = {}
        for n, j, b in (("앞", 3, "sf"), ("뒤", 4, "sr")):
            x, y = np.array([r.base[j][i] for i in T]), np.array([abs(g[b][i]) for i in T])
            slip[n] = np.corrcoef(x, y)[0, 1], np.std(x - y)
        pt, cs = A.parts(dict(g, d=[i * 5. for i in range(r.n)]), cm), A.corners(sig, cm)
        for i, p in enumerate(A.parts(sig, cm)):
            z = p and p["E"] + p["M"] + p["X"]
            if not z or not pt[i] or not cs[i] or near(d[min(z)], d[max(z)]) or max(max(abs(sig["sf"][j]), abs(sig["sr"][j])) for j in z) > 9:
                cs[i] = None
        X.append((s, r, pt, cs, load, slip))
        clean.append(set(T))
    pairs, spots = [], []
    for a, (sa, ra, pa, ca, _, _) in enumerate(X):
        wa, k = car.run(ra.S, ra), (ra.kF, ra.kR, ra.qF, ra.qR, ra.hF, ra.hR)
        for b, (sb, rb, pb, cb, _, _) in enumerate(X):
            if a == b:
                continue
            keep, n = (rb.kF, rb.kR, rb.qF, rb.qR, rb.hF, rb.hR, rb.oF, rb.oR), rb.n
            rb.kF, rb.kR, rb.qF, rb.qR, rb.hF, rb.hR = k
            rb.oF, rb.oR = (ra.oF + [0.] * n)[:n], (ra.oR + [0.] * n)[:n]
            wb = car.run(rb.S, rb)
            rb.kF, rb.kR, rb.qF, rb.qR, rb.hF, rb.hR, rb.oF, rb.oR = keep
            same = all(abs(sa[q] - sb[q]) < .06 for q in KEYS)
            both, va, vb = clean[a] & clean[b], ra.g["v"], rb.g["v"]
            for i in range(0, min(ra.n, rb.n) - 9, 10):       # 50m 마다의 평균
                at = [j for j in range(i, i + 10) if j in both and abs(va[j] - vb[j]) < 8]
                if len(at) >= 4:
                    spots += [(same, n, np.mean([abs(rb.g[m][j]) - abs(ra.g[m][j]) for j in at]), np.mean([wb[u][j] - wa[u][j] for j in at])) for n, m, u in ((0, "sf", 3), (1, "sr", 4))]
            for i in range(len(cm)):
                if not ca[i] or not cb[i] or abs(ca[i]["vmin"] - cb[i]["vmin"]) > 8:
                    continue
                u, v = A.slip(wa[3], wa[4], pa[i]), A.slip(wb[3], wb[4], pb[i])
                pairs += [(same, SLIP.index(q), cb[i][q] - ca[i][q], v[q] - u[q], a, b, i)
                          for q in SLIP if None not in (ca[i].get(q), cb[i].get(q), u.get(q), v.get(q))]
    return X, np.array(pairs, float), np.array(spots, float)


def report(X, pairs, spots):
    for i, (s, r, _, _, load, slip) in enumerate(X):
        print(i, "그립 %.3f %.3f 다운포스 %.3f %.3f |" % (r.kF, r.kR, r.qF, r.qR), " ".join("%s %+.1f±%.1f" % (k, *v) for k, v in load.items()),
              "| 미끄럼각", " ".join("%s 상관 %.2f 오차 %.2f도" % (k, *v) for k, v in slip.items()))
    for what, Z, names in (("코너마다", pairs, ("탈출 뒤", "진입 뒤", "진입 앞", "중간 앞")), ("50m마다", spots, ("앞", "뒤"))):
        if not len(Z):
            continue
        same = Z[:, 0] == 1
        print(what + ("" if not same.any() else ". 같은 셋업끼리의 차이 %.2f도 (%d)" % (Z[same, 2].std(), same.sum())))
        for n, m in [("셋업을 바꿨을 때", ~same)] + [("  " + n, ~same & (Z[:, 1] == j)) for j, n in enumerate(names)]:
            y, x = Z[m, 2], Z[m, 3]
            if len(y) > 6:
                big = abs(y) > .25
                print("%s: 상관 %.2f 기울기 %.2f 오차 %.2f도(그대로라고 볼 때 %.2f) 방향이 맞은 비율 %.0f%% (%d)" % (
                    n, np.corrcoef(x, y)[0, 1], x @ y / (x @ x), np.sqrt(np.mean((x - y) ** 2)), np.sqrt(np.mean(y ** 2)), 100 * np.mean((x * y > 0)[big]) if big.any() else 0, len(y)))


def road(R, length):
    """5m 간격의 세로 곡률, 경사, 직선 모드 구간. 달리지 않은 곳은 앞뒤를 잇는다"""
    n = length // 5 + 1
    S, W, Z, N, H, K = np.zeros((6, n))
    for _, q in R:
        ld, v = q["ld"] % length, np.hypot(q["vx"], q["vz"])
        ok, i = (v > 25) & (np.max([q["sf" + w] for w in sg.WHEELS], 0) <= 1), np.rint(ld / 5).astype(int) % n
        np.add.at(S, i[ok], (q["gv"] * 9.81 / v)[ok])
        np.add.at(W, i[ok], v[ok])
        np.add.at(H, i[ok], q["y"][ok])
        np.add.at(K, i[ok], 1)
        i = np.round(ld / 5).astype(int) % n
        np.add.at(Z, i, np.maximum(q["wing"], 0))
        np.add.at(N, i, 1)
    have = np.where(K > 0)[0]
    fill = lambda a, b: np.interp(np.arange(n), have, (a[have] / b[have]), period=n).tolist()
    return dict(n=1, kv=[round(x, 6) for x in physics._mean(fill(S, W), 1)], up=[round(x, 6) for x in physics.climb(fill(H, K), 5.)],
                sm=[round(float(x), 2) for x in Z / np.maximum(N, 1)])


def main(a):
    if not a or a[0] not in ("plan", "record", "last", "fit", "test", "road"):
        return print(__doc__)
    do, a = a[0], a[1:]
    if do == "plan":
        L = plan(int(a[0]) if a else 36)
        with open("plan.json", "w") as f:
            json.dump(L, f)
        for i, s in enumerate(L):
            print(i, " ".join(f"{k}{v:g}" for k, v in s.items()))
        print("바꾸지 않는 값:", " ".join(f"{k}{v:g}" for k, v in sg.FIXED.items()))
    elif do == "record":
        if os.path.exists("stop"):
            os.remove("stop")
        print("녹화 중입니다. stop 파일을 만들면 끝납니다.", flush=True)
        print(sg.record(a[0], int(a[1]) if len(a) > 1 else 20777, lambda: os.path.exists("stop"), [int(x) for x in a[2:]]), "개를 받았습니다.")
    elif do == "last":
        want = json.load(open("plan.json"))[int(a[1])] if len(a) > 1 else None
        print(json.dumps(last(a[0], want), ensure_ascii=False))
    elif do == "fit":
        P, n = measure(a[0], a[2] if len(a) > 2 else None)
        old = json.load(open(a[1], encoding="utf-8")) if os.path.exists(a[1]) else {}
        P.update({k: old[k] for k in ("level", "usual") if k in old})        # 손으로 정하는 값은 그대로 둔다
        with open(a[1], "w", encoding="utf-8", newline="\n") as f:
            json.dump(tidy(P), f, ensure_ascii=False, separators=(",", ":"))
        print(f"주행 {n}개로 {a[1]} 을 만들었습니다.")
    elif do == "test":
        R = sg.split(a[0])
        for t in [int(a[2])] if len(a) > 2 else sorted({t for t, _, _ in R}):
            print(f"트랙 {t}")
            report(*test([(s, q) for u, s, q in R if u == t], json.load(open(a[1], encoding="utf-8"))))
    elif do == "road":
        R = sg.split(a[0], start=0)                           # 노면은 셋업과 상관없어서 처음 부분도 쓴다
        J = json.load(open(a[1])) if os.path.exists(a[1]) else {}
        size = {}
        for _, d in sg.packets(a[0]):
            if d[6] == 1:
                size[int.from_bytes(d[36:37], "little", signed=True)] = int.from_bytes(d[33:35], "little")
        for t in {t for t, _, _ in R}:
            J[str(t)] = road([(s, q) for u, s, q in R if u == t], size[t])
        with open(a[1], "w") as f:
            json.dump(J, f, separators=(",", ":"))
        print("트랙", sorted(J))


if __name__ == "__main__":
    main(sys.argv[1:])
