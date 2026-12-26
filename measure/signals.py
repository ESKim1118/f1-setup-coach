"""신호 녹화, 녹화 파일 읽기, 주행별로 나누기.

녹화 파일: (시각 8바이트, 길이 2바이트, 패킷) 이 이어진다. 내 차 부분만 남긴다."""
import glob
import json
import os
import socket
import struct
import time

import numpy as np

FORMAT = 2026
CARS = 24
HEAD = 29
SIZE = {0: 54, 2: 57, 5: 50, 6: 59, 7: 59, 16: 10}              # 차 한 대의 크기. 새 게임이면 공식 UDP 문서로 고친다
EX = ('spRL spRR spFL spFR svRL svRR svFL svFR saccRL saccRR saccFL saccFR wsRL wsRR wsFL wsFR srRL srRR srFL srFR aRL aRR aFL aFR '
      'FyRL FyRR FyFL FyFR FxRL FxRR FxFL FxFR hcg vx vy vz wx wy wz awx awy awz delta FzRL FzRR FzFL FzFR fh rh rollF rollR cyaw cpitch '
      'camRL camRR camFL camFR cgRL cgRR cgFL cgFR').split()
TE = 'v th st br g rpm btRL btRR btFL btFR tsRL tsRR tsFL tsFR tiRL tiRR tiFL tiFR prRL prRR prFL prFR sfRL sfRR sfFL sfFR drs'.split()
MO = 'x y z velx vely velz fwx fwy fwz rtx rty rtz gl gg gv'.split()
LA = 'ld lapn cur last inv pit dstat'.split()
SK = 'FW RW on off fc rc ft rt FS RS FA RA FRH RRH BP BB EB RL RR FL FR ballast fuel'.split()
WHEELS = ('RL', 'RR', 'FL', 'FR')
FIXED = dict(fc=-3.5, rc=-2.0, ft=0.0, rt=0.1, BP=100, EB=50)    # 시험하는 동안 바꾸지 않는 값


def record(path, port, stop, forward=()):
    """stop() 이 참이 될 때까지 녹화한다. forward: 그대로 넘겨줄 포트들(프로그램을 같이 켜 둘 때)"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 << 20)
    s.bind(("127.0.0.1", port))
    s.settimeout(.5)
    out, last, n = socket.socket(socket.AF_INET, socket.SOCK_DGRAM), time.time(), 0
    with open(path, "ab", buffering=1 << 18) as f:
        while not stop():
            try:
                b = s.recv(4096)
            except (socket.timeout, ConnectionResetError):
                f.flush()
                continue
            for p in forward:
                try:
                    out.sendto(b, ("127.0.0.1", p))
                except OSError:
                    pass
            if len(b) < HEAD:
                continue
            p = b[6]
            if p in SIZE:
                c = b[27]
                o = HEAD + SIZE[p] * c
                m = b[:27] + b"\0" + b[28:29] + b[o:o + SIZE[p]]
            elif p in (1, 13):
                m = b if p == 1 else b[:27] + b"\0" + b[28:]
            else:
                continue
            f.write(struct.pack("<dH", time.time(), len(m)) + m)
            n += 1
            if time.time() - last > .2:
                f.flush()
                last = time.time()
    return n


def packets(path, start=0):
    with open(path, "rb") as f:
        f.seek(start)
        b = f.read()
    i = 0
    while i + 10 <= len(b):
        t, n = struct.unpack_from("<dH", b, i)
        if i + 10 + n > len(b):
            break
        yield t, b[i + 10:i + 10 + n]
        i += 10 + n


def table(path, start=0):
    """(프레임 표, [(시각, 셋업)], [(시각, (세션, 트랙, 세션 종류))])"""
    rows, order, sets, ses, wing = {}, [], [], [], -1             # wing: 아직 모르면 -1. 그런 프레임은 쓰지 않는다
    for t, d in packets(path, start):
        if len(d) < HEAD:
            continue
        p, c = d[6], d[27]
        if p == 16:
            wing = int(d[HEAD + SIZE[16] * c] == 1)              # 액티브 윙이 실제로 열렸는지
        elif p == 5:
            s = tuple(round(float(x), 2) for x in struct.unpack_from("<4B4f9B4fBf", d, HEAD + SIZE[5] * c))
            if s[0] + s[8] > 0 and (not sets or sets[-1][1] != s):
                sets.append((t, s))
        elif p == 1:
            k = (d[7:15].hex(), struct.unpack_from("<b", d, 36)[0], d[35])
            if not ses or ses[-1][1] != k:
                ses.append((t, k))
        elif p in (0, 2, 6, 7, 13):
            fr = struct.unpack_from("<I", d, 19)[0]
            k = (d[7:15], fr)
            r = rows.get(k)
            if r is None:
                r = rows[k] = dict(w=t, t=struct.unpack_from("<f", d, 15)[0], fr=fr, ses=len(ses), wing=wing)
                order.append(k)
            o = HEAD + SIZE.get(p, 0) * c
            if p == 13:
                r["ex"] = struct.unpack_from("<61f", d, HEAD)
            elif p == 6:
                a = struct.unpack_from("<HfffBbH", d, o)
                r["te"] = (a[0], a[1], a[2], a[3], a[5], a[6]) + struct.unpack_from("<4H", d, o + 22) + tuple(d[o + 30:o + 38]) + \
                    struct.unpack_from("<4f", d, o + 39) + tuple(d[o + 55:o + 59]) + (d[o + 18],)
            elif p == 0:
                f = struct.unpack_from("<6f6h", d, o)
                r["mo"] = f[:6] + tuple(q / 32767 for q in f[6:12]) + tuple(q / 1000 for q in struct.unpack_from("<3h", d, o + 36))
            elif p == 2:
                last, cur = struct.unpack_from("<II", d, o)
                r["la"] = (struct.unpack_from("<f", d, o + 20)[0], d[o + 33], cur, last, d[o + 37], d[o + 34], d[o + 44])
    L = [rows[k] for k in order if all(q in rows[k] for q in ("ex", "te", "mo", "la"))]
    T = {}
    if L:
        for n in ("w", "t", "fr", "ses", "wing"):
            T[n] = np.array([r[n] for r in L], float)
        for key, names in (("ex", EX), ("te", TE), ("mo", MO), ("la", LA)):
            A = np.array([r[key] for r in L], float)
            for i, n in enumerate(names[:A.shape[1]]):
                T[n] = A[:, i]
    return T, sets, ses


START = 6.5                                                   # 타임 트라이얼은 플라잉 랩을 시작하고 5.2초 동안 기본 셋업으로 달린다. 그 뒤 차가 가라앉을 때까지 버린다


def split(path, least=1500, start=START):
    """한 번에 이어서 달린 것마다 (트랙, 셋업, 프레임 표). 셋업은 그 주행 가운데의 값"""
    T, sets, ses = table(path)
    out = []
    if not T:
        return out
    ld, w = T["ld"], T["w"]
    cut = [0] + [k for k in range(1, len(ld)) if abs(ld[k] - ld[k - 1]) > 300 or w[k] - w[k - 1] > 3 or T["ses"][k] != T["ses"][k - 1]] + [len(ld)]
    for a, b in zip(cut, cut[1:]):
        m = np.arange(a, b)
        m = m[(T["v"][m] > 5) & (T["t"][m] > T["t"][a] + start)]
        if len(m) < least or np.ptp(ld[m]) < 1500:
            continue
        mid = w[m[len(m) // 2]]
        s = next((x for t, x in reversed(sets) if t <= mid), None)
        k = next((x for t, x in reversed(ses) if t <= mid), None)
        if s and k:
            s = dict(zip(SK, s))
            s["FT"], s["RT"] = s["FL"], s["RL"]
            out.append((k[1], s, {n: v[m] for n, v in T.items()}))
    return out


def save(runs, folder):
    os.makedirs(folder, exist_ok=True)
    for i, (track, s, q) in enumerate(runs):
        np.savez_compressed(os.path.join(folder, f"{i:03d}.npz"), info=np.array(json.dumps(dict(track=track, setup=s))), **q)


def load(folder, track=None):
    """저장한 주행들 [(셋업, 프레임 표)]"""
    out = []
    for f in sorted(glob.glob(os.path.join(folder, "[0-9]*.npz"))):
        z = np.load(f)
        i = json.loads(str(z["info"]))
        if track is None or i["track"] == track:
            out.append((i["setup"], {k: z[k] for k in z.files if k != "info"}))
    return out


def good(q, pad=40):
    """아스팔트 위에서 제대로 달린 프레임. 노면 밖으로 나갔다 온 직후는 뺀다"""
    ok = (q["v"] > 25) & (q["pit"] == 0) & (q["wing"] >= 0)
    for w in WHEELS:
        ok &= (q["sf" + w] <= 1) & (q["Fz" + w] > 30)
    g = ~(np.convolve((~ok).astype(float), np.ones(2 * pad + 1), "same") > 0)
    for w in WHEELS:
        g &= q["sf" + w] == 0
    return g


def settle(mo, n=25):
    """날개가 움직이는 동안(바뀐 뒤 n프레임)은 뺀다"""
    e = np.zeros(len(mo))
    for k in np.where(np.diff(mo) != 0)[0]:
        e[max(0, k - 3):k + n] = 1
    return e == 0


def smooth(x, n=9):
    return np.convolve(np.pad(x, (n // 2, n // 2), "edge"), np.ones(n) / n, "valid")
