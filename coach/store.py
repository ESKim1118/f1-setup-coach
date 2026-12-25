"""기록 저장(SQLite 파일 하나)."""
import json
import sqlite3
import threading
import time
import zlib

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
create table if not exists plan(track integer, car text, purpose text, skey text, ts real, body text, primary key(track, car, purpose, skey));
"""
COLS = ("id ts uid num track length stype purpose car team equal skey setup ms s1 s2 clean why tyre age fuel0 fuel1 "
        "wear corners sums hidden").split()


class Store:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("pragma locking_mode=exclusive")      # 보조 파일(-shm)을 쓰지 않는다: 강제로 닫힌 프로그램이 붙잡고 있어도 열린다
        self.db.execute("pragma journal_mode=wal")
        self.db.execute("pragma synchronous=normal")
        self.db.executescript(SCHEMA)
        self.db.commit()

    def _q(self, sql, a=()):
        with self.lock:
            return self.db.execute(sql, a).fetchall()

    def _x(self, sql, a=()):
        with self.lock:
            c = self.db.execute(sql, a)
            self.db.commit()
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
        return [self._row(r) for r in self._q(f"select {','.join(COLS)} from laps where hidden=0 order by ts, id")]

    def trace(self, i):
        r = self._q("select trace from laps where id=?", (i,))
        return json.loads(zlib.decompress(r[0][0])) if r else None

    def thin(self, keep=3000):
        """오래된 랩의 그래프 자료만 비운다(수치는 남긴다)."""
        self._x("update laps set trace=? where id in (select id from laps order by id desc limit -1 offset ?)",
                (zlib.compress(b"null"), keep))

    def hide(self, uid, skey, on=True):
        self._x("update laps set hidden=? where uid=? and skey=?", (int(on), uid, skey))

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

    def plans(self):
        """{(트랙, 차, 용도): [추천, ...]} 최근 것부터"""
        out = {}
        for t, c, p, b in self._q("select track,car,purpose,body from plan order by ts desc"):
            out.setdefault((t, c, p), []).append(json.loads(b))
        return out

    def set_plan(self, key, p, keep=60):
        self._x("insert or replace into plan values(?,?,?,?,?,?)", (*key, p["skey"], p["ts"], json.dumps(p)))
        self._x("delete from plan where track=? and car=? and purpose=? and skey not in "
                "(select skey from plan where track=? and car=? and purpose=? order by ts desc limit ?)", (*key, *key, keep))

    def prefs(self):
        return {k: json.loads(v) for k, v in self._q("select k,v from prefs")}

    def set_pref(self, k, v):
        self._x("insert or replace into prefs values(?,?)", (k, json.dumps(v)))

    def close(self):
        with self.lock:
            self.db.close()
