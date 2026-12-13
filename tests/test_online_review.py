import json

from app.core.pipeline import run
from app.storage.database import Store
from app.reviewers import service


def test_online_reviewer_uses_independent_backend_and_revalidates(project, fake_backend, monkeypatch):
    fake_backend.output = "水晶を取る。"
    run(project, backend_factory=fake_backend)
    project.data["reviewer"]["backend"] = "Local LLM"
    project.data["reviewer"]["engine"] = {"model": "independent-reviewer"}
    observed = []
    class Reviewer:
        def __init__(self, settings, permissions):
            observed.append(settings["model"])
        def complete(self, messages, schema):
            request = json.loads(messages[1]["content"])
            row = request["items"][0]
            return json.dumps({"request_id": request["request_id"], "repairs": [{
                "translation_id": row["translation_id"], "original_translation": row["original_translation"],
                "suggested_translation": "水晶を3個取る、{name}。", "reason": "Restore number and placeholder",
                "issue_category": "structural", "severity": "ERROR", "referenced_context": []}]}), {"prompt_tokens": 30, "completion_tokens": 20}
    monkeypatch.setattr(service, "TranslationBackend", Reviewer)
    store = Store(project.state)
    service.review_online(project, store, store.rows())
    row = store.rows()[0]
    assert observed == ["independent-reviewer"]
    assert row["suggestion"] == "水晶を3個取る、{name}。"
    assert row["translation"] == fake_backend.output and row["state"] == "REVIEW_REQUIRED"
    service.edit_translation(project, store, row["id"], row["suggestion"], "accept_suggestion")
    assert store.metrics()["repaired"] == 1
    store.close()
