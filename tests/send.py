"""자료 보내기: 달리기 전에는 아무것도 보내지 않는지, 적어 둔 것만 보내는지, 틀린 답과 끊긴 연결을 견디는지, 지우면 되살아나지 않는지"""
import sys, os, json, gzip, re, shutil, sqlite3, tempfile, threading, time, urllib.request, urllib.error; sys.path[:0] = ['.']
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from coach import send as X, version, web; from coach.const import KEYS; from coach.engine import Engine, skey

class Fake(ThreadingHTTPServer):
    """받는 서버 흉내. plan에 적은 답을 먼저 차례로 한다"""
    daemon_threads = True
    def __init__(s):
        s.got, s.gone, s.plan, s.hits, s.hold, s.one = {}, set(), [], [], None, threading.Lock()
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_POST(self):
                b, k = self.rfile.read(int(self.headers['Content-Length'])), self.headers['Authorization'][7:]; s.hits.append((self.path, k))
                if s.hold: s.hold.wait(10)
                a = s.plan.pop(0) if s.plan else None; code, o, h = a or (200, None, {})
                if code == 0: self.close_connection = True; return      # 답하지 않고 끊는다
                with s.one:
                    if a is None and self.path == '/v1/forget': o = dict(ok=True, deleted=len(s.got.pop(k, []))); s.gone.add(k)
                    elif a is None and k in s.gone: code, o = 410, dict(ok=False, stop='gone')
                    elif a is None: L = [json.loads(x) for x in gzip.decompress(b).decode().split('\n')]; s.head = L[0]; s.got.setdefault(k, []).extend(L[1:]); o = dict(ok=True, bad=[])
                r = json.dumps(o).encode(); self.send_response(code); [self.send_header(*x) for x in h.items()]; self.send_header('Content-Length', str(len(r))); self.end_headers(); self.wfile.write(r)
        super().__init__(('127.0.0.1', 0), H); threading.Thread(target=s.serve_forever, daemon=True).start()
CUT = (0, {}, {}); F = Fake(); URL = f'http://127.0.0.1:{F.server_address[1]}'; D = tempfile.mkdtemp(); A = dict(FW=30, RW=20, on=60, off=50, FS=20, RS=20, FA=5, RA=5, FRH=20, RRH=45, BB=55, FT=25.0, RT=23.0); B = dict(A, RW=22)
def lap(e, s, **k):                                     # 달린 랩 하나(기록에 넣고 보내기에 알린다)
    r = dict(ts=time.time(), uid='123456789', num=len(e.rows) + 1, track=4, length=4657, stype=8, purpose='quali', car='EQ', team=484, equal=1, skey=skey(s), setup=s, ms=80000, s1=25000, s2=30000, clean=1,
             why='', tyre=16, age=2, fuel0=5.0, fuel1=3.0, wear=None, corners=[dict(tt=4000, rs_out=2.5, us_in=None, secret=1), None], sums=dict(vmax=330, st=dict(brake=1.0, name='x'), cond=dict(mode=5, who='x'), driver='x')); r.update(k); t = dict(step=5, v=[200.0] * 200, t=list(range(200)), dirt=[], name='x')
    r.update(id=e.store.add_lap(r, t), hidden=0); e.rows.append(r)
    if e.tell: e.tell.lap(r, t, [dict(n='1', p=100, a=50, b=150, c='slow', v=90, dir=1, x=9), dict(n='2', p=300, a=250, b=350, c='fast', v=250, dir=-1)], True)
    return r
def sender(e, url=URL): return X.Sender(e, url)
def go(z): z.at = 0; return z.turn()
def sent(z): return F.got.get(z.key, [])
def kinds(L): return [x['t'] for x in L]
def waits(e): return [x[1] for x in e.store.outbox('')]
def plan(z, s, to=31, **k): z.plan((4, 'EQ', 'quali'), dict(dict(skey=skey(s), setup=s, state='go', n=1, picks=[dict(k='FW', frm='30', to=str(to), lap=-.05, p=.8, n=1, metric='us_mid', conf=2, name='x')], asked=[['rear_in'], []]), **k), (1.0, .2))
def feel(z, s): z.event('feel', track=4, car='EQ', purpose='quali', skey=skey(s), what='rear_in', on=1)

e = Engine(D, 'data'); X.Sender(e); assert e.tell is None and 'sender' not in e.store.prefs(); old = lap(e, A); print('주소가 없으면 번호도 만들지 않고 보내지도 않는다 OK')
z = sender(e); K = z.key; assert re.fullmatch('[0-9a-f]{64}', K) and e.tell is z and z.box['first'] == old['id']; z.prefs(); plan(z, A); feel(z, A); z.event('skip', track=4, car='EQ', item='FW', on=1); z.hide(e.rows); assert not go(z) and not F.hits and not waits(e); print('번호를 만들기 전에 달린 랩과, 달리기 전에 누른 것은 보내지 않는다 OK')
z = sender(e); assert z.key == K and z.status() == dict(sent=0, left=0, old=True, told=False, drop=False, wiped=False, error=''); print('다시 켜도 같은 번호를 쓴다 OK')

for v in ('x', 5, None, [], dict(keys=None), dict(told=None, drop=None), dict(keys={z.pc: '12ab'}), dict(keys={z.pc: 5}, pc=z.pc), dict(keys={z.pc: 'zz' * 32}, pc=z.pc, first='a', sent=[]), dict(z.box, first=0, new_field=dict(a=1), drop=[K, 'x', 3])):      # 상한 줄
    e2 = Engine(tempfile.mkdtemp(), 'data'); e2.store.set_pref('sender', v); y = sender(e2); ok = isinstance(v, dict) and v.get('keys') == z.box['keys']; assert re.fullmatch('[0-9a-f]{64}', y.key) and (y.key == K) == ok and y.box['drop'] == ([K] if ok else []) and y.status()['sent'] == 0, (v, y.box); lap(e2, A); assert e2.store.left(X.VERSION) == 1; e2.store.close()
print('번호를 적은 줄이 상해도 켜지고, 상하지 않은 칸은 그대로 쓴다 OK')

# ---- 화면으로 가는 문
class Rx: last, last_port, socks, ports, blocked, game, bad_format, errors, error = time.time(), 20777, {}, [], {}, False, None, 0, ''
import socket
def door(z):
    q = socket.socket(); q.bind(('127.0.0.1', 0)); P = q.getsockname()[1]; q.close(); srv = web.serve(e, Rx(), 'web', P, lambda: None, None, z); threading.Thread(target=srv.serve_forever, daemon=True).start()
    def ask(p, a=None):
        with urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{P}{p}', None if a is None else json.dumps(a).encode(), {'X-Coach': '1'}), timeout=30) as r: return r.read().decode()
    def state(): rows, e.rows = e.rows, []; t = ask('/api/state'); e.rows = rows; return t
    return ask, state, srv
ask, state, srv = door(X.Sender(e)); e.tell = z; assert json.loads(state())['send'] is None and ask('/api/act', dict(do='seen')) == ask('/api/act', dict(do='wipe')) == '{"ok": false}' and not z.status()['told'] and z.key == K; srv.shutdown(); print('소스로 켜면 화면에 나오지 않는다 OK')
ask, state, srv = door(z); t = state(); o = json.loads(t); assert o['send'] == z.status() and 'sender' not in o['prefs'] and K not in t and z.pc not in t; print('번호는 화면으로 나가지 않는다 OK')
assert ask('/api/act', dict(do='seen')) == '{"ok": true}' and z.status()['told'] and sender(e).status()['told']; X.NOTICE += 1; assert not z.status()['told']; X.NOTICE -= 1; print('확인을 누르면 알림이 사라지고, 글이 바뀌면 다시 나온다 OK')
js = open('web/app.js', encoding='utf8').read(); say = [x for x in re.findall(r'["`]([^"`]{12,})["`]', js.split('const DATA = ')[1].split('const WIPE')[0]) if re.search('[가-힣]', x)]; assert len(say) == 11, len(say)
if os.path.exists('README.md'): md = open('README.md', encoding='utf8').read(); gone = [x for x in say if x.split(' <a')[0] not in md]; assert not gone, gone; print('공개 페이지의 글이 화면의 글과 같다 OK')

# ---- 보내는 내용
r = lap(e, B); plan(z, B); plan(z, B); plan(z, B, 32); feel(z, B); z.hide(e.rows)
z.age = lambda: 5; assert not go(z) and not F.got; z.age = lambda: 31; assert go(z) and not go(z); L = sent(z); assert kinds(L) == ['prefs', 'map', 'lap', 'plan', 'plan', 'feel', 'hide'] and F.head == dict(app=X.VERSION) and not waits(e) and z.status()['sent'] == 1; print('달리는 동안에는 기다리고, 멈추면 보낸다 OK')
x = L[2]; assert x['k'] == z.lap_id(r) and L[6]['laps'] == [x['k']] and x['map'] == L[1]['k'] and 0 <= x['ts'] - r['ts'] + 1 < 86401 and x['setup'] == B and x['app'] == X.VERSION and x['why'] == [] and x['corners'] == [dict(tt=4000, rs_out=2.5), None] and x['sums'] == dict(vmax=330, st=dict(brake=1.0)) and x['cond'] == dict(mode=5)
assert L[1]['corners'][0] == dict(n='1', p=100, a=50, b=150, c='slow', dir=1); assert not any(w in json.dumps(L) for w in ('secret', 'who', 'driver', 'name', '"x"', '123456789', K, z.pc)) and len({y['k'] for y in L}) == 7; print('적어 둔 항목만 보낸다 OK')
lap(e, dict(B, FW=31)); assert kinds(L := (go(z), sent(z))[1][7:]) == ['lap']; print('코너 지도와 설정은 켜 둔 동안 한 번만 보낸다 OK')
T = dict(B, FW=29); plan(z, B, 31); plan(z, B, 31, target=T); plan(z, B, state='ok', picks=[]); plan(z, B, state='ok', picks=[]); go(z); P = [y for y in sent(z) if y['t'] == 'plan']; assert [(y['state'], len(y['picks']), y.get('target')) for y in P] == [('go', 1, dict(B, FW=31)), ('go', 1, dict(B, FW=32)), ('go', 1, dict(B, FW=31)), ('ok', 0, None)], P; print('권한 셋업과, 권할 것이 없어진 것도 보낸다 OK')
e.tell = z = sender(e); lap(e, B); plan(z, B, target=T); go(z); assert kinds(sent(z))[-4:] == ['prefs', 'map', 'lap', 'plan'] and sent(z)[-1]['target'] == T; print('파크페르메는 권한 셋업을 그대로 보낸다 OK')
lap(e, B, ms=1_300_000); assert not waits(e); print('20분이 넘는 랩은 보내지 않는다 OK')

# ---- 틀린 답, 끊긴 연결
lap(e, B, fuel0=float('nan'), wear=[float('inf'), 1, 1, 1]); assert e.store.left(X.VERSION) == 1; go(z); x = sent(z)[-1]; assert x['fuel0'] is None and x['wear'] == [None, 1, 1, 1] and x['fuel1'] == 3.0; print('셀 수 없는 값이 있어도 그 값만 비우고 보낸다 OK')
def after(*plan, err=True):                             # 이렇게 답하면: 자료는 남고, 다음에 다시 보낸다
    lap(e, B); m = len(sent(z)); F.plan = list(plan); w = time.monotonic(); assert not go(z) and bool(z.error) is err and e.store.left(X.VERSION) == 1 and len(sent(z)) == m, z.error; r = z.at - w; F.plan = []; assert go(z) and len(sent(z)) == m + 1 and not z.error; return r
assert 2 < after((503, {}, {})) < 5 and 3590 < after((429, {}, {'Retry-After': '3600'})) < 3610 and 86390 < after((503, {}, {'Retry-After': '9999999'})) < 86410 and after((400, {}, {})) and after((200, dict(ok=False), {})) and after((200, [], {})) and after((302, {}, {'Location': URL + '/v1/laps'})); print('받았다는 답이 아니면 다음에 다시 보낸다(다른 주소로 넘기면 따라가지 않는다) OK')
lap(e, B); w = []; F.plan = [CUT] * 8
for _ in range(8): go(z); w.append(round(z.at - time.monotonic()))
assert w == [3, 6, 12, 60, 300, 1800, 10800, 10800] and '연결하지 못' in z.error and not z.turn(); assert go(z); print('연결이 안 되면 점점 드물게 해 본다 OK')
lap(e, B); lap(e, A); m = len(sent(z)); c = z.box['sent']; F.plan = [(200, dict(ok=True, bad=[0, 99, 'x']), {})]; assert go(z) and not go(z) and z.box['sent'] == c + 1 and len(waits(e)) == 1 and not e.store.left(X.VERSION); v, X.VERSION = X.VERSION, '9.9.9'; assert go(z) and len(sent(z)) == m + 1; X.VERSION = v; print('서버가 거른 줄은 이 버전에서 다시 보내지 않고, 다음 버전에서 다시 해 본다 OK')
lap(e, B); F.plan = [(426, dict(ok=False, stop='old'), {})]; go(z); h = len(F.hits); go(z); assert len(F.hits) == h and '업데이트' in z.status()['error'] and '업데이트' in sender(e).status()['error']; e.tell = z; X.VERSION = '9.9.9'; assert go(z) and len(F.hits) == h + 1; X.VERSION = v; z.keep(stop=None); print('그만 보내라고 하면 이 버전에서는 멈춘다 OK')
for _ in range(20): lap(e, B)
assert e.store.left(v) == 20 and len(e.store.outbox(v)) == 8; h = len(F.hits); F.plan = [CUT] * 2; go(z); go(z); assert e.store.left(v) == 20; go(z); assert e.store.left(v) == 18
while go(z): pass
assert len(F.hits) == h + 6 and not e.store.left(v); print('한 번에 여덟 랩씩, 끊기면 줄여서 보낸다 OK')
e.store.put_out('map', 'm' * 12, bytes(3000)); [e.store.put_out('lap', f'x{i}', bytes(1000), 5000) for i in range(60)]; assert e.store.left(v) <= 25 and waits(e)[0] == 'map'; [e.store.put_out('plan', f'y{i}', bytes(1000), 5000) for i in range(60)]; assert len(waits(e)) <= 26 and waits(e)[0] == 'map'; e.store.sent(z.box, clear=True); assert not waits(e); print('너무 쌓이면 오래된 것부터 버리고 코너 지도는 남긴다 OK')
e.store.put_out('lap', 'bad', b'not zlib'); lap(e, B); m = len(sent(z)); assert go(z) and len(sent(z)) == m + 1 and not waits(e) and not z.error; e.store.put_out('lap', 'bad', b'x'); assert go(z) and not waits(e); print('파일이 상해 읽을 수 없는 줄이 있어도 나머지를 보낸다 OK')

R = tempfile.mkdtemp(); y = X.Sender(e, URL, res=R); assert y.key == z.key; lap(e, B); h = len(F.hits); assert not go(y) and '연결하지 못' in y.status()['error'] and len(F.hits) == h      # 인증서 파일이 없거나 상했을 때
open(R + '/roots.pem', 'w').write('x'); assert not go(y) and '연결하지 못' in y.error; shutil.copy('data/roots.pem', R); assert go(y) and not y.error and not waits(e); e.tell = z = sender(e); print('인증서를 읽지 못해도 켜지고, 읽을 수 있게 되면 보낸다 OK')

# ---- 지우기
def wiped(k): return k in F.gone and k not in F.got
F.hold = threading.Event(); lap(e, B); t = threading.Thread(target=go, args=(z,)); t.start(); time.sleep(.3); w = time.time(); z.wipe(); assert time.time() - w < 1; K2 = z.key; s = z.status(); assert K2 != K and s['drop'] and not s['wiped'] and s['sent'] == 0 and not waits(e); F.hold.set(); F.hold = None; t.join(); go(z); assert wiped(K) and not z.status()['drop'] and z.status()['wiped'] and sender(e).status()['wiped'] and z.box['sent'] == 0; e.tell = z; print('보내는 사이에 지워도 되살아나지 않는다 OK')
z.prefs(); plan(z, B); z.hide(e.rows); assert not waits(e) and not go(z); lap(e, B); go(z); assert kinds(sent(z)) == ['prefs', 'map', 'lap'] and z.key == K2 and z.status()['sent'] == 1 and not z.status()['wiped']; print('지운 뒤에 달린 랩은 새 번호로 보낸다 OK')
F.plan = [CUT] * 9; z.wipe(); w = []
for _ in range(9): go(z); w.append(round(z.at - time.monotonic())); lap(e, B)
assert w == [3, 6, 12] + [60] * 6 and z.box['drop'] == [K2] and z.status()['error'] and K2 not in F.gone; F.plan = [(503, {}, {'Retry-After': '80000'})]; go(z); assert z.at - time.monotonic() < 61; e.tell = z = sender(e); assert z.box['drop'] == [K2] and go(z) and wiped(K2) and not z.box['drop']; print('서버에 닿지 않으면 1분마다 다시 지워 보고, 껐다 켜도 이어서 지운다 OK')
z.wipe(); z.wipe(); assert len(z.box['drop']) == 2; go(z); assert not z.box['drop']; print('두 번 눌러도 모두 지운다 OK')
lap(e, B); go(z); add, K3 = e.store.add_lap, z.key; e.store.add_lap = lambda r, t: (add(r, t), z.wipe())[0]; lap(e, B); e.store.add_lap = add; assert z.key != K3 and not waits(e); lap(e, B); assert waits(e) == ['prefs', 'map', 'lap'] and go(z) and wiped(K3) and len(sent(z)) == 3; print('랩을 저장하는 사이에 지우기를 눌러도, 그 랩을 새 번호로 보내지 않는다 OK')
lap(e, B); go(z); K3 = z.key; assert z.status()['sent'] == 2; F.gone.add(K3); lap(e, B); assert not go(z) and z.key != K3 and not z.error and not waits(e) and z.status()['sent'] == 0; lap(e, B); go(z); assert kinds(sent(z)) == ['prefs', 'map', 'lap']; print('다른 폴더에서 지운 번호면 새 번호로 이어 간다 OK')

# ---- 디스크가 가득 차면
K4 = z.key; lap(e, B); full = lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError('database or disk is full')); keep = {n: getattr(e.store, n) for n in ('set_pref', 'put_out', 'sent')}; [setattr(e.store, n, full) for n in keep]; z.wipe(); assert z.key != K4 and z.status()['drop']; assert not go(z) and wiped(K4) and z.error and not z.status()['drop']; z.hide(e.rows); [setattr(e.store, n, f) for n, f in keep.items()]; assert waits(e) == ['lap'] and not go(z) and not waits(e) and not sent(z) and not z.error; print('디스크가 가득 차도 지우고, 그 전에 적어 둔 것은 보내지 않는다 OK')
lap(e, B); go(z); lap(e, B); K4 = z.key; e.store.sent = full; z.wipe(); lap(e, B); assert z.key != K4 and waits(e) == ['lap'] and z.status()['left'] == 0 and sender(e).key == K4      # 상태를 적지 못했으면 새로 적지도 않고, 디스크에는 누르기 전 그대로 있다
F.plan = [CUT]; h = len(F.hits); go(z); assert '디스크' not in z.error; go(z); assert '디스크' in z.error and wiped(K4) and z.key not in F.got; e.store.sent = keep['sent']; go(z); assert not waits(e) and not z.error and sender(e).key == z.key; e.tell = z; lap(e, B); go(z); assert kinds(sent(z)) == ['prefs', 'map', 'lap']; print('디스크에 적지 못한 번호로는 보내지 않는다 OK')
z.wipe(); go(z); assert z.status()['wiped']; lap(e, B); assert z.status()['wiped']; F.plan = [CUT]; go(z); assert not z.status()['wiped'] and not sender(e).status()['wiped']; e.tell = z; go(z); assert z.status()['sent'] == 1; print('지운 뒤에 보내기 시작하면, 답을 받지 못했어도 모두 지웠다고 하지 않는다 OK')

D2 = tempfile.mkdtemp(); c = sqlite3.connect(D2 + '/coach.db'); e.store.db.commit(); [c.execute(q) for (q,) in e.store.db.execute("select sql from sqlite_master where sql is not null and name not like 'sqlite_%' and name!='outbox'").fetchall()]; c.commit(); c.execute('vacuum'); full, real = c.execute('pragma page_count').fetchone()[0], sqlite3.connect; c.close()
def small(*a, **k): c = real(*a, **k); c.execute(f'pragma max_page_count={full}'); return c
sqlite3.connect = small
try: e2 = Engine(D2, 'data'); y = sender(e2)
finally: sqlite3.connect = real
h = len(F.hits); assert not e2.store._q("select 1 from sqlite_master where name='outbox'"); y.put('map', dict(x='y')); go(y); assert all(k in (e2.store.prefs().get('sender') or dict(keys={}))['keys'].values() for _, k in F.hits[h:]); e2.store.close();      # 디스크에 적힌 번호로만 보낸다
e2 = Engine(D2, 'data'); y = sender(e2); lap(e2, B); assert y.kept and go(y) and kinds(F.got[y.key])[-3:] == ['prefs', 'map', 'lap']; e2.store.close(); print('1.3.0의 기록을 가득 찬 디스크에서 열어도 켜지고, 자리가 생기면 보낸다 OK')

# ---- 폴더를 다른 PC로 옮기면
lap(e, B); go(z); K5 = z.key; lap(e, B); assert waits(e); X.machine = lambda: 'other'; e.tell = z = sender(e); K6 = z.key; assert K6 != K5 and not waits(e) and not z.status()['told'] and z.box['first'] == e.rows[-1]['id']; z.seen(); lap(e, B); go(z); assert kinds(sent(z)) == ['prefs', 'map', 'lap'] and wiped(K5) is False
X.machine = lambda: 'pc1'; z1 = sender(e); X.machine = lambda: 'other'; z = sender(e); assert z.key == K6 and z.status()['told'] and len(z.box['keys']) == 3; z.wipe(); go(z); assert {K5, K6, z1.key} <= F.gone and not z.box['drop'] and list(z.box['keys']) == ['other']; print('다른 PC에서는 새 번호를 만들고 알림을 다시 보여 준다. 지우면 모두 지운다 OK')

# ---- 뒤에서 도는 것
def until(f, s=9):
    w = time.time()
    while not f() and time.time() - w < s: time.sleep(.05)
    return f()
srv.shutdown(); X.WAITS = (.05,) * 7; e.tell = z = sender(e); ask, state, srv = door(z); K7 = z.key; real, n = z.turn, []
def turn():
    n.append(1)
    if len(n) == 1: raise MemoryError
    return real()
z.turn = turn; lap(e, B); z.wake.set(); z.start(); assert until(lambda: n) and K7 not in F.got; z.wake.set(); assert until(lambda: kinds(F.got.get(K7, [])) == ['prefs', 'map', 'lap']); print('뒤에서 도는 것이 한 번 잘못되어도 끝나지 않는다 OK')
F.plan = [CUT] * 2; assert ask('/api/act', dict(do='wipe')) == '{"ok": true}' and z.key != K7 and until(lambda: wiped(K7) and not z.status()['drop']); print('지우기를 누르면 서버에 닿을 때까지 뒤에서 다시 해 본다 OK')
srv.shutdown(); e.store.close(); z.wake.set(); time.sleep(.3); assert z.error; print('모두 통과')
