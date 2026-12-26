"""UDP 수신. 다른 프로그램(SimHub 등)이 쓰는 포트는 절대 빼앗지 않는다."""
import ctypes
import os
import select
import socket
import struct
import threading
import time

PORTS = (20777, 20778, 20779)
HOST = "127.0.0.1"


def valid_port(v):
    return isinstance(v, int) and not isinstance(v, bool) and 1024 <= v <= 65535


def ports_for(v):
    """설정값 → 들을 포트. 0이면 자동(세 포트 모두)."""
    return (v,) if valid_port(v) else PORTS


def udp_owners():
    """{포트: {프로세스 번호}} (윈도우 전용, 실패하면 None)"""
    try:
        api = ctypes.windll.iphlpapi
        size = ctypes.c_ulong(0)
        api.GetExtendedUdpTable(None, ctypes.byref(size), False, 2, 1, 0)
        for _ in range(4):
            buf = ctypes.create_string_buffer(size.value + 4096)
            size = ctypes.c_ulong(len(buf))
            if api.GetExtendedUdpTable(buf, ctypes.byref(size), False, 2, 1, 0) == 0:
                break
        else:
            return None
        n = struct.unpack_from("<I", buf, 0)[0]
        out = {}
        for i in range(n):
            _addr, port, pid = struct.unpack_from("<III", buf, 4 + 12 * i)
            out.setdefault(socket.ntohs(port & 0xFFFF), set()).add(pid)
        return out
    except Exception:
        return None


def process_names():
    """{프로세스 번호: 실행 파일 이름}"""
    class Entry(ctypes.Structure):
        _fields_ = [("size", ctypes.c_ulong), ("usage", ctypes.c_ulong), ("pid", ctypes.c_ulong),
                    ("heap", ctypes.c_size_t), ("module", ctypes.c_ulong), ("threads", ctypes.c_ulong),
                    ("parent", ctypes.c_ulong), ("pri", ctypes.c_long), ("flags", ctypes.c_ulong),
                    ("exe", ctypes.c_wchar * 260)]
    try:
        k = ctypes.windll.kernel32
        k.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
        h = ctypes.c_void_p(k.CreateToolhelp32Snapshot(2, 0))
        e = Entry()
        e.size = ctypes.sizeof(Entry)
        out = {}
        ok = k.Process32FirstW(h, ctypes.byref(e))
        while ok:
            out[e.pid] = e.exe
            ok = k.Process32NextW(h, ctypes.byref(e))
        k.CloseHandle(h)
        return out
    except Exception:
        return {}


class Receiver(threading.Thread):
    """여러 포트를 동시에 듣고, 같은 신호가 두 번 오면 하나만 넘긴다."""

    def __init__(self, sink, ports=PORTS):
        super().__init__(daemon=True, name="udp")
        self.sink, self.ports = sink, tuple(ports)
        self._want = None
        self.socks, self.blocked = {}, {}
        self.last = 0.0
        self.last_port = None
        self.count = self.errors = 0
        self.error = ""
        self.bad_format = None
        self.game = False
        self._seen = {}
        self._stop = threading.Event()

    def set_ports(self, ports):
        """듣는 포트를 바꾼다. 실제 교체는 수신 스레드가 한다."""
        self._want = tuple(ports)

    def _switch(self):
        want, self._want = self._want, None
        if want == self.ports:
            return
        self.ports = want
        for p in [p for p in self.socks if p not in want]:
            self.socks.pop(p).close()
        self.last, self.last_port, self.bad_format = 0.0, None, None
        self._seen = {}

    def _check(self):
        """내가 연 포트를 다른 프로그램도 열었으면 비켜 주고, 빈 포트는 연다."""
        own = udp_owners()
        names = process_names()
        low = {n.lower() for n in names.values()}
        self.game = any(n.startswith("f1_2") for n in low)
        simhub = "simhubwpf.exe" in low
        me = os.getpid()
        blocked = {}
        for p in self.ports:
            others = {i for i in (own or {}).get(p, ()) if i != me}
            # 자동일 때는 SimHub가 켜지는 중에도 20777을 미리 비워 둔다. 직접 정한 포트는 실제로 쓰일 때만 비킨다.
            busy = bool(others) or (p == 20777 and simhub and len(self.ports) > 1)
            if busy:
                blocked[p] = ", ".join(sorted({names.get(i, "다른 프로그램") for i in others})) or "SimHub"
                s = self.socks.pop(p, None)
                if s:
                    s.close()
            elif p not in self.socks:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                try:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 23)
                    s.bind((HOST, p))
                    s.setblocking(False)
                    self.socks[p] = s
                except OSError:
                    s.close()
                    blocked[p] = "다른 프로그램"
        self.blocked = blocked

    def run(self):
        nxt = 0.0
        while not self._stop.is_set():
            now = time.monotonic()
            if self._want is not None:
                self._switch()
                nxt = 0.0
            if now >= nxt:
                self._check()
                nxt = now + 2.0
            socks = list(self.socks.values())
            if not socks:
                time.sleep(0.3)
                continue
            try:
                ready, _, _ = select.select(socks, [], [], 0.5)
            except (OSError, ValueError):
                continue
            for s in ready:
                for _ in range(200):
                    try:
                        d = s.recv(4096)
                    except (BlockingIOError, OSError):
                        break
                    self._one(d, s)

    def _one(self, d, s):
        if len(d) < 29:
            return
        fmt = d[0] | d[1] << 8
        if fmt != 2026:
            if 2018 <= fmt <= 2030:
                self.bad_format = fmt
                self.last = time.time()
            return
        self.bad_format = None
        k = d[6:29]                              # 종류+세션+시간+프레임이 같으면 같은 신호
        if d[6] in (0, 2, 5, 6, 7, 13):
            if self._seen.get(d[6]) == k:
                return
            self._seen[d[6]] = k
        self.last = time.time()
        self.count += 1
        try:
            self.last_port = s.getsockname()[1]
        except OSError:
            pass
        try:
            self.sink(d)
        except Exception as e:                   # 한 신호가 이상해도 계속 받는다
            self.errors += 1
            self.error = f"{type(e).__name__}: {e}"

    def stop(self):
        self._stop.set()
        self.join(2)
        for s in self.socks.values():
            s.close()
        self.socks = {}
