"""업데이트: 실패하면 되돌리기, 같은 실패를 되풀이하지 않기, 수상한 압축 파일 거부, 기록 폴더 보존"""
import sys, os, io, json, tempfile, zipfile, shutil; sys.path[:0] = ['.']
from coach import update as U
ran = []; U.spawn = lambda exe, *a: ran.append((exe, a)); U._retry.__defaults__ = None; U._retry.__kwdefaults__['wait'] = 1
def pack(L):
    b = io.BytesIO(); z = zipfile.ZipFile(b, 'w'); [z.writestr(n, c) for n, c in L]; z.close(); return b.getvalue()
def base():
    d = tempfile.mkdtemp(); os.makedirs(d + '/_internal'); os.makedirs(d + '/내 기록')
    for n, c in ((U.EXE, 'old'), ('_internal/a.dll', 'old'), ('_internal/gone.dll', 'old'), ('내 기록/coach.db', '기록')): open(os.path.join(d, n), 'w', encoding='utf8').write(c)
    return d
rd = lambda d, n: open(os.path.join(d, n), encoding='utf8').read()
good = pack([('F1/' + U.EXE, 'new'), ('F1/_internal/a.dll', 'new'), ('F1/설명서.txt', 'new')])
d = base(); u = U.Updater(d); assert u.staged() is None; u._stage(good, '9.0.0'); assert u.staged() and u.launch('--x') and ran[-1][1] == ('--apply', d, '--x')
U.apply(d, ['--x']); assert rd(d, U.EXE) == 'new' and rd(d, '_internal/a.dll') == 'new' and not os.path.exists(d + '/_internal/gone.dll') and rd(d, '내 기록/coach.db') == '기록' and ran[-1] == (os.path.join(d, U.EXE), ('--x',)) and u.staged() is None; print('바꾸기 OK')
d = base(); u = U.Updater(d); u._stage(good, '9.0.0'); c = shutil.copy2
def boom(s, t, **k):
    if s.endswith('.exe'): raise PermissionError('막힘')
    return c(s, t, **k)
shutil.copy2 = boom; U.apply(d); shutil.copy2 = c
assert rd(d, U.EXE) == 'old' and rd(d, '_internal/a.dll') == 'old' and rd(d, '_internal/gone.dll') == 'old' and rd(d, '내 기록/coach.db') == '기록' and u.staged() is None and json.load(open(u.mark, encoding='utf8'))['failed']; print('실패하면 되돌리기 OK')
# 받아 둔 새 프로그램이 켜지지 않는다: 바꾸는 중일 수 있는 동안은 다시 켜 보고, 그 뒤에는 지금 버전을 쓴다. 같은 버전을 스스로 다시 받지 않는다
d = base(); u = U.Updater(d); u._stage(good, '9.0.0'); n, now = len(ran), U.time.time; t0 = now()
for dt, ok in ((0, True), (5, True), (U.TRY - 1, True), (U.TRY + 5, False), (U.TRY + 9, False)): U.time.time = lambda dt=dt: t0 + dt; assert U.Updater(d).launch('--x') is ok, dt
U.time.time = now; assert len(ran) == n + 3 and u.staged() is None and json.load(open(u.mark, encoding='utf8'))['failed'] == '9.0.0' and rd(d, U.EXE) == 'old'; u._stage(good, '9.0.1'); assert u.launch() and 'failed' not in u._mark() and u._mark()['version'] == '9.0.1'; U.apply(d); assert rd(d, U.EXE) == 'new' and not u._mark(); print('켜지지 않는 새 버전은 포기 OK')
for bad in ('F1/../x.txt', 'F1/_internal/../../x', 'F1/내 기록/coach.db', 'F1/_internal/C:/x', 'x.txt'):
    try: U.Updater(base())._stage(pack([('F1/' + U.EXE, 'n'), ('F1/_internal/a', 'n'), (bad, 'n')]), '9.0.0'); raise SystemExit('막지 못함 ' + bad)
    except ValueError as e: pass
assert [U.num(x) for x in ('v1.2.3', '1.2', 'v1.2.3-beta', None)] == [(1, 2, 3), None, None, None] and U.num('1.10.0') > U.num('1.9.9'); print('모두 통과')
