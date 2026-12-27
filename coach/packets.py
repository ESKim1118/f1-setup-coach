"""F1 26 시즌팩(UDP 형식 2026) 신호 해석. 공식 구조 문서 기준."""
import struct

CARS = 24
HDR = struct.Struct("<HBBBBBQfIIBB")
SIZE = {0: 1325, 1: 926, 2: 1399, 3: 45, 4: 1470, 5: 1233, 6: 1448, 7: 1445, 10: 1133, 13: 273, 14: 104, 16: 269}
_LAP = struct.Struct("<II")
_TEL = struct.Struct("<HfffBbH")
_EX = struct.Struct("<61f")
_ST = struct.Struct("<BBBBBfffHHBBHBBBb")
_SET = struct.Struct("<4B4f9B4fBf")
_TT = struct.Struct("<BHIIIIBBBBBB")


class Header:
    __slots__ = ("fmt", "game", "id", "uid", "t", "frame", "oframe", "me")

    def __init__(self, d):
        v = HDR.unpack_from(d)
        self.fmt, self.game, self.id, self.uid, self.t, self.frame, self.oframe, self.me = v[0], v[2:4], v[5], v[6], v[7], v[8], v[9], v[10]


def header(d):
    return Header(d) if len(d) >= 29 else None


def session(d):
    b = d[29:]
    wf = 19 + 21 * 5 + 3 + 64 * 8            # 날씨 예보 배열 뒤
    a = wf + 2 + 12 + 3                        # 보조장치 시작
    m = a + 9                                  # 게임 모드
    eq = m + 2 + 4 + 5 + 3
    out = dict(
        weather=b[0], ttemp=struct.unpack_from("<b", b, 1)[0], atemp=struct.unpack_from("<b", b, 2)[0],
        laps=b[3], length=struct.unpack_from("<H", b, 4)[0], stype=b[6], track=struct.unpack_from("<b", b, 7)[0],
        formula=b[8], paused=b[14], spectating=b[15], sc=b[19 + 105], net=b[19 + 106],
        gearbox=b[a + 2],                          # 1 수동, 2 수동 + 추천 기어, 3 자동
        mode=b[m], equal=b[eq], parc=b[eq + 15],
        assist=list(b[a:a + 9]), rules=list(b[eq:eq + 16]),      # 보조장치, 세션 규칙(이퀄, 연료, 손상 등)
    )
    s = eq + 25 + 12                           # 주말 구성 배열 뒤
    out["s2"], out["s3"] = struct.unpack_from("<2f", b, s)
    return out


def lap(d, car):
    o = 29 + 57 * car
    last, cur = _LAP.unpack_from(d, o)
    s1, m1, s2, m2 = struct.unpack_from("<HBHB", d, o + 8)
    return dict(last=last, cur=cur, s1=s1 + 60000 * m1, s2=s2 + 60000 * m2,
                ld=struct.unpack_from("<f", d, o + 20)[0], pos=d[o + 32], num=d[o + 33], pit=d[o + 34],
                sector=d[o + 36], invalid=d[o + 37], status=d[o + 44], result=d[o + 45])


def telemetry(d, car):
    o = 29 + 59 * car
    v, th, st, br, cl, g, rpm = _TEL.unpack_from(d, o)
    return dict(v=v, th=th, st=st, br=br, g=g, drs=d[o + 18], surf=tuple(d[o + 30:o + 34]), inner=tuple(d[o + 34:o + 38]),
                road=tuple(d[o + 55:o + 59]))


def status(d, car):
    o = 29 + 59 * car
    v = _ST.unpack_from(d, o)
    (now, _, got), (top, used) = struct.unpack_from("<fBf", d, o + 37), struct.unpack_from("<2f", d, o + 50)
    return dict(tc=v[0], abs=v[1], bb=v[3], fuel=v[5], fuel_laps=v[7], tyre=v[14], actual=v[13], age=v[15],
                bat=(now, used, got, top))                     # 배터리(J): 남은 양, 이 랩에 쓴 양, 이 랩에 채운 양, 채울 수 있는 양


def damage(d, car):
    o = 29 + 46 * car
    return dict(wear=struct.unpack_from("<4f", d, o), wing=max(d[o + 28], d[o + 29]), rwing=d[o + 30],
                hurt=list(d[o + 28:o + 34]))                   # 손상(%): 앞날개 왼쪽·오른쪽, 뒷날개, 바닥, 디퓨저, 옆면


def setup(d, car):
    o = 29 + 50 * car
    v = _SET.unpack_from(d, o)
    return dict(FW=v[0], RW=v[1], on=v[2], off=v[3], fc=round(v[4], 2), rc=round(v[5], 2), ft=round(v[6], 2),
                rt=round(v[7], 2), FS=v[8], RS=v[9], FA=v[10], RA=v[11], FRH=v[12], RRH=v[13], bp=v[14], BB=v[15],
                eb=v[16], RT=round((v[17] + v[18]) / 2, 1), FT=round((v[19] + v[20]) / 2, 1), fuel=round(v[22], 1))


def participant(d, car):
    o = 29 + 1 + 60 * car
    return dict(ai=d[o], team=struct.unpack_from("<H", d, o + 5)[0], my=d[o + 7])


def motion(d, car):
    """자리와 가속도 센서(g). gv는 평평한 길에서 0, 눌리는 곳에서 +"""
    o = 29 + 54 * car
    x, y, z = struct.unpack_from("<3f", d, o)
    gl, gg, gv = struct.unpack_from("<3h", d, o + 36)
    return dict(x=x, y=y, z=z, gl=gl / 1000, gg=gg / 1000, gv=gv / 1000)


def motion_ex(d):
    f = _EX.unpack_from(d, 29)
    return dict(sr=f[16:20], sa=f[20:24], yr=f[37], fz=f[43:47], fh=f[47], rh=f[48])


def wing(d, car):
    """액티브 윙이 지금 직선 모드인지. 바퀴 하중이 바뀌는 순간과 정확히 맞는다"""
    return d[29 + 10 * car] == 1


def time_trial(d):
    v = _TT.unpack_from(d, 29)
    return dict(team=v[1], equal=v[9])
