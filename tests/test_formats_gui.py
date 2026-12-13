import json
import time

import pytest
from app.adapters.files import adapter_for
from app.core.config import write_json


@pytest.mark.parametrize("name,content,count", [
    ("text.txt", "Hello\nGood evening\n", 2),
    ("nested.json", '{"id":"fixed","nested":["Hello",3,true]}', 1),
    ("data.csv", 'id,text,count\nA,"Hello, world",3\n', 1),
    ("doc.xml", '<root id="fixed"><title>Hello</title><p>Moon <b>star</b> tail</p></root>', 4),
    ("doc.yaml", 'id: fixed\ntext: Hello\ncount: 3\n', 1),
])
def test_file_format_roundtrip_identity(project, name, content, count):
    path = project.root / name
    path.write_text(content, encoding="utf-8")
    project.data["inputs"] = [name]
    adapter = adapter_for(project)
    rows = adapter.extract(project)
    assert len(rows) == count
    result = adapter.render(path, rows, {r["id"]: "翻訳" for r in rows})
    assert "翻訳" in result.decode("utf-8-sig")
    if name.endswith(".json"):
        data = json.loads(result)
        assert data["id"] == "fixed" and data["nested"][1:] == [3, True]
    if name.endswith(".csv"):
        assert "A,翻訳,3" in result.decode("utf-8-sig")


def test_gui_all_pages_config_roundtrip_and_language(project):
    from PySide6.QtWidgets import QApplication
    from app.gui.main import Window
    app = QApplication.instance() or QApplication([])
    window = Window(project)
    assert window.stack.count() == 10
    window.show()
    for index in range(10):
        window.nav.setCurrentRow(index)
        app.processEvents()
        assert window.stack.currentIndex() == index
    collected = window.collect()
    assert collected.data["engine"]["model"] == project.data["engine"]["model"]
    window.change_language(1)
    assert window.nav.item(0).text() == "Overview"
    window.change_language(0)
    assert window.nav.item(0).text() == "概要"
    window.close()


def test_gui_worker_keeps_event_loop_responsive():
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QTimer
    from app.gui.main import Job
    app = QApplication.instance() or QApplication([])
    ticks, result = [], []
    timer = QTimer()
    timer.timeout.connect(lambda: ticks.append(1))
    timer.start(10)
    job = Job(lambda emit: (time.sleep(.2), "done")[1])
    job.result.connect(result.append)
    job.start()
    deadline = time.monotonic() + 3
    while (job.isRunning() or not result) and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.002)
    job.wait(1000)
    timer.stop()
    assert result == ["done"] and len(ticks) >= 5
