import copy
import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from app.core.config import Project, defaults, write_json


@pytest.fixture
def project(tmp_path):
    write_json(tmp_path / "source.json", {"id": "identity-1", "text": "Take 3 crystals, {name}."})
    data = defaults()
    data.update(inputs=["source.json"], state_folder="state", output_folder="translated")
    data["engine"].update(model="synthetic-test-provider", context_length=16384, timeout=1)
    project = Project(data, tmp_path / "project.json")
    project.save()
    return project


@pytest.fixture
def fake_backend():
    class Backend:
        calls = 0
        output = "水晶を3個取ってください、{name}。"
        def __init__(self, settings, permissions):
            pass
        def complete(self, messages, schema):
            Backend.calls += 1
            packet = json.loads(messages[1]["content"].split("\n")[-1])
            return json.dumps({"request_id":packet['request_id'],"translations": [{"id": row["id"], "source_sha256":row['source_sha256'],"translation": Backend.output} for row in packet["units"]]}), {"prompt_tokens": 100, "completion_tokens": 20}
    return Backend

@pytest.fixture(autouse=True)
def isolated_runtime_registry(tmp_path,monkeypatch):
    monkeypatch.setenv("DOSCOI_RUNTIME_HOME",str(tmp_path/"runtime-registry"))
