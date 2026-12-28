"""앞으로의 길: 지금 추천을 따라 달린 결과가 계산대로 나오면 그다음에 무엇을 권할지 미리 본다.

추천 계산(Engine.advice)을 권한 셋업에서 한 번씩 더 부를 뿐이다. 고르는 규칙은 그대로이고, 아무것도 적거나 기억하지 않는다."""
from . import effect
from .advise import CLEAR, LABEL, UNIT, chance
from .const import KEYS
from .model import delta


def roadmap(e, track, car, p, setup, first, n=3):
    """달린 셋업 setup에서 받은 추천 first(advice()의 결과)부터 n단계까지(지금 추천 + 예상 n-1단계). e.lock을 쥔 채로 부른다.

    steps: 단계마다 n(번호), picks(바꿀 것: k, name, frm, to, part), lap(지금 셋업에서 그 단계까지 다 바꿨을 때의 랩타임: d, st 직선 몫, sd 오차. 계산할 수 없는 차면 None)
    end: 그 뒤. ok 더 권할 것이 없다, more n단계에서 멈췄다(더 있을 수 있다), driven 권한 셋업을 이미 달려서 그 랩으로 계산할 일이다,
         blind 지금 셋업을 달린 랩이 없다, 그 밖에는 추천의 상태(wait, calc, revert, good) 그대로
    total: 마지막 단계의 lap. rows: 거기까지 달라지는 미끄러짐(ahead()와 같은 기준: 0.05° 이상이고 뚜렷한 것, 좋아지는 것부터)

    다음 단계는 '달리기 전 예상'(advice()의 안 달린 셋업 계산)을 느낌 없이 부른 것이다(ghost). 따라가서 달렸을 때와 같게 세 가지를 붙든다:
    내가 고른 값(home)과 직접 낮춘 뒤 윙은 지금 셋업의 것, 이어받은 앞 셋업(line)은 지금 셋업, 지금 셋업에서 고른 느낌은 앞 셋업의 느낌(kept).
    home과 line은 예상하는 셋업의 것만, 계산하는 동안만 바꿔 끼운다. 4단계부터는 실제와 자주 어긋나서(14번 가운데 9번만 같았다) 3단계까지만 본다."""
    from .engine import skey, tidy                      # engine이 이 모듈을 쓰므로 부를 때 가져온다
    out = dict(steps=[], end=first["state"], total=None, rows=[])
    if first["state"] != "go":
        return out
    g0, est, _ = e.source((track, car, p, skey(setup)), setup)
    if est or not g0 or not g0["n"]:
        return dict(out, end="blind")
    E, home0, real_home, real_line = e.effect(g0), e.home(g0["key"], setup), e.home, e.line
    if not E:                                           # 계산 자료가 없는 차는 다음 단계를 미리 보지 않는다. 달리기 전 예상을 내지 않는 차다(설명서). 지금 셋업의 랩이 없을 때처럼 답한다
        return dict(out, end="blind")
    base = dict(setup, **{k: v[1] for k, v in (first.get("racek") or {}).items()})      # 퀄리 때만 쓰는 값이 차에 있으면 그 항목을 레이스 값으로 되돌린 셋업. 되돌리는 것은 이 길에서 바꾸는 것이 아니다
    done = delta(setup, base)
    step, end, nxt = first, "more", setup
    try:
        for i in range(n):
            nxt = tidy(step.get("raceTarget") or step["target"])      # 파크페르메는 레이스 값을 따라간다. 퀄리 때만 쓰는 값은 잇지 않는다
            out["steps"].append(dict(n=i + 1, picks=[dict(k=r["k"], name=r["name"], frm=r["frm"], to=r["to"], part=r.get("part")) for r in step["picks"]],
                                     lap=(dict(first["lap"]) if i == 0 and first.get("lap") else e.gap(E, done, delta(base, nxt))) if E else None))      # 첫 줄은 머리의 랩타임 그대로(같은 변경을 다시 재지 않는다)
            if i == n - 1:
                break
            gk = (track, car, p, skey(nxt))
            g = e.source(gk, nxt)[0]
            if g and g["n"]:                            # 이미 달린 셋업(다른 용도로 달렸거나 레이스 때 바꾸는 항목만 다른 것도)은 그 랩으로 계산된다. 예상으로 덮지 않는다
                end = "driven"
                break
            e.home = lambda k, s, gk=gk: home0 if tuple(k) == gk else real_home(k, s)
            e.line = lambda k, s, gk=gk: [(g0["key"], setup, s, ())] + real_line(g0["key"], setup) if tuple(k) == gk else real_line(k, s)
            step = e.advice(track, car, p, nxt, ghost=True)
            if step["state"] != "go":
                end = step["state"]
                break
    finally:                                            # 무슨 일이 있어도 원래 것으로 돌려놓는다
        e.__dict__.pop("home", None)
        e.__dict__.pop("line", None)
    out.update(end=end, total=out["steps"][-1]["lap"])
    if E:
        x = delta(base, nxt)
        d, s = E.move(done, x), E.sd(x)
        rows = [dict(name=LABEL[q], d=round(d[q], 2), unit=UNIT[q], good=d[q] < 0) for q in effect.WHERE if q in d and abs(d[q]) >= .05 and chance(abs(d[q]), s[q]) >= CLEAR]
        out["rows"] = sorted(rows, key=lambda r: (not r["good"], -abs(r["d"])))
    return out
