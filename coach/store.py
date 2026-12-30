"""기록 저장(SQLite 파일 하나)."""
import json
import sqlite3
import threading
import time
import zlib

from .const import KEYS

SCHEMA = """
create table if not exists laps(
  id integer primary key, ts real, uid text, num integer, track integer, length integer, stype integer,
  purpose text, car text, team integer, equal integer, skey text, setup text, ms integer, s1 integer, s2 integer,
  clean integer, why text, tyre integer, age integer, fuel0 real, fuel1 real, wear text, corners text, sums text,
  hidden integer default 0, trace blob);
create index if not exists laps_i on laps(track, car, purpose, skey);
create table if not exists trackmap(track integer primary key, length integer, corners text);
create table if not exists feel(id integer primary key, ts real, track integer, car text, purpose text, skey text, what text);
create table if not exists skip(track integer, car text, k text, primary key(track, car, k));
create table if not exists prefs(k text primary key, v text);
create table if not exists phys(id integer primary key, v text, body blob);
create table if not exists road(track integer primary key, body blob);
create table if not exists plan(track integer, car text, purpose text, skey text, ts real, body text, primary key(track, car, purpose, skey));
create table if not exists outbox(id integer primary key autoincrement, ts real, kind text, k text, no text, body blob, unique(kind, k));
"""
COLS = ("id ts uid num track length stype purpose car team equal skey setup ms s1 s2 clean why tyre age fuel0 fuel1 "
        "wear corners sums hidden").split()

BROKEN = object()                                             # 파일이 상해서 읽을 수 없는 자료


def unpack(b):
    try:
        return json.loads(zlib.decompress(b))
    except (zlib.error, ValueError, TypeError):
        return BROKEN


class Store:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("pragma locking_mode=exclusive")      # 보조 파일(-shm)을 쓰지 않는다: 강제로 닫힌 프로그램이 붙잡고 있어도 열린다
        self.db.execute("pragma journal_mode=wal")
        self.db.execute("pragma synchronous=normal")
        try:
            self.db.executescript(SCHEMA)
            self.db.commit()
        except sqlite3.OperationalError:                      # 디스크가 가득 차서 새 표를 만들지 못했다. 이번에는 메모리에 둔다. 그동안에는 번호도 적지 못하므로 보내지 않는다
            self.db.rollback()
            if not self._q("select 1 from sqlite_master where name='plan'"):
                raise
            self.db.execute("pragma temp_store=memory")
            have = {n for n, in self._q("select name from sqlite_master")}
            for x in SCHEMA.split(";"):                       # 1.2까지의 기록에는 phys와 road도 없다
                if x.strip().startswith("create table") and x.split("(")[0].split()[-1] not in have:
                    self.db.execute(x.replace("create table", "create temp table"))

    def _q(self, sql, a=()):
        with self.lock:
            return self.db.execute(sql, a).fetchall()

    def _x(self, sql, a=()):
        with self.lock:
            try:
                c = self.db.execute(sql, a)
                self.db.commit()
            except sqlite3.Error:
                self.db.rollback()                            # 못다 적은 것이 다음에 적는 것과 함께 들어가지 않게
                raise
            return c.lastrowid

    def add_lap(self, r, trace):
        blob = zlib.compress(json.dumps(trace, separators=(",", ":")).encode(), 6)
        v = dict(r, setup=json.dumps(r["setup"]), wear=json.dumps(r["wear"]), corners=json.dumps(r["corners"]),
                 sums=json.dumps(r["sums"]))
        ks = [k for k in COLS if k not in ("id", "hidden")]
        return self._x(f"insert into laps({','.join(ks)},trace) values({','.join('?' * (len(ks) + 1))})",
                       [v[k] for k in ks] + [blob])

    @staticmethod
    def _row(r):
        d = dict(zip(COLS, r))
        for k in ("setup", "wear", "corners", "sums"):
            d[k] = json.loads(d[k]) if d[k] else None
        return d

    def laps(self):
        """달린 순서대로. PC 시계가 뒤로 맞춰져도 순서는 바뀌지 않는다"""
        return [self._row(r) for r in self._q(f"select {','.join(COLS)} from laps where hidden=0 order by id")]

    def erased(self):
        """기록에서 지운 깨끗한 랩을 달린 때 {(트랙, 차, 용도, 셋업): [때, ...]}"""
        out = {}
        for *k, ts in self._q("select track,car,purpose,skey,ts from laps where hidden=1 and clean=1"):
            out.setdefault((*k,), []).append(ts or 0)
        return out

    def trace(self, i):
        r = self._q("select trace from laps where id=?", (i,))
        x = unpack(r[0][0]) if r else None
        return None if x is BROKEN else x               # 읽을 수 없는 랩 하나 때문에 프로그램이 안 열리지 않게 한다

    # ---- 랩마다의 계산 결과와, 트랙의 오르내림·직선 모드 구간
    def phys(self):
        """{랩 번호: (계산 버전, 결과)}"""
        L = [(i, v, unpack(b)) for i, v, b in self._q("select id,v,body from phys")]
        return {i: (v, b) for i, v, b in L if b is not BROKEN}      # 상한 것은 다시 계산한다

    def set_phys(self, i, v, body):
        self._x("insert or replace into phys values(?,?,?)", (i, v, zlib.compress(json.dumps(body, separators=(",", ":")).encode(), 6)))

    def roads(self):
        L = [(t, unpack(b)) for t, b in self._q("select track,body from road")]
        return {t: b for t, b in L if b and b is not BROKEN}

    def set_road(self, t, body):
        self._x("insert or replace into road values(?,?)", (t, zlib.compress(json.dumps(body, separators=(",", ":")).encode(), 6)))

    def thin(self, keep=3000):
        """오래된 랩의 그래프 자료만 비운다(수치는 남긴다)."""
        self._x("update laps set trace=? where id in (select id from laps order by id desc limit -1 offset ?)",
                (zlib.compress(b"null"), keep))

    def hide(self, ids):
        self._x("update laps set hidden=1 where id in (select value from json_each(?))", (json.dumps(ids),))

    def set_car(self, i, car, purpose):
        self._x("update laps set car=?, purpose=? where id=?", (car, purpose, i))

    def move_marks(self, moved, left, ran=None):
        """랩의 차나 용도가 바뀔 때 느낌, 추천, 빼 둔 항목도 옮긴다. moved: {(트랙, 차, 용도, 셋업): {새 (트랙, 차, 용도, 셋업), ...}}, left: 옮긴 뒤에 남은 랩들의 (트랙, 차, 용도, 셋업)
        ran: {옛 자리: [(달린 때, 새 자리), ...]}. 느낌과 추천은 그것을 남기기 바로 앞에 달린 랩을 따라간다: 연습만 옮겨지면 레이스 뒤에 남긴 것은 레이스에만 둔다. 앞에 달린 랩이 없으면 새 자리 모두로"""
        with self.lock:
            at = "where track=? and car=? and purpose=? and skey=?"
            old = {k: [self.db.execute(f"select ts, {c} from {t} {at}", k).fetchall() for t, c in (("feel", "what"), ("plan", "body"))] for k in moved}
            for k, to in moved.items():
                for new in to:
                    F, P = ([x for x in L_ if next((q for t, q in reversed((ran or {}).get(k, ())) if t <= x[0] + 2), new) == new] for L_ in old[k])
                    self.db.executemany("insert into feel(ts,track,car,purpose,skey,what) values(?,?,?,?,?,?)", [(ts, *new, w) for ts, w in F])
                    self.db.execute(f"delete from feel {at} and (what='good')<>(select what='good' from feel {at} order by ts desc, id desc limit 1)", (*new, *new))      # '좋음'과 문제는 함께 고를 수 없다: 나중에 고른 쪽만 남긴다
                    self.db.executemany("insert into plan(track,car,purpose,skey,ts,body) values(?,?,?,?,?,?) on conflict do update set ts=excluded.ts, body=excluded.body where (instr(plan.body, '\"asked\": null')>0, excluded.ts)>(instr(excluded.body, '\"asked\": null')>0, plan.ts)", [(*new, ts, b) for ts, b in P])      # 두 용도에서 모두 권했으면 나중 것. 잊은 것(asked가 null)은 뒤로 미룬다
                    self.db.execute("insert or ignore into skip select track,?,k from skip where track=? and car=?", (new[1], *k[:2]))
                if k not in left:
                    for t in ("feel", "plan"):
                        self.db.execute(f"delete from {t} {at}", k)
            for k in {k[:2] for k in moved} - {k[:2] for k in left}:
                self.db.execute("delete from skip where track=? and car=?", k)
            self.db.commit()

    def track(self, t):
        r = self._q("select length, corners from trackmap where track=?", (t,))
        return (r[0][0], json.loads(r[0][1])) if r else None

    def set_track(self, t, length, cm):
        self._x("insert or replace into trackmap values(?,?,?)", (t, length, json.dumps(cm)))

    def feel(self, track, car, purpose, skey, what):
        """같은 버튼을 다시 누르면 취소"""
        a = (track, car, purpose, skey, what)
        if self._q("select 1 from feel where track=? and car=? and purpose=? and skey=? and what=?", a):
            self._x("delete from feel where track=? and car=? and purpose=? and skey=? and what=?", a)
        else:
            self._x("insert into feel(ts,track,car,purpose,skey,what) values(?,?,?,?,?,?)", (time.time(), *a))

    def rename_feels(self, old):
        for a, new in old.items():
            for t, c, p, s, ts in self._q("select track,car,purpose,skey,ts from feel where what=?", (a,)):
                for w in new:
                    k = (t, c, p, s, w)
                    if not self._q("select 1 from feel where track=? and car=? and purpose=? and skey=? and what=?", k):
                        self._x("insert into feel(ts,track,car,purpose,skey,what) values(?,?,?,?,?,?)", (ts, *k))
            self._x("delete from feel where what=?", (a,))

    def feels(self):
        out = {}
        for t, c, p, s, w in self._q("select track,car,purpose,skey,what from feel"):
            out.setdefault((t, c, p, s), set()).add(w)
        return out

    def skip(self, track, car, k):
        a = (track, car, k)
        if self._q("select 1 from skip where track=? and car=? and k=?", a):
            self._x("delete from skip where track=? and car=? and k=?", a)
        else:
            self._x("insert into skip values(?,?,?)", a)

    def skips(self, track, car):
        return {r[0] for r in self._q("select k from skip where track=? and car=?", (track, car))}

    def set_sums(self, i, sums, corners=None):
        self._x("update laps set sums=?, corners=coalesce(?, corners) where id=?", (json.dumps(sums), json.dumps(corners) if corners else None, i))

    def mark(self, i, new):
        """저장된 수치에 new만 더 적는다. 메모리에서만 고쳐 쓰는 값(old_spins)이 저장된 값을 덮지 않게"""
        for s, in self._q("select sums from laps where id=?", (i,)):
            self._x("update laps set sums=? where id=?", (json.dumps({**json.loads(s), **new}), i))

    def plans(self):
        """{(트랙, 차, 용도): [추천, ...]} 최근 것부터"""
        out = {}
        for t, c, p, b in self._q("select track,car,purpose,body from plan order by ts desc"):
            try:
                x = json.loads(b)
                x["skey"] + "", x["ts"] + x["n"], x["state"], x["best"], [r["k"] for r in x["picks"]], [x["setup"][k] for k in KEYS]
            except (ValueError, TypeError, KeyError):         # 읽을 수 없거나 빠진 것이 있는 추천 하나 때문에 프로그램이 안 열리지 않게 한다
                continue
            if "others" in x:                                 # 이상한 것은 없는 것으로 본다
                x["others"] = [y for y in x["others"] if isinstance(y, dict) and "state" in y and "picks" in y] if isinstance(x["others"], list) else []
            out.setdefault((t, c, p), []).append(x)
        return out

    def set_plan(self, key, p, keep=60):
        self._x("insert or replace into plan values(?,?,?,?,?,?)", (*key, p["skey"], p["ts"], json.dumps(p)))
        self._x("delete from plan where track=? and car=? and purpose=? and skey not in "
                "(select skey from plan where track=? and car=? and purpose=? order by ts desc limit ?)", (*key, *key, keep))

    def drop_plan(self, key, skey):
        self._x("delete from plan where track=? and car=? and purpose=? and skey=?", (*key, skey))

    def prefs(self):
        return {k: json.loads(v) for k, v in self._q("select k,v from prefs")}

    def set_pref(self, k, v):
        self._x("insert or replace into prefs values(?,?)", (k, json.dumps(v)))

    def last(self):
        """지금까지 저장한 마지막 랩의 번호"""
        return self._q("select coalesce(max(id), 0) from laps")[0][0]

    # ---- 보낼 것(send.py). no: 서버가 이 버전에서 받지 않은 것. 다음 버전에서 한 번 더 보낸다
    def put_out(self, kind, k, body, most=40_000_000):
        i = self._x("insert or ignore into outbox(ts,kind,k,body) values(?,?,?,?)", (time.time(), kind, k, body))
        if i % 20 == 0:                                 # 오래 보내지 못해도 끝없이 쌓이지 않게, 오래된 것부터 버린다. 코너 지도는 남은 랩을 읽는 데 필요하다
            self._x("delete from outbox where kind<>'map' and id in (select id from (select id, sum(length(body)) over (order by id desc) s from outbox) where s>?)", (most,))

    def outbox(self, ver, laps=8, lines=300, size=600_000):
        """다음에 보낼 묶음: [(번호, 종류, 내용)] 오래된 것부터"""
        out = []
        for r in self._q("select id,kind,body from outbox where no is null or no<>? order by id limit ?", (ver, lines)):
            laps, size = laps - (r[1] == "lap"), size - len(r[2])
            if out and (laps < 0 or size < 0):
                break
            out.append(r)
        return out

    def sent(self, box, ok=(), no=(), ver="", clear=False):
        """보내기의 상태(box)를 적으면서, 보낸 줄(ok)을 지우고 서버가 거른 줄(no)에 버전을 적는다. clear: 남은 줄을 모두 지운다. 다 적거나, 하나도 적지 않는다"""
        with self.lock:
            try:
                if clear:                                     # 새 번호는 디스크에 확실히 적힌 다음에 쓴다: 전원이 꺼져 번호를 잃으면 그 번호로 보낸 것을 지울 수 없다
                    self.db.execute("pragma synchronous=full")
                self.db.execute("insert or replace into prefs values('sender',?)", (json.dumps(box),))
                if clear:
                    self.db.execute("delete from outbox")
                self.db.executemany("delete from outbox where id=?", [(i,) for i in ok])
                self.db.executemany("update outbox set no=? where id=?", [(ver, i) for i in no])
                self.db.commit()
            except sqlite3.Error:
                self.db.rollback()
                raise
            finally:
                self.db.execute("pragma synchronous=normal")

    def left(self, ver):
        return self._q("select count(*) from outbox where kind='lap' and (no is null or no<>?)", (ver,))[0][0]

    def close(self):
        with self.lock:
            self.db.close()
