"""Game-independent localhost transport, durable state and GPU sampling.
Extracted unchanged from the already tested local client; no provider fallback.
"""
import json,os,sqlite3,subprocess,threading,time
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request,build_opener,ProxyHandler,HTTPRedirectHandler
from urllib.error import HTTPError,URLError
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise ValueError('Redirect refused; localhost only')

class StateLock:
    """OS releases this lock on interruption/crash; no stale PID-file deletion."""
    def __init__(self,state):self.path=state/'.client.lock';self.file=None
    def __enter__(self):
        self.path.parent.mkdir(parents=True,exist_ok=True);self.file=self.path.open('a+b')
        if self.path.stat().st_size==0:self.file.write(b'0');self.file.flush()
        self.file.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(self.file.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as e:
            self.file.close();raise ValueError('Another client is using this state directory') from e
        return self
    def __exit__(self,*args):self.file.close()

class LocalAPI:
    def __init__(self,base='http://127.0.0.1:8080',timeout=180):
        u=urlparse(base)
        if u.scheme!='http' or u.hostname not in ('127.0.0.1','::1','localhost') or u.username or u.password or u.query or u.fragment or u.path not in ('','/'):
            raise ValueError('Only a localhost HTTP origin is allowed')
        self.base=base.rstrip('/');self.timeout=timeout
        self.opener=build_opener(ProxyHandler({}),NoRedirect())
    def call(self,path,payload=None):
        req=Request(self.base+path,data=None if payload is None else json.dumps(payload,ensure_ascii=False).encode('utf-8'),headers={'Content-Type':'application/json'})
        try:
            with self.opener.open(req,timeout=self.timeout) as r:return json.load(r)
        except HTTPError as e:
            raise RuntimeError(f'HTTP {e.code}: '+e.read(2048).decode('utf-8','replace')) from e
    def read_retry(self,path,payload=None):
        for attempt in range(3):
            try:return self.call(path,payload)
            except (OSError,RuntimeError,URLError):
                if attempt==2:raise
                time.sleep(.5*(attempt+1))

class GPU:
    def __init__(self):self.samples=[];self.stop=threading.Event();self.thread=None
    def __enter__(self):
        def poll():
            while not self.stop.is_set():
                try:
                    raw=subprocess.check_output(['nvidia-smi','--query-gpu=index,memory.used,memory.total,utilization.gpu','--format=csv,noheader,nounits'],timeout=4,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)).decode()
                    for line in raw.splitlines():
                        index,used,total,util=map(int,line.split(','));self.samples.append({'time':time.time(),'gpu':index,'used_mib':used,'total_mib':total,'util_percent':util})
                except (OSError,ValueError,subprocess.SubprocessError):pass
                self.stop.wait(1)
        self.thread=threading.Thread(target=poll,daemon=True);self.thread.start();return self
    def __exit__(self,*exc):self.stop.set();self.thread.join(timeout=5)

def connect(path):
    path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path);db.execute('PRAGMA journal_mode=WAL');db.execute('PRAGMA synchronous=FULL')
    db.execute('CREATE TABLE IF NOT EXISTS translations (key TEXT PRIMARY KEY,id TEXT NOT NULL,row_json TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS attempts (n INTEGER PRIMARY KEY,started REAL,elapsed REAL,ids TEXT,status TEXT,details TEXT)')
    db.execute('CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY,value TEXT)');db.commit();return db
