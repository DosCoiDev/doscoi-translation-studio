from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
import json
import sqlite3
import time

from app.core.config import canonical, digest

STATES = {"PENDING", "TRANSLATING", "VALIDATING", "REVIEW_REQUIRED", "REPAIRING", "PASSED", "FAILED", "APPROVED"}


class Store:
    def __init__(self, state, read_only=False):
        if not read_only:
            state.mkdir(parents=True, exist_ok=True)
        path=state/'studio.sqlite3'
        self.db = sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=10) if read_only else sqlite3.connect(path,timeout=10)
        self.db.row_factory = sqlite3.Row
        if read_only:
            return
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA synchronous=FULL;
            CREATE TABLE IF NOT EXISTS units (
                id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, packet TEXT NOT NULL,
                translation TEXT NOT NULL DEFAULT '', local_translation TEXT NOT NULL DEFAULT '',
                suggestion TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT 'PENDING',
                issues TEXT NOT NULL DEFAULT '[]', references_json TEXT NOT NULL DEFAULT '[]',
                reason TEXT NOT NULL DEFAULT '', attempts INTEGER NOT NULL DEFAULT 0,
                repairs INTEGER NOT NULL DEFAULT 0, updated REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS history (
                n INTEGER PRIMARY KEY, id TEXT NOT NULL, at REAL NOT NULL, event TEXT NOT NULL, snapshot TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS memory (key TEXT PRIMARY KEY, translation TEXT NOT NULL, at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS attempts (
                n INTEGER PRIMARY KEY, at REAL NOT NULL, seconds REAL NOT NULL, ids TEXT NOT NULL,
                model TEXT NOT NULL, usage TEXT NOT NULL, error TEXT NOT NULL, estimated_cost REAL);
            CREATE TABLE IF NOT EXISTS reviews (id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, payload TEXT NOT NULL, status TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS requests (
                request_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, ids TEXT NOT NULL,
                source_hashes TEXT NOT NULL, audit_path TEXT NOT NULL, status TEXT NOT NULL,
                started REAL NOT NULL, finished REAL, error TEXT, diagnostics TEXT, attempt_n INTEGER);
            CREATE TABLE IF NOT EXISTS review_exports(export_id TEXT PRIMARY KEY,payload TEXT NOT NULL,status TEXT NOT NULL);
        """)
        columns = {r[1] for r in self.db.execute("PRAGMA table_info(attempts)")}
        if 'stage' not in columns:
            self.db.execute("ALTER TABLE attempts ADD COLUMN stage TEXT NOT NULL DEFAULT 'unknown'")
            self.db.commit()
        if "fingerprint" not in columns:
            self.db.execute("ALTER TABLE attempts ADD COLUMN fingerprint TEXT NOT NULL DEFAULT ''")
            old_fp = self.db.execute("SELECT value FROM meta WHERE key='project_fingerprint'").fetchone()
            if old_fp:
                self.db.execute("UPDATE attempts SET fingerprint=?", (old_fp[0],))
            self.db.commit()
        unit_columns={r[1] for r in self.db.execute('PRAGMA table_info(units)')}
        additions={'validation_fingerprint':"TEXT NOT NULL DEFAULT ''",'validation_state':"TEXT NOT NULL DEFAULT ''",
                   'translation_state':"TEXT NOT NULL DEFAULT 'PENDING'",
                   'semantic_state':"TEXT NOT NULL DEFAULT 'UNREVIEWED'",'approval_state':"TEXT NOT NULL DEFAULT 'UNAPPROVED'",
                   'translation_model':"TEXT NOT NULL DEFAULT ''",'review_model':"TEXT NOT NULL DEFAULT ''",
                   'model_output':"TEXT NOT NULL DEFAULT ''",'term_hits':"TEXT NOT NULL DEFAULT '[]'"}
        for name,spec in additions.items():
            if name not in unit_columns:self.db.execute(f'ALTER TABLE units ADD COLUMN {name} {spec}')
        for row in self.db.execute("SELECT id,issues,state,translation FROM units WHERE validation_state='' AND translation<>''"):
            failed=any(i['severity'] in {'ERROR','CRITICAL'} for i in json.loads(row['issues']))
            self.db.execute('UPDATE units SET validation_state=?,approval_state=? WHERE id=?',
                ('FAILED' if failed else 'PASSED','APPROVED' if row['state']=='APPROVED' else 'UNAPPROVED',row['id']))
        self.db.commit()
        self.db.execute("UPDATE units SET translation_state='GENERATED' WHERE translation<>'' AND translation_state='PENDING'")
        self.db.commit()

    @contextmanager
    def transaction(self):
        owner = not self.db.in_transaction
        try:
            yield
            if owner:
                self.db.commit()
        except BaseException:
            if owner:
                self.db.rollback()
            raise

    def meta(self, key, fallback=None):
        value = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(value[0]) if value else fallback

    def set_meta(self, key, value):
        with self.transaction():
            self.db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, canonical(value)))

    def close(self):
        self.db.close()

    def prepare(self, rows, fingerprint):
        active = [r["id"] for r in rows]
        with self.transaction():
            old_fp=self.db.execute("SELECT value FROM meta WHERE key='project_fingerprint'").fetchone()
            if old_fp and old_fp[0]!=fingerprint:
                self.set_meta('attempt_fingerprint_aliases',[])
            for row in rows:
                old = self.get(row["id"])
                key = digest([fingerprint, row])
                if old and old["fingerprint"] == key:
                    if old["state"] in {"TRANSLATING", "VALIDATING", "REPAIRING"}:
                        self.update(row["id"], event="recovered_after_interruption", state="PENDING")
                    continue
                if old:
                    self._history(row["id"], "cache_invalidated", old)
                self.db.execute("""INSERT OR REPLACE INTO units
                    (id,fingerprint,packet,updated) VALUES (?,?,?,?)""", (row["id"], key, canonical(row), time.time()))
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('active',?)", (canonical(active),))
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('project_fingerprint',?)", (fingerprint,))

    def _decode(self, row):
        if row is None:
            return None
        result = dict(row)
        packet = json.loads(result.pop("packet"))
        if packet.get('id') != result['id']:
            raise ValueError('SQLite unit ID differs from source packet ID')
        if set(packet) & {'translation','local_translation','suggestion','state','issues','references_json','fingerprint'}:
            raise ValueError('Source packet shadows a reserved storage field')
        result.update(packet)
        result["issues"] = json.loads(result["issues"])
        result["references"] = json.loads(result.pop("references_json"))
        result['term_hits']=json.loads(result.get('term_hits','[]'))
        return result

    def get(self, ident):
        return self._decode(self.db.execute("SELECT * FROM units WHERE id=?", (ident,)).fetchone())

    def rows(self):
        active = self.db.execute("SELECT value FROM meta WHERE key='active'").fetchone()
        ids = json.loads(active[0]) if active else []
        result = [self.get(i) for i in ids]
        return [r for r in result if r]

    def _history(self, ident, event, value):
        self.db.execute("INSERT INTO history(id,at,event,snapshot) VALUES (?,?,?,?)",
                        (ident, time.time(), event, canonical(value)))

    def update(self, ident, event="update", **changes):
        allowed = {"translation", "local_translation", "suggestion", "state", "issues", "references", "reason", "attempts", "repairs",
                   'translation_state',
                   'validation_fingerprint','validation_state','semantic_state','approval_state','translation_model','review_model','model_output','term_hits'}
        if not changes or not set(changes) <= allowed:
            raise ValueError("Invalid unit update")
        if "state" in changes and changes["state"] not in STATES:
            raise ValueError("Unknown state")
        if changes.get('state')=='TRANSLATING':changes['translation_state']='RUNNING'
        if changes.get('local_translation'):changes['translation_state']='GENERATED'
        if event=='translation_error':changes['translation_state']='FAILED'
        with self.transaction():
            before = self.get(ident)
            if not before:
                raise ValueError("Unknown translation ID")
            self._history(ident, event + ":before", before)
            values = {}
            for key, value in changes.items():
                values["references_json" if key == "references" else key] = canonical(value) if key in {"issues", "references",'term_hits'} else value
            values["updated"] = time.time()
            self.db.execute("UPDATE units SET " + ",".join(k + "=?" for k in values) + " WHERE id=?", (*values.values(), ident))
            self._history(ident, event + ":after", self.get(ident))

    def history(self, ident):
        return [{**dict(r), "snapshot": json.loads(r["snapshot"])}
                for r in self.db.execute("SELECT * FROM history WHERE id=? ORDER BY n", (ident,))]

    def memory_get(self, key):
        row = self.db.execute("SELECT translation FROM memory WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def memory_put(self, key, translation):
        with self.transaction():
            self.db.execute("INSERT OR REPLACE INTO memory VALUES (?,?,?)", (key, translation, time.time()))

    def attempt(self, ids, model, seconds, usage, error, settings,stage='translation'):
        if stage not in {'translation','review'}:raise ValueError('Unknown request stage')
        a, b = settings.get("input_cost_per_million"), settings.get("output_cost_per_million")
        cost = None
        if a is not None and b is not None and all(usage.get(k) is not None for k in ("prompt_tokens", "completion_tokens")):
            cost = (a * usage["prompt_tokens"] + b * usage["completion_tokens"]) / 1e6
        fp = self.db.execute("SELECT value FROM meta WHERE key='project_fingerprint'").fetchone()
        with self.transaction():
            result = self.db.execute("INSERT INTO attempts(at,seconds,ids,model,usage,error,estimated_cost,fingerprint,stage) VALUES (?,?,?,?,?,?,?,?,?)",
                            (time.time(), seconds, canonical(ids), model, canonical(usage), error, cost, fp[0] if fp else "",stage))
            return result.lastrowid

    def request_started(self, request_id, run_id, ids, source_hashes, audit_path):
        with self.transaction():
            self.db.execute('INSERT INTO requests(request_id,run_id,ids,source_hashes,audit_path,status,started) VALUES (?,?,?,?,?,?,?)',
                (request_id,run_id,canonical(ids),canonical(source_hashes),str(audit_path),'RUNNING',time.time()))

    def request_finished(self, request_id, error, diagnostics, attempt_n):
        with self.transaction():
            self.db.execute('UPDATE requests SET status=?,finished=?,error=?,diagnostics=?,attempt_n=? WHERE request_id=?',
                ('FAILED' if error else 'DECODED',time.time(),error,canonical(diagnostics),attempt_n,request_id))

    def request_history(self, ident):
        if not self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='requests'").fetchone():
            return []
        return [{**dict(row),'ids':json.loads(row['ids']),'source_hashes':json.loads(row['source_hashes']),
                 'diagnostics':json.loads(row['diagnostics'] or '{}')} for row in self.db.execute('SELECT * FROM requests ORDER BY started')
                if ident in json.loads(row['ids'])]

    def metrics(self):
        rows = self.rows()
        counts = Counter(r["state"] for r in rows)
        fp = self.db.execute("SELECT value FROM meta WHERE key='project_fingerprint'").fetchone()
        fingerprints=[fp[0] if fp else '']+self.meta('attempt_fingerprint_aliases',[])
        attempts = [dict(r) for r in self.db.execute("SELECT * FROM attempts WHERE fingerprint IN ("+','.join('?' for _ in fingerprints)+")",fingerprints)]
        seconds = sum(a["seconds"] for a in attempts)
        by_stage={stage:sum(a['seconds'] for a in attempts if a.get('stage')==stage) if any(a.get('stage')==stage for a in attempts) else None for stage in ['translation','review']}
        tokens = Counter()
        token_measured = False
        for a in attempts:
            usage = json.loads(a["usage"])
            for key in ("prompt_tokens", "completion_tokens"):
                if usage.get(key) is not None:
                    token_measured = True
                    tokens[key] += usage[key]
        translated = sum(bool(r["translation"]) for r in rows)
        passed = sum(bool(r['translation']) and r.get('validation_state')!='UNCHECKED' and not any(i['severity'] in {'ERROR','CRITICAL'} for i in r['issues']) for r in rows)
        approved=sum(r.get('approval_state')=='APPROVED' or r['state']=='APPROVED' for r in rows)
        reviewed=sum(r.get('semantic_state','UNREVIEWED') not in {'UNREVIEWED','RUNNING','FAILED'} for r in rows)
        processed = sum(counts[state] for state in ('PASSED','APPROVED','REVIEW_REQUIRED','FAILED'))
        telemetry = self.meta("telemetry:" + (fp[0] if fp else ""), {})
        if not telemetry:
            telemetry=next((self.meta('telemetry:'+alias,{}) for alias in self.meta('attempt_fingerprint_aliases',[]) if self.meta('telemetry:'+alias,{})),{})
        wall_seconds = telemetry.get("wall_seconds")
        speed = translated / (wall_seconds or seconds) if wall_seconds or seconds else None
        costs = [a["estimated_cost"] for a in attempts]
        risk_counts={'high':0,'medium':0,'low':0}
        risk_config=self.meta('risk_settings',None)
        if risk_config:
            from app.reviewers.risk import assess
            for row in rows:
                if row['state']=='REVIEW_REQUIRED':risk_counts[assess(risk_config,row)['priority']]+=1
        return {"total": len(rows), "processed":processed,"translated": translated, "passed": passed,
                'unchecked':sum(r.get('validation_state')=='UNCHECKED' for r in rows),'unprocessed':len(rows)-processed,'approved':approved,'reviewed':reviewed,
                'review_progress_percent':100*reviewed/len(rows) if rows else 0,
                'approval_percent':100*approved/len(rows) if rows else 0,
                'review_failed':sum(r.get('semantic_state')=='FAILED' for r in rows),
                "violations": sum(bool(r["issues"]) for r in rows),
                "repaired": sum(r["suggestion"] != "" and r["translation"] == r["suggestion"]
                                and r["translation"] != r["local_translation"] and r["state"] in {"PASSED", "APPROVED"} for r in rows),
                "review_required": counts["REVIEW_REQUIRED"], "failed": counts["FAILED"],
                "progress_percent": 100 * processed / len(rows) if rows else 0,
                "validation_pass_percent":100 * passed / len(rows) if rows else 0,
                "request_seconds_measured": seconds, "run_wall_seconds_measured": wall_seconds,
                'translation_seconds_measured':by_stage['translation'],'review_seconds_measured':by_stage['review'],
                'legacy_unclassified_request_seconds':sum(a['seconds'] for a in attempts if a.get('stage','unknown')=='unknown'),
                'risk_pending_counts':risk_counts,'repair_success_rate':None,
                "throughput_items_per_second": speed, "telemetry": telemetry,
                "eta_seconds_estimated": (len(rows) - processed) / speed if speed else None,
                "tokens_measured": dict(tokens) if token_measured else None,
                "api_cost_estimated": sum(costs) if costs and all(c is not None for c in costs) else None,
                "states": dict(counts)}
