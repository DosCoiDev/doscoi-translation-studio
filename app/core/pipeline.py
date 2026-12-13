from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
import json
import threading
import time
import uuid
from pathlib import Path

from app.adapters.files import adapter_for, export_files
from app.backends.http import TRANSLATION_SCHEMA, TranslationBackend, decode_translations, is_local
from app.core.config import canonical, write_json, file_digest, VERSION
from app.core.protocol import request_for, restore
from app.core.terminology import lookup
from app.core.revalidation import adopt_legacy,apply as revalidate_store,claim_state
from app.rag.knowledge import KnowledgeBase
from app.reviewers.service import review_online
from app.storage.database import Store
from app.validators.engine import validate, blocking, validation_state
from app.vendor.brigand.local_runtime import StateLock, GPU


class Control:
    def __init__(self):
        self.stop = threading.Event()
        self.paused = threading.Event()


def messages_for(project, rows, references, feedback=None):
    return request_for(project, rows, references, feedback)['messages']


def prepare(project):
    project.validate()
    with StateLock(project.state):
        store = Store(project.state)
        try:
            rows = adapter_for(project).extract(project)
            claim_state(project,store)
            adopt_legacy(project,store)
            store.prepare(rows, project.fingerprint())
            revalidate_store(project,store)
            return store.metrics()
        finally:
            store.close()


def run(project, control=None, emit=lambda value: None, retry_failed=False, only_ids=None, backend_factory=TranslationBackend):
    project.validate()
    control = control or Control()
    d, e = project.data, project.data["engine"]
    from app.backends.registry import specification
    spec=specification(e['backend']);dedicated=bool(spec.get('prepare'))
    from app.backends.capabilities import profile
    caps=profile(e)
    if caps.get('translation') is False:raise ValueError('Selected backend does not support translation')
    if not dedicated:
        if caps.get('system_prompt') is False:raise ValueError('Chat identity protocol requires system-role instructions; select a suitable backend protocol')
        if e.get('structured_output') and caps.get('json_schema') is False:raise ValueError('Selected backend does not support JSON Schema; disable structured output or choose another backend')
        if e['batch_size']>1 and caps.get('batch') is False:raise ValueError('Selected backend does not support batching')
        if d['rag']['enabled'] and caps.get('context') is False:raise ValueError('Selected backend does not support context; disable RAG or use an explicit external processing backend')
    for key,value in spec.get('requirements',{}).items():
        if e.get(key)!=value:raise ValueError(f'{e["backend"]} requires {key}={value}')
    if d["adapter"] == "brigand" and not is_local(e["endpoint"]):
        raise PermissionError("Brigand primary translation must use a local model")
    if not 1 <= e["concurrency"] <= 8 or not 1 <= e["batch_size"] <= 64:
        raise ValueError("Concurrency 1..8 and batch size 1..64 required")
    from app.runtimes.preflight import guard
    # This boundary only verifies/leases connections. It never starts a process.
    with guard(project,network=backend_factory is TranslationBackend), StateLock(project.state):
        store = Store(project.state)
        gpu = GPU()
        started_wall = None
        previous_telemetry = {}
        telemetry_key = ""
        def record_telemetry():
            if started_wall is None:
                return
            samples = gpu.samples
            telemetry = {**previous_telemetry, "wall_seconds": previous_telemetry.get("wall_seconds", 0) + time.perf_counter() - started_wall,
                         "gpu_note": "Whole-device measurements including other processes, sampled at ~1 second"}
            if samples:
                telemetry.update(gpu_last=samples[-1], gpu_peak_util_percent=max(previous_telemetry.get("gpu_peak_util_percent", 0), max(s["util_percent"] for s in samples)),
                                 vram_peak_mib=max(previous_telemetry.get("vram_peak_mib", 0), max(s["used_mib"] for s in samples)))
            try:
                import psutil
                telemetry["system_ram_used_bytes"] = psutil.virtual_memory().used
            except ImportError:
                pass
            store.set_meta(telemetry_key, telemetry)
        try:
            rows = adapter_for(project).extract(project)
            if not rows:
                raise ValueError("No translatable text found")
            claim_state(project,store)
            adopt_legacy(project,store)
            store.prepare(rows, project.fingerprint())
            if any(r['translation'] and r.get('validation_fingerprint')!=project.validation_fingerprint() for r in store.rows()):
                revalidate_store(project,store)
            run_id = uuid.uuid4().hex
            audit_root = project.state / 'runs' / run_id
            code_root = Path(__file__).parents[1]
            from app.core.plan import execution_plan
            import hashlib
            write_json(audit_root / 'manifest.json', {'run_id':run_id,'version':VERSION,'execution_plan':execution_plan(project),
                'source_utf8_sha256':{r['id']:hashlib.sha256(r['source'].encode('utf-8')).hexdigest() for r in rows},
                'project_file':str(project.path),'project_fingerprint':project.fingerprint(),
                'effective_settings':project.data,'source_packets':rows,
                'code_sha256':{str(p.relative_to(code_root)):file_digest(p) for p in code_root.rglob('*.py') if 'vendor' not in p.parts}})
            telemetry_key = "telemetry:" + project.fingerprint()
            previous_telemetry = store.meta(telemetry_key, {})
            started_wall = time.perf_counter()
            if only_ids:
                for row in store.rows():
                    if row["id"] in only_ids:
                        store.update(row["id"], event="retranslate_requested", state="PENDING", attempts=0)
            if retry_failed:
                for row in store.rows():
                    if row["state"] == "FAILED":
                        store.update(row["id"], event="retry_failed_requested", state="PENDING", attempts=0)
            pending = [r for r in store.rows() if r["state"] in {"PENDING", "TRANSLATING", "VALIDATING"}
                       and (not only_ids or r["id"] in only_ids)]
            kb = KnowledgeBase(project)
            feedback = {}
            for row in list(pending):
                if only_ids and row['id'] in only_ids:
                    continue # An explicit retranslation must bypass translation memory.
                memory = store.memory_get(row["fingerprint"])
                if memory is not None:
                    memory_refs=kb.search(row['source'])
                    memory_row={**row,'references':memory_refs}
                    memory_issues=validate(memory_row,memory,d)
                if memory is not None and not blocking(memory_issues):
                    store.update(row["id"], event="translation_memory_hit", translation=memory, local_translation=memory,
                                 state="PASSED", issues=memory_issues,validation_state=validation_state(d,memory_issues),
                                 validation_fingerprint=project.validation_fingerprint(),translation_model=e['model'],approval_state='UNAPPROVED',
                                 references=memory_refs,term_hits=lookup(d,memory_row,memory_refs),
                                 reason='Exact generation-context cache hit; current RAG evidence rechecked. No new translation request.')
                    pending.remove(row)
            emit({"event": "start", **store.metrics(), "model": e["model"]})
            def generate(batch, request, prefix):
                started = time.perf_counter()
                usage = {}
                backend = None
                raw = None
                diagnostics = {}
                try:
                    # A backend/observer belongs to exactly one request, never another worker.
                    if backend_factory is TranslationBackend:
                        from app.backends.http import translation_backend
                        backend=translation_backend(e,d['permissions'])
                    else:backend = backend_factory(e, d["permissions"])
                    if hasattr(backend, 'http'):
                        backend.http.observer = lambda kind, value: write_json(str(prefix)+'.'+kind+'.json',value)
                    raw, usage = backend.translate(request) if dedicated else backend.complete(request['messages'], request['schema'])
                    output = decode_translations(raw, batch, request['request_id'], request['source_sha256'],request['segment_layouts'])
                    protection_issues = {}
                    if e.get('protect_syntax',True):
                        for ident,text in output.items():
                            try:
                                output[ident]=restore(text,request['masks'][ident])
                            except ValueError as exc:
                                # Keep an ID-bound failed candidate for validation/review, never invent a repair.
                                for marker,literal in request['masks'][ident].items():
                                    text=text.replace(marker,literal)
                                output[ident]=text
                                protection_issues[ident]=str(exc)
                    diagnostics = getattr(backend,'last_diagnostics',{})
                    diagnostics['protection_issues']=protection_issues
                    diagnostics['raw_final_content']=backend.last_model_output if dedicated else raw
                    write_json(str(prefix)+'.result.json', {'request_id':request['request_id'],'decoded':output,'usage':usage,'diagnostics':diagnostics,'final_content':raw,'error':''})
                    return output, usage, "", time.perf_counter() - started, diagnostics
                except Exception as exc:
                    # Only our sanitized transport errors and schema errors reach logs.
                    message = str(exc) if isinstance(exc, (ValueError, RuntimeError, PermissionError)) else type(exc).__name__
                    usage = usage or getattr(backend,'last_usage',{})
                    diagnostics = getattr(backend,'last_diagnostics',{})
                    diagnostics['raw_final_content']=getattr(backend,'last_model_output',raw)
                    write_json(str(prefix)+'.result.json', {'request_id':request['request_id'],'final_content':raw,'usage':usage,'diagnostics':diagnostics,'error':message})
                    return {}, usage, message, time.perf_counter() - started, diagnostics
            with gpu, ThreadPoolExecutor(max_workers=e["concurrency"]) as executor:
                futures = {}
                while pending or futures:
                    stopped = control.stop.is_set() or (project.state / "STOP").exists()
                    if stopped:
                        pending.clear()
                    while pending and not stopped and not control.paused.is_set() and len(futures) < e["concurrency"]:
                        batch = pending[:e["batch_size"]]
                        del pending[:e["batch_size"]]
                        eligible = []
                        refs = {}
                        for row in batch:
                            row = store.get(row["id"])
                            if row["attempts"] >= 1 + e["retries"]:
                                store.update(row["id"], event="retry_budget_exhausted", state="FAILED")
                                continue
                            refs[row["id"]] = kb.search(row["source"])
                            store.update(row["id"], event="translation_started", state="TRANSLATING",
                                         attempts=row["attempts"] + 1, references=refs[row["id"]],
                                         term_hits=lookup(d,row,refs[row['id']]))
                            eligible.append(row)
                        if eligible:
                            request = request_for(project, eligible, refs, dict(feedback))
                            request['retrieval_audit']={'enabled':d['rag']['enabled'],'active_documents':[doc for doc in d['rag']['documents'] if doc.get('enabled',True)],
                              'reason':'Disabled by user' if not d['rag']['enabled'] else 'No hits above selected threshold' if not any(refs.values()) else 'Retrieved evidence; see per-unit reference fields',
                              'top_k':d['rag']['top_k'],'threshold':d['rag']['threshold'],'hits':refs}
                            prefix = audit_root / 'requests' / request['request_id']
                            write_json(str(prefix)+'.prepared.json',request)
                            store.request_started(request['request_id'],run_id,[r['id'] for r in eligible],request['source_sha256'],prefix)
                            futures[executor.submit(generate, eligible, request, prefix)] = (eligible,request['request_id'])
                    if not futures:
                        if control.paused.is_set() and pending:
                            control.stop.wait(0.1)
                            continue
                        break
                    done, _ = wait(futures, timeout=0.1, return_when=FIRST_COMPLETED)
                    for future in done:
                        batch, request_id = futures.pop(future)
                        outputs, usage, error, seconds, diagnostics = future.result()
                        attempt_n = store.attempt([r["id"] for r in batch], e["model"], seconds, usage, error, e)
                        store.request_finished(request_id,error,diagnostics,attempt_n)
                        for original in batch:
                            row = store.get(original["id"])
                            if error:
                                permanent = error.startswith(("HTTP 400", "HTTP 401", "HTTP 403", "HTTP 404", "HTTP 422")) or "Context budget" in error
                                store.update(row["id"], event="translation_error", state="FAILED" if permanent or row["attempts"] >= 1 + e["retries"] else "PENDING",
                                             reason=error,model_output=diagnostics.get('raw_final_content') or '',translation_model=e['model'])
                                if not permanent and row["attempts"] < 1 + e["retries"] and not control.stop.is_set():
                                    pending.append(row)
                                emit({"event": "translation_error", "id": row["id"], "error": error})
                                continue
                            text = outputs[row["id"]]
                            store.update(row["id"], event="validating", state="VALIDATING", translation=text, local_translation=text,
                                model_output=diagnostics.get('raw_final_content') or '',translation_model=e['model'],
                                approval_state='UNAPPROVED',semantic_state='UNREVIEWED')
                            issues = validate(row, text, d)
                            if row['id'] in diagnostics.get('protection_issues',{}):
                                issues.append({'rule':'protection','severity':'ERROR','category':'structural',
                                               'message':diagnostics['protection_issues'][row['id']]})
                            passed = not blocking(issues)
                            if passed:
                                store.memory_put(row["fingerprint"], text)
                            layout_only = not passed and all(i['rule'] in {'length','lines'} for i in issues if i['severity'] in {'ERROR','CRITICAL'})
                            state = "PASSED" if passed else "REVIEW_REQUIRED" if layout_only or not d.get('validation_enforced',True) or row["attempts"] >= 1 + e["retries"] else "PENDING"
                            store.update(row["id"], event="validation_completed", state=state, issues=issues,
                                validation_state=validation_state(d,issues),validation_fingerprint=project.validation_fingerprint(),
                                reason="Layout limit requires human review; automatic meaning compression is disabled" if layout_only else "")
                            feedback[row["id"]] = [i for i in issues if i['rule'] not in {'length','lines','brigand_layout'}]
                            if row['id'] in diagnostics.get('protection_issues',{}):
                                feedback[row['id']].append({'rule':'required_syntax_markers','severity':'ERROR','category':'structural',
                                    'message':'Preserve the full source meaning. Required exact marker sequence: '+', '.join(request_for(project,[row],{row['id']:[]})['masks'][row['id']])})
                            if state == "PENDING":
                                pending.append(store.get(row["id"]))
                            elif state in {"REVIEW_REQUIRED", "PASSED"} and not control.stop.is_set():
                                review_online(project, store, [store.get(row["id"])], emit,control=control)
                        record_telemetry()
                        emit({"event": "progress", **store.metrics(), "gpu": gpu.samples[-1] if gpu.samples else None})
            record_telemetry()
            emit({"event": "stopped" if control.stop.is_set() or (project.state / "STOP").exists() else "completed", **store.metrics()})
            return store.metrics()
        finally:
            record_telemetry()
            store.close()


def export(project,mode='validated',confirm_draft=False,destination=None):
    from app.core.exports import export_results
    return export_results(project,mode,confirm_draft,destination)


def legacy_export(project):
    with StateLock(project.state):
        store = Store(project.state)
        try:
            fingerprint = store.db.execute("SELECT value FROM meta WHERE key='project_fingerprint'").fetchone()
            if not fingerprint or fingerprint[0] != project.fingerprint():
                raise ValueError("Settings or knowledge changed. Run/prepare again before export.")
            return export_files(project, store.rows())
        finally:
            store.close()
