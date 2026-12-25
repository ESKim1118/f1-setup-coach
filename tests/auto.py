"""자동 업데이트 켜기·끄기, 직접 업데이트, 손상된 파일"""
import sys, os, io, json, time, tempfile, zipfile, hashlib, threading, http.server; sys.path[:0] = ['.']
from coach import update as U
def pack(c):
    b = io.BytesIO(); z = zipfile.ZipFile(b, 'w'); [z.writestr('F1/' + n, c) for n in (U.EXE, '_internal/a.dll')]; z.close(); return b.getvalue()
Z, hits, sha, tag = pack('new'), [], None, 'v9.1.0'
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        hits.append(self.path); b = Z if self.path.endswith('.zip') else json.dumps(dict(tag_name=tag, assets=[dict(name=U.ASSET, digest='sha256:' + (sha or hashlib.sha256(Z).hexdigest()), browser_download_url=f'http://127.0.0.1:{P}/{tag}/{U.ASSET}')])).encode()
        self.send_response(200); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
    def log_message(self, *a): pass
sv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H); P = sv.server_port; threading.Thread(target=sv.serve_forever, daemon=True).start(); F = f'http://127.0.0.1:{P}/latest'
new = lambda d=None: (lambda d: (d, U.Updater(d, F, d + '/내 기록/update.json')))(d or tempfile.mkdtemp()); zips = lambda: sum(h.endswith('.zip') for h in hits)
d, u = new(); assert u.auto and not u.newer(); assert u.look() and u.ready == '9.1.0' and u.staged() and u.latest == '9.1.0' and u.newer() and u.checked and not u.busy; print('켬: 받아 둠')
d, u = new(); u.set_auto(False); n = zips(); assert u.look() and u.latest == '9.1.0' and u.newer() and not u.ready and not u.staged() and zips() == n and not os.path.exists(u.dir); print('끔: 알려만 주고 받지 않음')
d, u = new(d); assert u.auto is False; assert u.look(force=True) and u.ready == '9.1.0' and u.staged(); print('껐다 켜도 끔 유지, 직접 누르면 받음')
u.wake.clear(); u.set_auto(True); assert u.wake.is_set() and new(d)[1].auto; print('다시 켜면 바로 확인')
n = zips(); u.look(); assert zips() == n and u.ready; print('이미 받은 것은 다시 받지 않음')
d, u = new(); os.makedirs(u.dir); open(u.mark, 'w').write('{"failed":"9.1.0"}'); u.look(); assert not u.ready and u.newer(); u.look(True); assert u.ready == '9.1.0'; print('실패한 버전: 자동은 멈추고 직접 누르면 다시')
sha = '0' * 64; d, u = new(); assert not u.look() and '손상' in u.error and not u.staged() and u.newer(); sha = None; assert u.look() and not u.error; print('손상된 파일 거부')
tag = 'v' + U.VERSION; d, u = new(); u.look(True); assert not u.newer() and not u.ready and u.latest == U.VERSION; print('같은 버전이면 그대로')
sv.shutdown(); sv.server_close(); d, u = new(); assert not u.look() and u.error and not u.busy
open(d + '/bad.json', 'w').write('[1'); assert U.Updater(d, F, d + '/bad.json').auto; print('모두 통과')
