import json
from pathlib import Path

import pytest
from app.core.config import defaults, write_json
from app.core.pipeline import prepare, run
from app.validators.engine import validate, blocking
from app.storage.database import Store
from app.rag.knowledge import KnowledgeBase, pages
from app.reviewers.service import export_request, import_result, edit_translation, choose_rows
from app.benchmark.lab import compare, export_report
from app.vendor.brigand import numeric_validator, layout
from app.vendor.brigand import brigand_jp


@pytest.mark.parametrize("source,target,rule", [
    ("Hello {name}", "こんにちは", "placeholders"),
    ("<b>Hello</b>", "<b>こんにちは", "tags"),
    ("Count 3", "3つではなく4つ", "numbers"),
    ("Text\\nnext", "文字列", "escapes"),
    ("A\x01", "A", "controls"),
    ("Hello", "", "empty"),
])
def test_structural_rules(source, target, rule):
    assert any(i["rule"] == rule for i in validate({"source": source}, target, defaults()))


def test_custom_rules_terminology_and_severity():
    config = defaults()
    config["glossary"] = {"star": "星"}
    config["validators"].update(forbidden=["禁止"], proper_names=["Mira"], variants={"天文台": ["天文館"]},
        custom=[{"kind": "required", "value": "。", "severity": "INFO", "message": "Add a full stop"},
                {"kind": "source_target", "source_pattern": "star", "value": "星", "severity": "CRITICAL", "message": "Star terminology"}])
    issues = validate({"source": "Mira watches a star."}, "禁止の天文館", config)
    assert {i["severity"] for i in issues} == {"INFO", "WARNING", "ERROR", "CRITICAL"}
    assert blocking(issues)


def test_json_structure_and_tag_order():
    config = defaults()
    config["validators"]["enabled"].append("json")
    assert blocking(validate({"source": '{"name":"Moon"}'}, '{"other":"月"}', config))
    assert blocking(validate({"source": "<b><i>Moon</i></b>"}, "<i><b>月</b></i>", config))


def test_rag_provenance_threshold_disable_and_staleness(project):
    (project.root / "world.md").write_text("Amber lenses illuminate the observatory.\n" * 20, encoding="utf-8")
    project.data["rag"].update(enabled=True, chunk_size=100, chunk_overlap=20,
                                documents=[{"path": "world.md", "enabled": True, "priority": 2}])
    kb = KnowledgeBase(project)
    assert kb.rebuild()["chunks"] > 1
    hits = kb.search("Amber lenses")
    assert hits and hits[0]["document"] == "world.md" and hits[0]["page"] is None
    assert "similarity" in hits[0] and "id" in hits[0]
    project.data["rag"]["threshold"] = 1
    assert not kb.search("Unrelated zzzz")
    project.data["rag"]["enabled"] = False
    assert kb.search("Amber") == []
    project.data["rag"]["enabled"] = True
    (project.root / "world.md").write_text("Different content", encoding="utf-8")
    with pytest.raises(ValueError, match="changed"):
        kb.search("Amber")


def test_pdf_page_provenance(tmp_path):
    from pypdf import PdfWriter
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.add_blank_page(width=200, height=200)
    path = tmp_path / "blank.pdf"
    writer.write(path)
    assert pages(path) == [(1, ""), (2, "")]


def test_review_import_revalidates_and_requires_human_acceptance(project, fake_backend, tmp_path):
    fake_backend.output = "水晶を取ってください。"
    run(project, backend_factory=fake_backend)
    db = Store(project.state)
    export_request(project, db, tmp_path / "request.json")
    request = json.loads((tmp_path / "request.json").read_text(encoding="utf-8"))
    row = db.rows()[0]
    repair = {"translation_id": row["id"], "original_translation": row["translation"],
              "suggested_translation": "水晶を3個取ってください、{name}。", "reason": "Restore protected syntax",
              "issue_category": "structural", "severity": "ERROR", "referenced_context": []}
    reply = {"request_id": request["request_id"], "repairs": [repair]}
    assert import_result(project, db, reply)["suggestions"] == 1
    current = db.rows()[0]
    assert current["translation"] == fake_backend.output and current["state"] == "REVIEW_REQUIRED"
    assert current["suggestion"] == repair["suggested_translation"]
    edit_translation(project, db, row["id"], current["suggestion"], "accept_suggestion")
    assert db.rows()[0]["state"] == "PASSED"
    edit_translation(project, db, row["id"], current["suggestion"], "approve")
    assert db.rows()[0]["state"] == "APPROVED"
    with pytest.raises(ValueError, match="consumed"):
        import_result(project, db, reply)
    db.close()


def test_review_stale_response_rejected(project, fake_backend, tmp_path):
    fake_backend.output = "水晶を取る。"
    run(project, backend_factory=fake_backend)
    db = Store(project.state)
    export_request(project, db, tmp_path / "request.json")
    request = json.loads((tmp_path / "request.json").read_text(encoding="utf-8"))
    row = db.rows()[0]
    db.update(row["id"], translation="手動で変更。")
    result = {"request_id": request["request_id"], "repairs": [{"translation_id": row["id"], "original_translation": row["translation"],
        "suggested_translation": "正しい訳。", "reason": "reason", "issue_category": "structural", "severity": "ERROR", "referenced_context": []}]}
    with pytest.raises(ValueError, match="Stale"):
        import_result(project, db, result)
    assert db.rows()[0]["repairs"] == 0
    db.close()


def test_cannot_approve_blocking_violation(project, fake_backend):
    run(project, backend_factory=fake_backend)
    db = Store(project.state)
    with pytest.raises(ValueError, match="blocking"):
        edit_translation(project, db, db.rows()[0]["id"], "失われた数字と変数", "approve")
    db.close()


def test_full_review_and_brigand_gate(project):
    project.data["reviewer"]["mode"] = "all"
    with pytest.raises(PermissionError):
        choose_rows(project, [])
    project.data["reviewer"]["full_review_enabled"] = True
    project.data["adapter"] = "brigand"
    with pytest.raises(PermissionError, match="Brigand"):
        choose_rows(project, [])


def test_reused_brigand_layout_numeric_and_parser(tmp_path):
    text = "星を観測する静かな天文台。" * 30
    result = layout.pages(text)
    assert "".join(result).replace("/r", "") == text
    assert all(len(page.split("/r")) <= 6 for page in result)
    assert numeric_validator.errors("Collect seven crystals.", "水晶を七つ集める。", brigand_jp.CONTROL) == []
    assert numeric_validator.errors("Collect seven crystals.", "水晶を八つ集める。", brigand_jp.CONTROL)
    path = tmp_path / "original.bsl"
    raw = b"msg=Observe 3 stars.\r\n"
    path.write_bytes(raw)
    rows = brigand_jp.parse_bsl(path, path.name)
    assert brigand_jp.rebuild(raw, rows) == raw


def test_benchmark_same_dataset_blind_and_escaped_html(project, tmp_path):
    a = {"label": "secret-model-A", "rows": [{"id": "one", "source": "3 stars", "translation": "3つの星<script>alert(1)</script>"}]}
    b = {"label": "human-B", "rows": [{"id": "one", "source": "3 stars", "translation": "3つの星", "ratings": {"meaning": 5}, "rating_author": "test-human"}]}
    report = compare(project, [a, b], blind=True)
    assert "secret-model-A" not in json.dumps(report)
    assert report["rows"][0]["candidate"].startswith("Candidate")
    files = export_report(report, tmp_path)
    rendered = Path(files[0]).read_text(encoding="utf-8")
    assert "<script>" not in rendered and "&lt;script&gt;" in rendered
    b["rows"][0]["id"] = "different"
    with pytest.raises(ValueError, match="same IDs"):
        compare(project, [a, b])
