from __future__ import annotations

import copy
import hashlib
import json
import os
import tempfile
import uuid
from pathlib import Path

VERSION = "doscoi-core-v3-bound-source-gaps"


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def file_digest(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def write_bytes(path,raw):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix='.doscoi-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".doscoi-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def defaults():
    from app.runtimes.specs import defaults as runtime_defaults
    return {
        "schema_version": 1, "name": "Untitled", "source_language": "English",
        "target_language": "Japanese", "inputs": [], "input_folder": "",
        "output_folder": "translated", "state_folder": "state", "format": "auto",
        "adapter": "generic", "style": "Clear and faithful", "instructions": "",
        "ui_language": "ja", "glossary": {},
        "project_id":"", "terminology":{"enabled":True,"entries":[]},
        "validation_enforced":True,
        "output_policy":{"default_mode":"validated"},
        'benchmark':{'engines':{},'repeats':3},
        "engine": {
            "backend": "Strata", "endpoint": "http://127.0.0.1:8080/v1",
            "model": "", "api_key_env": "DOSCOI_API_KEY", "temperature": 0.1,
            "top_p": 0.95, "context_length": 8192, "max_tokens": 2048,
            "batch_size": 1, "timeout": 180, "retries": 2, "concurrency": 1,
            "system_prompt": "You are a professional translator. Preserve meaning and protected syntax.",
            "user_template": "Translate from {source_language} to {target_language}. Style: {style}.\n{instructions}\n{packet}",
            "structured_output": True, "thinking": "disabled", "model_revision": "",
            "include_neighbors": False, "protect_syntax": True,
            "runtime":runtime_defaults(),
            "plamo":{"mode":"native","form":"plain","model_path":"","model_sha256":"","runner":"","seed":652410,"repeat_penalty":1.0},
            "input_cost_per_million": None, "output_cost_per_million": None,
        },
        "rag": {"enabled": False, "embedding_model": "local-hash-512",
                "embedding_endpoint": "http://127.0.0.1:11434", "chunk_size": 900,
                "chunk_overlap": 120, "top_k": 4, "threshold": 0.12, "documents": []},
        "validators": {"enabled": ["empty", "placeholders", "tags", "controls", "escapes",
                                   "numbers", "comparisons", "unchanged", "terminology"],
                       "max_chars": 0, "min_chars": 0, "max_lines": 0,
                       "preserve_newlines": False, "forbidden": [], "proper_names": [],
                       "variants": {}, "custom": [],"severities":{},
                       "number_mode":"digits", "comparison_mode":"strict", "tag_scope":False},
        "reviewer": {"backend": "disabled", "mode": "violations", "max_repairs": 1,
                     'risk_threshold':35,'risk_history_source_hashes':[],
                     "protocol":"doscoi-review-v1",
                     "sample_rate": 0.1, "engine": {}, "external_enabled": False,
                     "paid_enabled": False, "full_review_enabled": False},
        "permissions": {"external_enabled": False, "paid_enabled": False},
    }


def merge(base, patch):
    result = copy.deepcopy(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


class Project:
    def __init__(self, data=None, path=None):
        self.data = merge(defaults(), data or {})
        self.path = Path(path).resolve() if path else None
        self.validate()

    @classmethod
    def load(cls, path):
        from app.core.input_policy import read_text,MAX_CONFIG_BYTES
        return cls(json.loads(read_text(path,MAX_CONFIG_BYTES)), path)

    @classmethod
    def new(cls,path=None,inherit_engine=None):
        data=defaults()
        data['validators']['enabled'].append('source_syntax')
        data['reviewer']['protocol']='doscoi-review-v3'
        ident=uuid.uuid4().hex
        data.update(project_id=ident,state_folder=f'private/{ident}/state',output_folder=f'private/{ident}/output')
        if inherit_engine:
            for key in ('backend','endpoint','model','model_revision','api_key_env','timeout','context_length','max_tokens','thinking'):
                if key in inherit_engine:data['engine'][key]=copy.deepcopy(inherit_engine[key])
            if inherit_engine.get('backend')=='PLaMo Dedicated Backend':
                for key in ['model_path','model_sha256','runner']:
                    data['engine']['plamo'][key]=inherit_engine.get('plamo',{}).get(key,'')
        return cls(data,path)

    def relocated_data(self):
        data=copy.deepcopy(self.data)
        data['inputs']=[str(self.resolve(p)) for p in data['inputs']]
        if data['input_folder']:data['input_folder']=str(self.resolve(data['input_folder']))
        for doc in data['rag']['documents']:doc['path']=str(self.resolve(doc['path']))
        return data

    def save_as(self,path):
        from app.core.input_policy import project_document
        if Path(path).resolve()!=self.path and project_document(path) is not None:raise ValueError('Cannot overwrite another project settings file')
        data=self.relocated_data()
        data['state_folder']=str(self.state)
        data['output_folder']=str(self.resolve(data['output_folder']))
        result=Project(data,path)
        result.save()
        return result

    def duplicate(self,path):
        if Path(path).exists():raise ValueError('Choose a new project filename for a duplicate')
        result=Project.new(path)
        data=self.relocated_data()
        for key in ('project_id','state_folder','output_folder'):data[key]=result.data[key]
        data['permissions']=defaults()['permissions']
        data['reviewer'].update(backend='disabled',external_enabled=False,paid_enabled=False,full_review_enabled=False,cli_enabled=False)
        result=Project(data,path)
        if result.state==self.state or result.resolve(data['output_folder'])==self.resolve(self.data['output_folder']):
            raise ValueError('A duplicate must use independent state/output folders')
        result.save()
        return result

    @property
    def root(self):
        return self.path.parent if self.path else Path.cwd()

    def resolve(self, path):
        return (self.root / path).resolve()

    @property
    def state(self):
        return self.resolve(self.data["state_folder"])

    def validate(self):
        d = self.data
        if d["schema_version"] != 1:
            raise ValueError("Unsupported project schema")
        e, r = d["engine"], d["rag"]
        from app.validators.engine import RULES,SEVERITIES
        v=d['validators']
        if set(v['enabled'])-set(RULES):raise ValueError('Unknown Validator selected')
        if d['output_policy']['default_mode'] not in {'validated','draft','review'}:raise ValueError('Unknown default output mode')
        if v['number_mode'] not in {'digits','equivalent'} or v['comparison_mode'] not in {'strict','equivalent'}:raise ValueError('Unknown Validator equivalence mode')
        if any(x not in SEVERITIES for x in v['severities'].values()):raise ValueError('Unknown Validator severity')
        if any(c.get('category','Mandatory') not in {'Mandatory','Preferred','Forbidden','Contextual'} for c in d['terminology']['entries']):raise ValueError('Unknown term category')
        for key in ("context_length", "max_tokens", "timeout", "batch_size", "concurrency"):
            if not isinstance(e[key], (int, float)) or e[key] <= 0:
                raise ValueError(f"{key} must be positive")
        if not 0 <= e["retries"] <= 10 or not 0 <= d["reviewer"]["max_repairs"] <= 5:
            raise ValueError("Retry/repair limits out of range")
        if not 0<=d['reviewer']['risk_threshold']<=100:raise ValueError('Risk priority threshold must be 0–100')
        if e['plamo']['mode'] not in {'native','terminology','context','external'}:raise ValueError('Unknown dedicated assistance mode')
        if e['plamo']['form'] not in {'plain','polite'}:raise ValueError('Unknown Japanese translation form')
        if not 0 <= e["temperature"] <= 2 or not 0 < e["top_p"] <= 1:
            raise ValueError("Invalid sampler settings")
        if not 0 <= r["chunk_overlap"] < r["chunk_size"] or r["top_k"] < 1:
            raise ValueError("Require 0 <= overlap < chunk size; top_k >= 1")
        if not -1 <= r["threshold"] <= 1:
            raise ValueError("Similarity threshold must be -1..1")
        from app.adapters.files import ADAPTERS
        if d["adapter"] not in ADAPTERS:
            raise ValueError("Unknown adapter")
        # Secret values never belong in a readable project or its history.
        def check(obj):
            if isinstance(obj, dict):
                for key, value in obj.items():
                    if key in {"glossary", "variants"}:
                        # These dictionaries contain linguistic terms, e.g. "token" → "トークン".
                        continue
                    if key.lower() in {"api_key", "apikey", "authorization", "password", "token"} and value:
                        raise ValueError("Use an environment variable for credentials")
                    check(value)
            elif isinstance(obj, list):
                for value in obj:
                    check(value)
        check(d)

    def save(self, path=None):
        self.validate()
        target = Path(path).resolve() if path else self.path
        if target is None:
            raise ValueError("Choose a project file first")
        from app.core.input_policy import reject_foreign_project
        reject_foreign_project(target,self.data.get('project_id',''))
        protected = [self.resolve(p) for p in self.data["inputs"]]
        protected.extend(self.resolve(doc["path"]) for doc in self.data["rag"]["documents"])
        if target in protected:
            raise ValueError("Project settings cannot overwrite source/reference files")
        if self.data["input_folder"] and target.exists() and target != self.path and target.is_relative_to(self.resolve(self.data["input_folder"])):
            raise ValueError("Choose a new project filename outside existing source files")
        write_json(target, self.data)
        self.path = target

    def fingerprint(self):
        return self.generation_fingerprint()

    def generation_fingerprint(self):
        d = self.relocated_data()
        runtime=d['engine'].pop('runtime',{})
        if runtime.get('mode')=='studio_managed':
            d['engine']['runtime_inference']={k:runtime.get(k) for k in ['kind','model_file','alias','context_size','gpu_layers','parallel','threads','batch_size','flash_attention','jinja','prefill_assistant','chat_template','extra_args']}
        if d['engine']['backend']!='PLaMo Dedicated Backend':d['engine'].pop('plamo',None)
        for key in ("name", "ui_language", "output_folder", "state_folder", "permissions",'validators','reviewer','validation_enforced','benchmark','engine_connections','reviewer_engine_connections','output_policy'):
            d.pop(key, None)
        # Credentials and their values are deliberately excluded; all substantive rules are included.
        for doc in d["rag"]["documents"]:
            if doc.get("enabled", True):
                doc["content_sha256"] = file_digest(self.resolve(doc["path"]))
        return digest({"version": VERSION, "project": d})

    def validation_fingerprint(self):
        return digest({'validators':self.data['validators'],'glossary':self.data['glossary'],
                       'terminology':self.data['terminology'],'adapter':self.data['adapter'],'version':'validator-014'})
