from pathlib import Path
import copy,hashlib,ipaddress,json,re,subprocess,threading
from urllib.parse import urlsplit

def defaults():
    return {'mode':'external','kind':'llama.cpp','executable':'','model_file':'','host':'127.0.0.1','port':8081,
     'alias':'','context_size':16384,'gpu_layers':999,'parallel':1,'threads':0,'batch_size':512,
     'flash_attention':'auto','jinja':True,'prefill_assistant':True,'chat_template':'','extra_args':[],
     'startup_timeout':180,'stop_timeout':10,'exit_policy':'ask','allow_unverified_models':True}

def origin(config):
    host=config['host'];return 'http://'+('['+host+']' if ':' in host else host)+':'+str(config['port'])

def endpoint_key(url):
    parts=urlsplit(url);host=parts.hostname or ''
    if host in {'localhost','127.0.0.1','::1'}:host='loopback'
    return f'{parts.scheme}://{host}:{parts.port or (443 if parts.scheme=="https" else 80)}'

def validate(config):
    if config['mode'] not in {'external','studio_managed','backend_managed'}:raise ValueError('Unknown runtime management mode')
    if config['exit_policy'] not in {'stop','keep','ask'}:raise ValueError('Unknown runtime exit policy')
    if config['mode']!='studio_managed':return
    if config['host'] not in {'127.0.0.1','::1','localhost'}:raise ValueError('Studio-managed runtimes support loopback hosts only; use External for independently managed network servers')
    if not isinstance(config['port'],int) or not 1<=config['port']<=65535:raise ValueError('Port must be 1–65535')
    if not config['alias'].strip():raise ValueError('Set a model alias')
    if any(c in config['alias'] for c in '\x00\r\n'):raise ValueError('Model alias must be a literal single-line value')
    for key in ['context_size','parallel','batch_size','startup_timeout','stop_timeout']:
        if not isinstance(config[key],(int,float)) or config[key]<=0:raise ValueError(key+' must be positive')
    if config['threads']<0 or config['gpu_layers']<0:raise ValueError('Threads/GPU layers must be nonnegative; 0 threads uses runtime default')
    if config['flash_attention'] not in {'on','off','auto'}:raise ValueError('Unknown Flash Attention mode')
    for key in ['executable','model_file']:
        if not Path(config[key]).is_absolute():raise ValueError('Choose an absolute local path: '+key)
        if not Path(config[key]).is_file():raise ValueError('File not found: '+key)
    if not isinstance(config['extra_args'],list) or any(not isinstance(a,str) or '\x00' in a or '\n' in a or '\r' in a for a in config['extra_args']):raise ValueError('Extra arguments must be literal single-line strings')

_inspections={};_hashes={};_lock=threading.Lock()
def file_hash(path):
    path=Path(path).resolve();stat=path.stat();key=(str(path),stat.st_size,stat.st_mtime_ns)
    with _lock:
        if key not in _hashes:
            with path.open('rb') as stream:_hashes[key]=hashlib.file_digest(stream,'sha256').hexdigest()
        return _hashes[key]

def inspect(executable):
    path=Path(executable).resolve()
    if not path.is_file():raise ValueError('Runtime executable not found')
    stat=path.stat();key=(str(path),stat.st_size,stat.st_mtime_ns)
    if key in _inspections:return copy.deepcopy(_inspections[key])
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
    outputs=[]
    for argument in ['--version','--help']:
        result=subprocess.run([str(path),argument],capture_output=True,timeout=20,creationflags=flags)
        outputs.append((result.stdout+result.stderr)[:2*1024*1024].decode('utf-8',errors='replace'))
    options=set();groups=[]
    for line in outputs[1].splitlines():
        if re.match(r'^\s*-[A-Za-z-]',line):
            flags=re.findall(r'(?<!\w)(--[\w-]+|-[A-Za-z][\w-]*)(?=[\s,=]|$)',line);options.update(flags);groups.append(flags)
    data={'executable':str(path),'version':outputs[0].strip(),'help':outputs[1],'options':sorted(options),'option_groups':groups}
    _inspections[key]=data;return copy.deepcopy(data)

class LlamaCpp:
    test_only=False
    def command(self,config,inspection=None):
        validate(config);info=inspection or inspect(config['executable']);supported=set(info['options'])
        pairs=[('--model',config['model_file']),('--host',config['host']),('--port',config['port']),('--alias',config['alias']),
          ('--ctx-size',config['context_size']),('--gpu-layers',config['gpu_layers']),('--parallel',config['parallel']),
          ('--batch-size',config['batch_size']),('--flash-attn',config['flash_attention'])]
        if config['threads']:pairs.append(('--threads',config['threads']))
        if config['chat_template']:pairs.append(('--chat-template',config['chat_template']))
        args=[str(Path(config['executable']).resolve())]
        for flag,value in pairs:
            if flag not in supported:raise ValueError('Selected executable does not document option '+flag)
            args.extend([flag,str(value)])
        for flag in ['--jinja' if config['jinja'] else '--no-jinja','--prefill-assistant' if config['prefill_assistant'] else '--no-prefill-assistant']:
            if flag not in supported:raise ValueError('Selected executable does not document option '+flag)
            args.append(flag)
        forbidden={'--model','-m','--host','--port','--alias','-a','--ctx-size','-c','--gpu-layers','--n-gpu-layers','-ngl','--parallel','-np','--batch-size','-b','--threads','-t','--flash-attn','-fa','--jinja','--no-jinja','--prefill-assistant','--no-prefill-assistant','--chat-template',
          '--rpc','--model-url','--hf-repo','-hf','--hf-file','--hf-token','--api-key','--api-key-file','--ssl-key-file','--ssl-cert-file','--log-file'}
        for group in info.get('option_groups',[]):
            if any(flag in forbidden for flag in group):forbidden.update(group)
        for value in config['extra_args']:
            if re.search(r'(?i)(?:https?|ftp|hf)://',value):raise ValueError('Remote download/network arguments require an independently managed runtime')
            if value.startswith('-') and not re.fullmatch(r'-\d+(?:\.\d+)?',value):
                flag=value.split('=',1)[0]
                if flag in forbidden or flag.startswith(('--hf-','-hf')) or 'url' in flag.lower():raise ValueError('Use a dedicated field or external runtime for option '+flag)
                if flag not in supported:raise ValueError('Undocumented runtime option '+flag)
        return args+config['extra_args']

DRIVERS={'llama.cpp':LlamaCpp()}
def register_runtime(name,driver):
    if name in DRIVERS:raise ValueError('Runtime already registered')
    DRIVERS[name]=driver

def export_profile(config,name,shareable=True):
    if any(re.search(r'(?i)(?:--(?:api-key(?:-file)?|hf-token)|authorization\s*:|bearer\s+)',arg) for arg in config.get('extra_args',[])):raise ValueError('Runtime Profile cannot contain credential arguments')
    value={key:copy.deepcopy(config.get(key,value)) for key,value in defaults().items()}
    if shareable:value.update(executable='',model_file='',extra_args=[],host='127.0.0.1',chat_template='')
    return {'schema_version':1,'runtime_profile':True,'name':name,'shareable':shareable,'runtime':value}

def import_profile(payload):
    if set(payload)!={'schema_version','runtime_profile','name','shareable','runtime'} or payload['schema_version']!=1 or payload['runtime_profile'] is not True:raise ValueError('Invalid Runtime Profile')
    config=defaults();unknown=set(payload['runtime'])-set(config)
    if unknown:raise ValueError('Unknown runtime profile fields: '+str(sorted(unknown)))
    config.update(copy.deepcopy(payload['runtime']))
    return config
