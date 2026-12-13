import json

from app.core.pipeline import run
from app.core.config import defaults
from app.storage.database import Store


def test_gui_review_actions_and_candidate_ratings(project, fake_backend):
    from PySide6.QtWidgets import QApplication
    from app.gui.main import Window
    run(project, backend_factory=fake_backend)
    app = QApplication.instance() or QApplication([])
    window = Window(project)
    # Opening defaults of a disabled reviewer must not change the translation cache key.
    assert window.collect().fingerprint() == project.fingerprint()
    window.queue.selectRow(0)
    app.processEvents()
    assert window.selected_id
    window.queue_target.setPlainText("水晶を3個集めてください、{name}。")
    window.queue_edit("approve")
    store = Store(project.state)
    row = store.rows()[0]
    assert row["state"] == "APPROVED"
    assert row["local_translation"] == fake_backend.output
    assert any(h["event"] == "approve:after" for h in store.history(row["id"]))
    store.close()
    window.add_snapshot()
    assert window.ratings.rowCount() == 1
    window.ratings.item(0, 4).setText("4")
    window.ratings.item(0, 9).setText("Synthetic test rater")
    window.apply_ratings()
    assert window.candidates[0]["rows"][0]["ratings"]["meaning"] == 4
    window.blind.setChecked(True)
    assert project.data["engine"]["model"] not in window.benchmark_output.toPlainText()
    window.close()
