import copy
import json
import threading
import time
from pathlib import Path

import pytest
from app.core.config import Project, digest, write_json
from app.core.pipeline import prepare, run, export, Control
from app.storage.database import Store
from app.adapters.files import adapter_for
from app.backends.http import check_endpoint, decode_translations
from app.validators.engine import validate, blocking
from app.vendor.brigand.local_runtime import StateLock


def test_prepare_run_resume_memory_and_safe_export(project, fake_backend):
    source_before = (project.root / "source.json").read_bytes()
    assert prepare(project)["total"] == 1
    first = run(project, backend_factory=fake_backend)
    assert first["passed"] == 1 and fake_backend.calls == 1
    second = run(project, backend_factory=fake_backend)
    assert second["passed"] == 1 and fake_backend.calls == 1
    result = export(project)
    assert result["translated"] == 1
    output = json.loads(Path(result["files"][0]).read_text(encoding="utf-8"))
    assert output["id"] == "identity-1"
    assert output["text"] == fake_backend.output
    assert (project.root / "source.json").read_bytes() == source_before
    db = Store(project.state)
    row = db.rows()[0]
    assert row["local_translation"] == fake_backend.output
    assert db.history(row["id"])
    db.update(row["id"], state="PENDING", attempts=0)
    db.close()
    assert run(project, backend_factory=fake_backend)["passed"] == 1
    assert fake_backend.calls == 1


@pytest.mark.parametrize("change", ["model", "system_prompt", "validators", "glossary", "source"])
def test_cache_invalidated_for_relevant_changes(project, fake_backend, change):
    run(project, backend_factory=fake_backend)
    if change == "source":
        write_json(project.root / "source.json", {"id": "identity-1", "text": "Keep 3 crystals, {name}."})
    elif change in {"model", "system_prompt"}:
        project.data["engine"][change] += "-changed"
    elif change == "validators":
        project.data["validators"]["max_chars"] = 1000
    else:
        project.data["glossary"] = {"moon": "月"}
    if change == 'validators':
        assert prepare(project)['passed'] == 1
        assert run(project, backend_factory=fake_backend)['passed'] == 1
        assert fake_backend.calls == 1
        return
    assert prepare(project)["passed"] == 0
    assert run(project, backend_factory=fake_backend)["passed"] == 1
    assert fake_backend.calls == 2


def test_retry_budget_persists_across_resume(project, fake_backend):
    fake_backend.output = "数字と変数が欠落。"
    result = run(project, backend_factory=fake_backend)
    assert result["review_required"] == 1
    assert fake_backend.calls == 3
    run(project, backend_factory=fake_backend)
    assert fake_backend.calls == 3
    db = Store(project.state)
    assert db.rows()[0]["attempts"] == 3
    db.close()


def test_permanent_http_error_stops_retries(project):
    class Backend:
        calls = 0
        def __init__(self, *args):
            pass
        def complete(self, *args):
            Backend.calls += 1
            raise RuntimeError("HTTP 400; provider response omitted")
    assert run(project, backend_factory=Backend)["failed"] == 1
    assert Backend.calls == 1
    run(project, backend_factory=Backend)
    assert Backend.calls == 1


def test_stop_and_resume_committed_items(project, fake_backend):
    write_json(project.root / "source.json", {"first": "Take 3 crystals, {name}.", "second": "Take 3 crystals, {name}."})
    control = Control()
    def emit(event):
        if event["event"] == "progress":
            control.stop.set()
    assert run(project, control=control, emit=emit, backend_factory=fake_backend)["passed"] == 1
    assert fake_backend.calls == 1
    assert run(project, backend_factory=fake_backend)["passed"] == 2
    assert fake_backend.calls == 2


def test_crash_recovery_keeps_attempt_budget(project):
    prepare(project)
    db = Store(project.state)
    row = db.rows()[0]
    db.update(row["id"], state="TRANSLATING", attempts=1)
    db.close()
    prepare(project)
    db = Store(project.state)
    assert db.rows()[0]["state"] == "PENDING"
    assert db.rows()[0]["attempts"] == 1
    db.close()


def test_pause_does_not_send_requests(project, fake_backend):
    control = Control()
    control.paused.set()
    results = []
    task = threading.Thread(target=lambda: results.append(run(project, control=control, backend_factory=fake_backend)))
    task.start()
    time.sleep(.2)
    assert fake_backend.calls == 0
    control.paused.clear()
    task.join(5)
    assert not task.is_alive() and results[0]["passed"] == 1


def test_export_refuses_source_overwrite_and_stale_source(project, fake_backend):
    run(project, backend_factory=fake_backend)
    project.data["output_folder"] = "."
    with pytest.raises(ValueError, match="overwrite"):
        export(project)
    project.data["output_folder"] = "translated"
    write_json(project.root / "source.json", {"text": "Changed source."})
    with pytest.raises(ValueError, match="changed"):
        export(project)


@pytest.mark.parametrize("endpoint", ["https://api.example.com/v1", "http://192.168.1.2/v1", "http://evil.test/v1"])
def test_external_disabled(endpoint):
    with pytest.raises(PermissionError):
        check_endpoint(endpoint)


def test_explicit_external_and_billing_approval_required():
    with pytest.raises(PermissionError):
        check_endpoint("https://api.example.com/v1", {"external_enabled": True})
    check_endpoint("https://api.example.com/v1", {"external_enabled": True, "paid_enabled": True})
    with pytest.raises(ValueError):
        check_endpoint("http://api.example.com/v1", {"external_enabled": True, "paid_enabled": True})
    for url in ("http://localhost:8080/v1", "http://127.0.0.1:8080/v1", "http://[::1]:8080/v1"):
        check_endpoint(url)


def test_secrets_rejected_from_project(project):
    project.data["engine"]["api_key"] = "test-secret-not-real"
    with pytest.raises(ValueError, match="credentials"):
        project.save()
    with pytest.raises(ValueError):
        check_endpoint("https://user:pass@example.com/v1")


@pytest.mark.parametrize("raw", [
    '{"translations":[]}',
    '{"translations":[{"id":"a","translation":"x"},{"id":"a","translation":"y"}]}',
    '{"translations":[{"id":"other","translation":"x"}]}',
    '{"translations":[{"id":"a","translation":null}]}',
    '{"translations":[{"id":"a","translation":"x","extra":1}]}',
])
def test_structured_output_rejects_bad_ids_and_shapes(raw):
    with pytest.raises(ValueError):
        decode_translations(raw, [{"id": "a"}])


def test_exclusive_os_lock(project):
    with StateLock(project.state):
        with pytest.raises(ValueError, match="Another client"):
            with StateLock(project.state):
                pass
