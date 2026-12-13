from __future__ import annotations

import csv
import html
import io
import json
import random
import uuid
from pathlib import Path

from app.core.config import Project, digest, write_json,write_bytes
from app.core.pipeline import run
from app.storage.database import Store
from app.validators.engine import validate, blocking

SUBJECTIVE = ("meaning", "naturalness", "terminology", "character_fit", "display_quality")


def snapshot(project, label):
    store = Store(project.state)
    try:
        return {"label": label, "rows": [{**{k: r.get(k) for k in ("id", "source", "translation",'suggestion','semantic_state','validation_state','reason','references','translation_model','review_model')},
                                         **({"legacy": r["legacy"]} if "legacy" in r else {})}
                                         for r in store.rows()], "measurements": store.metrics()}
    finally:
        store.close()


def run_models(project, models, control=None, emit=lambda v: None):
    if len(set(models)) != len(models) or not models:
        raise ValueError("Choose distinct model IDs")
    results = []
    for model in models:
        if control and control.stop.is_set():
            break
        data = json.loads(json.dumps(project.data))
        data["engine"]["model"] = model
        data["reviewer"]["backend"] = "disabled"
        data["state_folder"] = str(project.state / "benchmark" / digest(model)[:12])
        candidate = Project(data, project.path)
        run(candidate, control, emit)
        results.append(snapshot(candidate, model))
    return results


def compare(project, candidates, blind=False):
    if len(candidates) < 2:
        raise ValueError("At least two candidate result sets required")
    ids, sources = None, None
    summary = []
    detail = []
    candidates = list(candidates)
    if blind:
        random.SystemRandom().shuffle(candidates)
    for index, candidate in enumerate(candidates):
        rows = candidate["rows"]
        if len({r["id"] for r in rows}) != len(rows):
            raise ValueError("Duplicate benchmark IDs")
        current_sources = {r["id"]: r["source"] for r in rows}
        if ids is None:
            ids, sources = set(current_sources), current_sources
        if set(current_sources) != ids or current_sources != sources:
            raise ValueError("Every candidate must use exactly the same IDs and source text")
        label = f"Candidate {index + 1}" if blind else candidate["label"]
        passed, critical, terminology = 0, 0, 0
        for row in rows:
            issues = validate(row, row["translation"], project.data)
            passed += not blocking(issues)
            critical += any(i["severity"] == "CRITICAL" for i in issues)
            terminology += any(i["category"] == "terminology" for i in issues)
            ratings = row.get("ratings", {})
            if any(key not in SUBJECTIVE or not isinstance(value, (float, int)) or not 1 <= value <= 5 for key, value in ratings.items()):
                raise ValueError("Subjective ratings must be 1..5 for supported dimensions")
            detail.append({"candidate": label, **{k: row[k] for k in ("id", "source", "translation")},
                           "issues": issues, "ratings_subjective": ratings, "rating_author": row.get("rating_author")})
        measure = candidate.get("measurements", {})
        # Performance metadata is hidden in blind reports to avoid leaking model identity.
        summary.append({"candidate": label, "count": len(rows),
                        "validator_pass_rate": passed / len(rows) if rows else None,
                        "critical_structural_error_rate": critical / len(rows) if rows else None,
                        "terminology_violation_count": terminology,
                        "performance_supplied": None if blind else measure})
    return {"schema_version": 1, "blind": blind, "summary": summary, "rows": detail,
            'evaluation_validator_fingerprint':project.validation_fingerprint(),
            'runtime_validator_fingerprints':None if blind else {c['label']:c.get('runtime_validator_fingerprint') for c in candidates},
            "subjective_dimensions": list(SUBJECTIVE),
            "notes": ["Deterministic Validator results do not establish semantic quality.",
                      "Subjective ratings are supplied by a human/AI rater and remain absent until entered.",
                      "Timing/token/cost metadata is supplied by each run; unavailable values are null.",
                      "Blind reports suppress model names, performance metadata and the correspondence key."]}

def run_profiles(project,profiles,control=None,emit=lambda v:None):
    from app.core.profiles import apply_profile
    results=[];batch=uuid.uuid4().hex
    for label,payload in profiles.items():
        if control and control.stop.is_set():break
        candidate,missing=apply_profile(project,payload)
        if missing:raise ValueError('Profile '+label+': '+ '; '.join(missing))
        folder=project.state/'profile-benchmark'/batch/digest(label)[:12]
        data=candidate.relocated_data()
        data.update(project_id=uuid.uuid4().hex,state_folder=str(folder/'state'),output_folder=str(folder/'output'))
        candidate=Project(data,folder/'project.json')
        # Profile JSON cannot grant new external/full-review permission.
        for key in ['external_enabled','paid_enabled','full_review_enabled']:
            candidate.data['reviewer'][key]=project.data['reviewer'][key]
        candidate.save()
        run(candidate,control,emit)
        result=snapshot(candidate,label);result['runtime_validator_fingerprint']=candidate.validation_fingerprint()
        result['pipeline_profile']=payload;result['project_file']=str(candidate.path);results.append(result)
    return results


def export_report(report, folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    write_json(folder / "comparison.json", report)
    stream = io.StringIO(newline="")
    fields = ["candidate", "id", "source", "translation", "issues", "ratings_subjective", "rating_author"]
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader()
    def cell(value):
        text = json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else str(value or "")
        # Prevent spreadsheet formula execution in exported review text.
        return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text
    writer.writerows({key: cell(row.get(key)) for key in fields} for row in report["rows"])
    write_bytes(folder/'comparison.csv',stream.getvalue().encode('utf-8-sig'))
    esc = lambda value: html.escape(str(value))
    head = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>DosCoi · Benchmark</title><style>body{font:15px/1.6 system-ui;background:#10151e;color:#e0e7ef;margin:40px}h1{color:#69dcc4}table{border-collapse:collapse;width:100%;table-layout:fixed}td,th{border:1px solid #354152;padding:12px;vertical-align:top;white-space:pre-wrap;overflow-wrap:anywhere}th{background:#202a38}pre{white-space:pre-wrap}small{color:#a9b7c8}</style><h1>DosCoi / Benchmark Lab</h1>"""
    body = "<p>" + esc(" · ".join(report["notes"])) + "</p><pre>" + esc(json.dumps(report["summary"], ensure_ascii=False, indent=2)) + "</pre>"
    body += "<table><thead><tr>" + "".join(f"<th>{esc(key)}</th>" for key in fields[:-1]) + "</tr></thead><tbody>"
    for row in report["rows"]:
        body += "<tr>" + "".join("<td>" + esc(json.dumps(row[key], ensure_ascii=False) if isinstance(row[key], (list, dict)) else row[key]) + "</td>" for key in fields[:-1]) + "</tr>"
    write_bytes(folder/'comparison.html',(head+body+'</tbody></table></html>').encode('utf-8'))
    return [str(folder / ("comparison." + suffix)) for suffix in ("html", "json", "csv")]
