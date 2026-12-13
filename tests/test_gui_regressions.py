import json
from PySide6.QtCore import QPoint,QPointF,Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication
from app.gui.main import Window
from app.core.pipeline import run


def test_wheel_scroll_does_not_change_execution_settings(project):
    app=QApplication.instance() or QApplication([])
    window=Window(project)
    before=window.collect().data
    for key in ['format','adapter','engine.temperature','engine.concurrency','validators.max_chars','rag.threshold']:
        widget=window.bindings[key][0]
        event=QWheelEvent(QPointF(10,10),QPointF(10,10),QPoint(),QPoint(0,120),Qt.NoButton,Qt.NoModifier,Qt.NoScrollPhase,False)
        QApplication.sendEvent(widget,event)
    after=window.collect().data
    assert after==before
    window.close()


def test_review_filter_clears_stale_selection_and_severity_has_no_count_prefix(project,fake_backend):
    run(project,backend_factory=fake_backend)
    app=QApplication.instance() or QApplication([])
    window=Window(project)
    window.queue.selectRow(0)
    app.processEvents()
    assert window.selected_id and window.queue_source.toPlainText()
    assert window.queue.item(0,4).text()=='PASS'
    assert window.queue.item(0,5).text()=='0'
    window.search.setText('not-an-existing-row')
    app.processEvents()
    assert window.selected_id is None and not window.queue_source.toPlainText() and not window.queue_target.toPlainText()
    window.close()
