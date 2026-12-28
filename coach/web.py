"""내 PC 안에서만 열리는 화면 서버."""
import json
import mimetypes
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .rx import ports_for
from .version import REPO, VERSION


def serve(engine, rx, web_dir, port, on_quit, updater=None, sender=None):
    """sender: 달린 자료를 보내는 것(send.Sender)"""
    if sender and not sender.url:                       # 소스로 켰다: 보내지 않는다
        sender = None
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    seen = {"t": time.time()}
    build = f"{VERSION}.{int(max(os.path.getmtime(os.path.join(web_dir, f)) for f in os.listdir(web_dir)))}"      # 업데이트되면 열린 창이 스스로 새로 고친다

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def _ok(self):
            """다른 웹사이트가 이 주소를 몰래 부르지 못하게 한다"""
            if self.headers.get("Host") not in hosts:
                return False
            o = self.headers.get("Origin")
            return o is None or o in {"http://" + h for h in hosts}

        def do_GET(self):
            if not self._ok():
                return self._send(403, {"error": "forbidden"})
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            num = lambda k: int(q[k]) if q.get(k, "").lstrip("-").isdigit() else None
            pur = q.get("purpose") if q.get("purpose") in ("quali", "race") else None
            try:
                if u.path == "/api/state":
                    seen["t"] = time.time()
                    age = round(time.time() - rx.last, 1) if rx.last else None
                    o = engine.state(pur)
                    o["send"] = sender.status() if sender else None
                    o["rx"] = dict(age=age, port=rx.last_port, open=sorted(list(rx.socks)), want=list(rx.ports), blocked=rx.blocked, game=rx.game, bad=rx.bad_format, errors=rx.errors, error=rx.error)
                    o["dir"], o["build"] = engine.dir, build
                    u_ = updater and updater[0]
                    o["app"] = dict(version=VERSION, repo=REPO, can=bool(u_ and u_.feed), auto=bool(u_ and u_.auto), ready=u_.ready if u_ else None, latest=u_.latest if u_ else None,
                                    newer=bool(u_ and u_.newer()), checked=u_.checked if u_ else None, error=u_.error if u_ else "", busy=u_.busy if u_ else "")
                    return self._send(200, o)
                if u.path == "/api/ping":
                    return self._send(200, {"app": "f1-setup-coach"})
                if u.path == "/api/corners":
                    return self._send(200, engine.compare(num("lap"), num("ref"), num("track"), pur))
                if u.path == "/api/history":
                    return self._send(200, engine.history(num("track"), q.get("car") or None))
                if u.path == "/api/road":
                    return self._send(200, engine.road(pur))
                if u.path == "/api/learned":
                    return self._send(200, engine.learned(q.get("car") or None))
                if u.path == "/api/style":
                    return self._send(200, engine.style({"eq": True, "ne": False}.get(q.get("kind"))))
                if u.path == "/api/map" and num("track") is not None:
                    return self._send(200, engine.shape(num("track")))
                if u.path == "/api/trace" and num("id") is not None:
                    return self._send(200, engine.store.trace(num("id")) or {})
                if u.path == "/api/drill":
                    return self._send(200, engine.drill(pur, num("track"), q.get("car") or None))
                name = "index.html" if u.path == "/" else u.path.lstrip("/")
                f = os.path.realpath(os.path.join(web_dir, name))
                if os.path.commonpath([f, os.path.realpath(web_dir)]) == os.path.realpath(web_dir) and os.path.isfile(f):
                    t = mimetypes.guess_type(f)[0] or "application/octet-stream"
                    t = "text/javascript" if f.endswith(".js") else t
                    with open(f, "rb") as h:
                        return self._send(200, h.read(), t + ("; charset=utf-8" if t.startswith("text/") else ""))
                return self._send(404, {"error": "not found"})
            except (BrokenPipeError, ConnectionError):
                pass
            except Exception as e:
                self._send(500, {"error": f"{type(e).__name__}: {e}"})

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            if not self._ok() or self.headers.get("X-Coach") != "1" or n > 20000:
                self.close_connection = True
                return self._send(403, {"error": "forbidden"})
            try:
                a = json.loads(self.rfile.read(n) or b"{}")
                if a.get("do") in ("seen", "wipe"):           # 자료를 보낸다는 알림을 확인함, 보낸 자료를 지움
                    if sender:
                        with engine.lock:             # 방금 끝난 랩을 적는 사이에 지워서 그 랩이 새 번호로 가지 않게
                            sender.seen() if a["do"] == "seen" else sender.wipe()
                    return self._send(200, {"ok": bool(sender)})
                if a.get("do") in ("update", "check", "auto"):
                    if not updater or not updater[0].feed:
                        return self._send(200, {"ok": False})
                    up, args = updater
                    if a["do"] == "auto":
                        up.set_auto(a.get("v") is True)
                        return self._send(200, {"ok": True})
                    if a["do"] == "check":
                        ok = up.look()
                    else:                                     # 받아 둔 것이 없으면 지금 받아서 바꾼다
                        if not up.staged():
                            up.look(True)
                        ok = up.launch(*args, "--no-window")
                    self._send(200, {"ok": ok, "error": up.error})
                    if ok and a["do"] == "update":
                        threading.Thread(target=on_quit, daemon=True).start()
                    return
                if a.get("do") == "quit":
                    self._send(200, {"ok": True})
                    threading.Thread(target=on_quit, daemon=True).start()
                    return
                r = engine.act(a)
                if r.get("ok") and a.get("do") == "pref" and a.get("k") == "udp":
                    rx.set_ports(ports_for(a["v"]))
                self._send(200, r)
            except (BrokenPipeError, ConnectionError):
                pass
            except Exception as e:
                self._send(500, {"error": f"{type(e).__name__}: {e}"})

    class S(ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = False

    srv = S(("127.0.0.1", port), H)
    srv.seen = seen
    return srv
