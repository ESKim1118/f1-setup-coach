"""화면에만 쓰는 계산: 추천 항목의 효과 그림, 퀄리 뒤에도 바꿀 수 있는 항목의 표, 어떤 주행으로 계산했는지.

추천을 고르는 데는 쓰지 않는다. 받은 것을 고치지 않고, 아무것도 적어 두지 않는다."""
from .const import KEYS, STEP

REAR = ("out_slow", "out_mid", "out_fast", "in_rear")              # 뒤가 흐르는 수치(°)
FRONT = ("in_us", "mid_us_slow", "mid_us_mid", "mid_us_fast")      # 앞이 밀리는 수치(°)
GRID = ("in_rear", "out_slow", "out_mid", "out_fast", *FRONT)      # 그림의 여덟 칸. 최고 속도는 넣지 않는다: 추천 글의 "최고 속도"와 부호가 반대다


def fx(E, rows):
    """추천 항목마다, 그 항목만 바꿨을 때 대표 수치 여덟 개(°)의 변화 {항목 + part: {수치: 변화}}. 화면의 작은 그림에만 쓴다(추천을 고르는 데는 쓰지 않는다).
    항목마다 지금 셋업에서 따로 계산하므로 두 줄을 더해도 '모두 바꾸면'과 꼭 같지는 않다"""
    out = {}
    for r in rows:
        try:
            n = round((float(r["to"]) - float(r["frm"])) / STEP[r["k"]])
        except (KeyError, TypeError, ValueError):
            continue
        if n:
            d = E.delta([float(n * (k == r["k"])) for k in KEYS])
            out[r["k"] + (r.get("part") or "")] = {q: round(d[q], 2) + 0.0 for q in GRID if q in d}      # + 0.0: −0.0을 0.0으로
    return out


def trim(E, done, cur, lo, hi, keys, moves, step):
    """항목(keys)마다, 그 항목만 바꿀 때 한 랩이 가장 빨라지는 변경 [dict(k, n 칸, lap 랩타임 변화, sd 그 오차, rear 뒤 흐름의 합, front 앞 밀림의 합)].

    done: E를 계산한 셋업에서 cur까지 이미 바꾼 칸. lo, hi: 항목마다 넘지 않을 값. 갈 수 있는 칸이 없는 항목은 줄이 없다.
    추천이 아니라 계산만 보여 주는 표다: 오차보다 작은 변경도 그대로 준다"""
    out = []
    for k in keys:
        best = None
        for n in moves[k]:
            if lo[k] <= cur[k] + n * step[k] <= hi[k]:
                x = [float(n * (q == k)) for q in KEYS]
                d = E.move(done, x)
                if best is None or d["lap"] < best[1]["lap"]:
                    best = n, d, x
        if best:
            n, d, x = best
            out.append(dict(k=k, n=n, lap=round(d["lap"], 3) + 0.0, sd=round(E.sd(x)["lap"], 3), rear=round(sum(d.get(q, 0.0) for q in REAR), 3) + 0.0,
                            front=round(sum(d.get(q, 0.0) for q in FRONT), 3) + 0.0))
    return out


def basis(rows):
    """계산에 쓴 랩들이 어떤 주행이었는지: 랩 수(n), 출발할 때의 연료(fuel, kg)와 타이어 나이(age, 랩)의 [가장 작은 값, 가장 큰 값]. 적혀 있지 않으면 None"""
    def span(q):
        v = [r[q] for r in rows if r.get(q) is not None]
        return [int(min(v) + .5), int(max(v) + .5)] if v else None
    return dict(n=len(rows), fuel=span("fuel0"), age=span("age"))
