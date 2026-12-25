"""강제로 닫힌 프로그램이 보조 파일(-shm)을 붙잡고 있어도 기록을 열고 쓸 수 있는지"""
import sys, os, tempfile, sqlite3, subprocess, time; sys.path[:0] = ['.']
from coach.store import Store
d = tempfile.mkdtemp(); p = os.path.join(d, 'coach.db')
c = sqlite3.connect(p); c.execute('pragma journal_mode=wal'); c.execute('create table if not exists prefs(k text primary key, v text)'); c.execute("insert into prefs values('count','3')"); c.commit()
c.execute('pragma wal_checkpoint'); open(d + '/shm', 'wb').write(open(p + '-shm', 'rb').read()); c.close()
open(p + '-shm', 'wb').write(open(d + '/shm', 'rb').read()); open(p + '-wal', 'wb').close()
h = subprocess.Popen([sys.executable, '-c', "import mmap,msvcrt,sys,time;f=open(sys.argv[1],'r+b');m=mmap.mmap(f.fileno(),0);f.seek(123);msvcrt.locking(f.fileno(),2,5);f.seek(128);msvcrt.locking(f.fileno(),2,1);print('ok',flush=True);time.sleep(60)", p + '-shm'], stdout=subprocess.PIPE); h.stdout.readline()
try:
    try: x = sqlite3.connect(p, timeout=1); x.execute('pragma journal_mode=wal'); x.execute('select * from prefs').fetchall(); print('예전 방식: 열림')
    except sqlite3.OperationalError as e: print('예전 방식:', e)
    finally: x.close()
    s = Store(p); assert s._q('select v from prefs') == [('3',)]; s._x("insert into prefs values('udp','20999')"); s.db.close()
    s = Store(p); assert len(s._q('select v from prefs')) == 2; s.db.close(); print('모두 통과')
finally: h.kill()
