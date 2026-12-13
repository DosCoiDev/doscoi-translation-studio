from pathlib import Path
import contextlib,copy,csv,hashlib,json,os,secrets,socket,subprocess,threading,time,uuid
import psutil
from app.core.config import digest,write_json
from app.vendor.brigand.local_runtime import StateLock
from app.runtimes.specs import defaults,validate,origin,endpoint_key,DRIVERS,file_hash
from app.runtimes.connection import probe

def runtime_home():return Path(os.environ.get('DOSCOI_RUNTIME_HOME') or Path(__file__).resolve().parents[2]/'private/runtime-manager')

def resources():
    result={'gpu':None,'ram_used_bytes':psutil.virtual_memory().used,'ram_total_bytes':psutil.virtual_memory().total}
    try:
        p=subprocess.run(['nvidia-smi','--query-gpu=name,memory.total,memory.used,utilization.gpu','--format=csv,noheader,nounits'],capture_output=True,text=True,timeout=3,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        rows=list(csv.reader(p.stdout.splitlines()))
        if rows:
            name,total,used,util=[x.strip() for x in rows[0]];result['gpu']={'name':name,'total_mib':int(total),'used_mib':int(used),'free_mib':int(total)-int(used),'utilization':int(util),'scope':'whole device, includes other applications'}
    except (OSError,ValueError,subprocess.SubprocessError):pass
    return result

def memory_warning(config,info):
    gpu=info.get('gpu');path=Path(config.get('model_file',''))
    if gpu and path.is_file() and config.get('gpu_layers',0)>0 and gpu['free_mib']<path.stat().st_size/1024**2:
        return 'Free VRAM is below model file size. This is only a warning, not a precise requirement estimate; context/KV/offload and other processes matter. Choose context/GPU layers or explicitly release an unneeded model.'
    return ''

class OwnershipError(RuntimeError):pass
class BusyError(RuntimeError):pass

class RuntimeManager:
    def __init__(self,root=None):
        self.root=Path(root or runtime_home());self.session=uuid.uuid4().hex;self.processes={};self._cancel=threading.Event()
    def _records(self):
        path=self.root/'records.json';return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    def records(self):
        # Writers atomically replace records.json. Read-only GUI observations must
        # remain available while a long model operation holds the mutation lock.
        return self._records()
    def _save_record(self,ident,value):
        self.root.mkdir(parents=True,exist_ok=True)
        with StateLock(self.root):
            records=self._records();records[ident]=value;write_json(self.root/'records.json',records)
    def key(self,config):
        value={k:v for k,v in config.items() if k not in {'mode','exit_policy','startup_timeout','stop_timeout','allow_unverified_models'}}
        for key in ['executable','model_file']:
            p=Path(value[key]).resolve();value[key]=str(p)
            if p.is_file():value[key+'_stat']=[p.stat().st_size,p.stat().st_mtime_ns]
        return digest(value)[:24]
    def identity(self,record):
        try:
            p=psutil.Process(record['pid'])
            return p.is_running() and abs(p.create_time()-record['create_time'])<.01 and str(Path(p.exe()).resolve()).casefold()==record['process_exe'].casefold() and digest(p.cmdline())==record['command_hash'] and p.environ().get('DOSCOI_RUNTIME_OWNER')==record['owner_token']
        except (psutil.Error,KeyError,OSError):return False
    def _metadata(self,process,token):
        p=psutil.Process(process.pid)
        return {'pid':process.pid,'create_time':p.create_time(),'process_exe':str(Path(p.exe()).resolve()),'command_hash':digest(p.cmdline()),'owner_token':token,'owner_session':self.session}
    def public(self,record):return {k:v for k,v in record.items() if k not in {'owner_token'}}
    def status(self,config,engine,permissions=None):
        config={**defaults(),**config};record=self.records().get(self.key(config)) if config['mode']=='studio_managed' else None
        result={'owner':'EXTERNAL','pid':None,'server_state':'EXTERNAL','model_state':'UNKNOWN','connection_state':'UNKNOWN','readiness':'NOT_READY','usable':False,'last_error':'','model_file_detected':Path(config['model_file']).is_file(),'resources':resources()}
        if record:
            result.update(self.public(record));result['owner']='STUDIO_VERIFIED' if self.identity(record) else 'UNKNOWN_OR_EXITED'
            if not self.identity(record):
                result.update(server_state='ERROR' if record.get('state') not in {'STOPPED','CANCELLED'} else 'STOPPED',last_error=record.get('last_error') or 'Owned process exited or identity no longer matches')
                return result
        try:
            if record and (endpoint_key(record['origin'])!=endpoint_key(engine['endpoint']) or record['model_alias']!=engine['model']):
                raise ValueError('Runtime endpoint/model does not match the selected backend connection')
            observed=probe(engine,permissions);result.update(observed)
            if record:result['server_state']='RUNNING';result['owner']='STUDIO_VERIFIED'
        except Exception as error:result.update(server_state=record.get('state','UNKNOWN') if record else 'STOPPED',connection_state='UNAVAILABLE',last_error=str(error))
        if result.get('usable'):result['readiness']='READY' if result.get('verified') else 'UNKNOWN'
        else:result['readiness']='NOT_READY'
        return result
    def command(self,config):
        if config['mode']!='studio_managed':raise ValueError('Server start is available only in Studio Managed mode')
        driver=DRIVERS.get(config['kind'])
        if driver is None:raise ValueError('No registered lifecycle driver for this runtime')
        return driver.command(config)
    def start(self,config,engine,permissions=None,emit=lambda v:None,cancel=None):
        config={**defaults(),**config};args=self.command(config);ident=self.key(config)
        from app.runtimes.connection import protocol
        if protocol(engine)=='ollama':raise ValueError('llama.cpp lifecycle does not host the Ollama protocol; use backend-managed Ollama or an OpenAI/native backend')
        if cancel is None:self._cancel.clear();cancel=self._cancel
        self.root.mkdir(parents=True,exist_ok=True)
        with StateLock(self.root):
            records=self._records();old=records.get(ident)
            if old and self.identity(old):raise ValueError('This Studio runtime is already running; select it instead of starting another')
            family=socket.AF_INET6 if ':' in config['host'] else socket.AF_INET
            with socket.socket(family) as test:
                try:test.bind((config['host'],config['port']))
                except OSError:raise RuntimeError('Port is occupied. Choose another port or connect using External Runtime; the existing process was not stopped') from None
            folder=self.root/'logs'/ident/uuid.uuid4().hex;folder.mkdir(parents=True);token=secrets.token_hex(24)
            env={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT','CUDA_VISIBLE_DEVICES','SYSTEMDRIVE'}};env['DOSCOI_RUNTIME_OWNER']=token
            flags=getattr(subprocess,'CREATE_NO_WINDOW',0)|getattr(subprocess,'CREATE_NEW_PROCESS_GROUP',0)
            try:
                with (folder/'stdout.log').open('ab',buffering=0) as stdout,(folder/'stderr.log').open('ab',buffering=0) as stderr:
                    process=subprocess.Popen(args,stdout=stdout,stderr=stderr,cwd=str(folder),env=env,shell=False,creationflags=flags)
            except OSError as error:
                (folder/'stderr.log').write_text(str(error),encoding='utf-8')
                records[ident]={'id':ident,'pid':None,'state':'ERROR','origin':origin(config),'model_alias':config['alias'],'config':copy.deepcopy(config),'args':args,'log_folder':str(folder),'last_error':str(error)}
                write_json(self.root/'records.json',records)
                raise
            self.processes[ident]=process
            try:identity=self._metadata(process,token)
            except Exception:
                if process.poll() is None:process.terminate();process.wait(timeout=10)
                failed={'id':ident,'pid':process.pid,'state':'ERROR','origin':origin(config),'model_alias':config['alias'],'config':copy.deepcopy(config),'args':args,'log_folder':str(folder),'last_error':'Runtime exited before identity was established; exit code '+str(process.poll())}
                records[ident]=failed;write_json(self.root/'records.json',records)
                raise RuntimeError('Runtime exited before process identity could be established; inspect startup logs') from None
            record={**identity,'id':ident,'state':'STARTING','origin':origin(config),'model_alias':config['alias'],'config':copy.deepcopy(config),'args':args,'log_folder':str(folder),'last_error':'','model_sha256':file_hash(config['model_file'])}
            records[ident]=record;write_json(self.root/'records.json',records)
        emit({'event':'runtime_starting','runtime':self.public(record)})
        start=time.monotonic()
        try:
            while time.monotonic()-start<config['startup_timeout']:
                if cancel.is_set():raise InterruptedError('Startup cancelled')
                if process.poll() is not None:raise RuntimeError('Runtime exited during startup, exit code '+str(process.returncode))
                try:
                    from app.backends.http import Transport
                    health=Transport(origin(config),timeout=1).call('/health')
                    if health.get('status')=='ok':
                        state=probe(engine,permissions)
                        if state.get('usable') and state.get('verified'):
                            record.update(state='RUNNING',last_error='');self._save_record(ident,record)
                            return {'runtime':self.public(record),'connection':state}
                        record['last_error']=state.get('error') or state.get('warning') or 'Model readiness could not be verified'
                    else:record['last_error']='Server health reports '+str(health.get('status','UNKNOWN'))+'; model is not ready'
                except Exception as error:record['last_error']=str(error)
                time.sleep(.2)
            raise TimeoutError('Runtime startup timed out: '+record['last_error'])
        except Exception as error:
            # The retained Popen handle identifies only the child created here.
            if process.poll() is None:process.terminate();process.wait(timeout=config['stop_timeout'])
            record.update(state='CANCELLED' if isinstance(error,InterruptedError) else 'ERROR',last_error=str(error));self._save_record(ident,record)
            emit({'event':'runtime_start_failed','runtime':self.public(record)})
            raise
    def cancel_start(self):self._cancel.set()
    def _active_leases(self,url,model=None):
        path=self.root/'leases.json';leases=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        active=[]
        for key,item in leases.items():
            try:
                p=psutil.Process(item['pid']);alive=abs(p.create_time()-item['create_time'])<.01
            except psutil.Error:alive=False
            if alive and any(endpoint_key(e['endpoint'])==endpoint_key(url) and (model is None or e['model']==model) for e in item['engines']):active.append(key)
        return active
    def stop(self,ident,confirmed=False):
        if not confirmed:raise PermissionError('Confirm the exact Studio-owned process before stopping')
        self.root.mkdir(parents=True,exist_ok=True)
        with StateLock(self.root):
            record=self._records().get(ident)
            if not record or not self.identity(record):raise OwnershipError('Process ownership cannot be verified; no signal sent')
            if self._active_leases(record['origin']):raise BusyError('Runtime is in use by a Studio translation/reviewer operation; stop the operation and wait for checkpointing first')
            record['state']='STOPPING';records=self._records();records[ident]=record;write_json(self.root/'records.json',records)
        try:
            process=psutil.Process(record['pid'])
            # Revalidate immediately before signal to defend against stale registry/PID reuse.
            if not self.identity(record):raise OwnershipError('Process identity changed; no signal sent')
            process.terminate()
            try:process.wait(timeout=record['config']['stop_timeout'])
            except psutil.TimeoutExpired:
                if not self.identity(record):raise OwnershipError('Identity changed during stop; no forced signal sent')
                process.kill();process.wait(timeout=5)
        except Exception as error:
            record.update(state='ERROR',last_error='Stop failed: '+str(error));self._save_record(ident,record)
            raise
        record.update(state='STOPPED',last_error='');self._save_record(ident,record)
        return {'runtime':self.public(record),'stop_method':'OS termination of verified direct child (no undocumented shutdown API)'}
    def restart(self,config,engine,confirmed=False,**kwargs):
        ident=self.key(config);self.stop(ident,confirmed);return self.start(config,engine,**kwargs)
    def logs(self,ident):
        record=self.records().get(ident)
        if not record:return ''
        text=[]
        for name in ['stdout.log','stderr.log']:
            path=Path(record['log_folder'])/name
            if path.is_file():
                with path.open('rb') as stream:stream.seek(max(0,path.stat().st_size-65536));text.append(name+'\n'+stream.read().decode('utf-8',errors='replace'))
        return '\n'.join(text)
    def model_operation(self,engine,operation,confirmed=False):
        from app.runtimes.connection import model_operation
        self.root.mkdir(parents=True,exist_ok=True)
        with StateLock(self.root):
            if self._active_leases(engine['endpoint'],engine['model']):raise BusyError('This model is in use by a Studio translation/reviewer operation')
            return model_operation(engine,operation,confirmed)

@contextlib.contextmanager
def usage_lease(engines,root=None):
    manager=RuntimeManager(root);manager.root.mkdir(parents=True,exist_ok=True);key=uuid.uuid4().hex;path=manager.root/'leases.json';p=psutil.Process()
    with StateLock(manager.root):
        for record in manager._records().values():
            if record.get('state') in {'STARTING','STOPPING'} and manager.identity(record) and any(endpoint_key(e['endpoint'])==endpoint_key(record['origin']) for e in engines):raise BusyError('Runtime is starting or stopping; no inference was scheduled')
        leases=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {};leases[key]={'pid':p.pid,'create_time':p.create_time(),'engines':[{'endpoint':e['endpoint'],'model':e['model']} for e in engines]};write_json(path,leases)
    try:yield
    finally:
        with StateLock(manager.root):
            leases=json.loads(path.read_text(encoding='utf-8'));leases.pop(key,None);write_json(path,leases)
