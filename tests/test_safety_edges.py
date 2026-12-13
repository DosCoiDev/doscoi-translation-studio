import json
from pathlib import Path
import time

import pytest
from app.core.pipeline import prepare, run
from app.adapters.files import adapter_for, source_files
from app.core.config import Project, defaults, write_json
from app.validators.engine import validate
from app.validators.regex_runner import safe_search
from app.storage.database import Store
from app.reviewers.service import export_request, import_result


def test_custom_catastrophic_regex_has_deadline():
    start = time.monotonic()
    with pytest.raises(ValueError, match="time limit"):
        safe_search("(a+)+$", "a" * 50000 + "!", timeout=.5)
    assert time.monotonic() - start < 3


def test_project_save_cannot_overwrite_source(project):
    before = (project.root / "source.json").read_bytes()
    with pytest.raises(ValueError, match="overwrite"):
        project.save(project.root / "source.json")
    assert (project.root / "source.json").read_bytes() == before


def test_technical_glossary_terms_are_not_mistaken_for_credentials(project):
    project.data["glossary"] = {"token": "トークン", "password": "パスワード", "authorization": "認可"}
    project.save()
    assert Project.load(project.path).data["glossary"]["token"] == "トークン"


def test_folder_excludes_project_output_and_state(project):
    project.data["inputs"] = []
    project.data["input_folder"] = "."
    write_json(project.root / "state/cache.json", {"private": "not a source"})
    write_json(project.root / "translated/output.json", {"text": "not a source"})
    assert source_files(project) == [project.root / "source.json"]


def test_brigand_pilot_limit_and_local_gate(project):
    path = project.root / "pilot.bsl"
    path.write_text("msg=Take 3 crystals.\n" * 201, encoding="ascii")
    project.data.update(adapter="brigand", inputs=[str(path)])
    with pytest.raises(ValueError, match="200"):
        adapter_for(project).extract(project)
    project.data["engine"]["endpoint"] = "https://external.example/v1"
    project.data["permissions"] = {"external_enabled": True, "paid_enabled": True}
    with pytest.raises(PermissionError, match="local"):
        run(project)


def test_brigand_reuses_numeric_v3_without_general_digit_rejection(project):
    path = project.root / "pilot.bsl"
    path.write_text("msg=Collect seven crystals.\n", encoding="ascii")
    project.data.update(adapter="brigand", inputs=[str(path)])
    row = adapter_for(project).extract(project)[0]
    assert validate(row, "水晶を七つ集める。", project.data) == []


def test_review_repair_budget_and_invalid_suggestion(project, fake_backend, tmp_path):
    fake_backend.output = "水晶を取る。"
    run(project, backend_factory=fake_backend)
    db = Store(project.state)
    path = tmp_path / "request.json"
    export_request(project, db, path)
    request = json.loads(path.read_text(encoding="utf-8"))
    row = db.rows()[0]
    reply = {"request_id": request["request_id"], "repairs": [{"translation_id": row["id"], "original_translation": row["translation"],
        "suggested_translation": "まだ変数がない。", "reason": "attempt", "issue_category": "structure", "severity": "ERROR", "referenced_context": []}]}
    result = import_result(project, db, reply)
    assert result["suggestions_with_blocking_issues"] == 1
    assert db.rows()[0]["state"] == "REVIEW_REQUIRED"
    with pytest.raises(ValueError, match="eligible"):
        export_request(project, db, path)
    db.close()
