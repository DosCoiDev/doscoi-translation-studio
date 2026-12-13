"""Qt offscreen automation. These are not manual Windows screen tests."""
import copy,json
from pathlib import Path
import pytest
from PySide6.QtWidgets import QApplication,QFileDialog,QMessageBox,QTableWidgetItem
from PySide6.QtCore import Qt
from app.gui.main import Window
from app.gui.components import term_row
from app.core.config import Project
from app.core.pipeline import run
from app.storage.database import Store

@pytest.fixture
def window(project):
    app=QApplication.instance() or QApplication([]);w=Window(project);w.show();app.processEvents()
    yield w
    w.timer.stop();w.close();app.processEvents()

@pytest.mark.conformance('M11-01','automatic_gui')
def test_engine_swap_back_preserves_all_other_settings(window):
    """Edit Qwen fields, switch to dedicated and return; collect/save/reopen without modifying sources, RAG, rules, languages or reviewer."""
    w=window;w.project.data['engine'].update(backend='Ollama',endpoint='http://127.0.0.1:11434',model='qwen3:8b',temperature=.27)
    w.project.data['reviewer']['engine']={'model':'independent-review-id'};w.load_widgets()
    before=w.collect().data
    w.bindings['engine.backend'][0].setCurrentText('PLaMo Dedicated Backend');w.backend_selected();middle=w.collect().data
    w.bindings['engine.backend'][0].setCurrentText('Ollama');w.backend_selected();after=w.collect().data
    assert after['engine']==before['engine']
    for key in ['inputs','source_language','target_language','rag','glossary','terminology','validators','reviewer','output_folder']:
        assert middle[key]==before[key] and after[key]==before[key]
    result=w.collect();result.save();loaded=Project.load(result.path);assert loaded.data==result.data
    reopened=Window(loaded)
    try:assert reopened.collect().data['engine']==before['engine']
    finally:reopened.close()

@pytest.mark.conformance('M11-02','automatic_gui')
def test_unknown_model_controls_and_dedicated_reasons(window):
    """Unknown model capability stays unverified and editable; known unsupported dedicated controls are disabled with visible reasons."""
    w=window
    from PySide6.QtWidgets import QGroupBox
    ancestor=w.bindings['engine.structured_output'][0].parentWidget()
    while ancestor is not None:
        if isinstance(ancestor,QGroupBox) and ancestor.isCheckable():ancestor.setChecked(True)
        ancestor=ancestor.parentWidget()
    w.bindings['engine.model'][0].setText('arbitrary-new-compatible-model');w.update_capabilities()
    assert w.bindings['engine.structured_output'][0].isEnabled() and 'unverified' in w.capability_info.toPlainText()
    w.bindings['engine.backend'][0].setCurrentText('PLaMo Dedicated Backend');w.backend_selected()
    assert not w.bindings['engine.structured_output'][0].isEnabled() and w.bindings['engine.structured_output'][0].toolTip()
    assert w.bindings['engine.batch_size'][0].value()==1

@pytest.mark.conformance('M11-03','automatic_gui')
def test_terms_add_edit_disable_export_restore(window,tmp_path,monkeypatch):
    """Add/edit/remove terms and collections through tables; export/import user data without editing JSON source code."""
    w=window;term_row(w.terms_table,{'source':'crystals','target':'結晶','category':'Mandatory'},'User glossary',5)
    w.terms_table.item(0,5).setText('水晶');w.terms_table.item(0,6).setText('Preferred')
    data=w.collect().data;assert data['terminology']['collections'][0]['entries'][0]['target']=='水晶'
    target=tmp_path/'terms-export.json';monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a: (str(target),''));w.export_terms()
    assert target.exists();w.terms_table.setRowCount(0)
    monkeypatch.setattr(QFileDialog,'getOpenFileName',lambda *a:(str(target),''));w.import_terms();assert w.terms_table.rowCount()==1
    w.terms_table.item(0,1).setCheckState(Qt.Unchecked);assert not w.collect().data['terminology']['collections'][0]['enabled']
    w.terms_table.selectRow(0);w.remove_terms();assert w.terms_table.rowCount()==0

@pytest.mark.conformance('M11-04','automatic_gui')
def test_custom_rule_form_roundtrip_and_switch(window,tmp_path,monkeypatch):
    """Create a named conditional source rule using table controls, save preset, modify selection and reload exactly."""
    w=window;w.add_custom_rule();n=w.custom_rules.rowCount()-1
    for c,v in {1:'required',2:'ID:',3:'Order',4:'WARNING',5:'ID required',6:'Order ID check',7:'source'}.items():w.custom_rules.item(n,c).setText(v)
    for check in w.rule_checks.values():check.setChecked(False)
    data=w.collect().data;rule=data['validators']['custom'][-1];assert rule['name']=='Order ID check' and rule['target']=='source'
    path=tmp_path/'preset.json';monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a:(str(path),''));w.save_preset()
    w.rule_checks['numbers'].setChecked(True);monkeypatch.setattr(QFileDialog,'getOpenFileName',lambda *a:(str(path),''));w.load_preset()
    assert w.collect().data['validators']==data['validators']

@pytest.mark.conformance('M11-05','automatic_gui')
def test_profile_and_existing_import_gui_actions(window,tmp_path,monkeypatch):
    """Save/apply pipeline profile and export source-bound existing-translation template through their real GUI callbacks."""
    w=window;path=tmp_path/'profile.json';monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a:(str(path),''));w.save_profile()
    monkeypatch.setattr(QFileDialog,'getOpenFileName',lambda *a:(str(path),''));monkeypatch.setattr(QMessageBox,'question',lambda *a:QMessageBox.Yes)
    before=w.collect().data['inputs'];w.load_profile();assert w.collect().data['inputs']==before
    path=tmp_path/'existing.json';w.existing_template();payload=json.loads(path.read_text(encoding='utf-8'));assert payload['protocol']=='doscoi-existing-translations-v1'

@pytest.mark.conformance('M11-06','automatic_gui')
def test_independent_reviewer_and_optional_controls(window):
    """Reviewer backend/model changes leave translation untouched; RAG and each quality rule can be configured independently."""
    w=window;before=w.collect().data['engine'];w.bindings['reviewer.backend'][0].setCurrentText('Local LLM');w.bindings['reviewer.engine.model'][0].setText('another-review-model')
    w.bindings['rag.enabled'][0].setChecked(True)
    for check in w.rule_checks.values():check.setChecked(False)
    after=w.collect().data;assert after['engine']==before and not after['validators']['enabled'] and after['rag']['enabled']
    assert after['reviewer']['engine']['model']=='another-review-model'

@pytest.mark.conformance('M11-09','automatic_gui')
def test_unused_transport_settings_explain_scope(window):
    """Non-Ollama thinking and unused reviewer scheduling parameters are disabled with reasons rather than silently accepted."""
    w=window;w.bindings['engine.backend'][0].setCurrentText('OpenAI compatible');w.update_capabilities()
    assert not w.bindings['engine.thinking'][0].isEnabled()
    for key in ['batch_size','concurrency','retries']:
        field=w.bindings['reviewer.engine.'+key][0];assert not field.isEnabled() and field.toolTip()

@pytest.mark.conformance('M11-10','automatic_gui')
def test_quality_severity_and_glossary_group_without_json_editing(window):
    """Select built-in severity with GUI controls and enable/disable a multi-row glossary in one action; no configuration JSON editing required."""
    w=window
    summaries={w.rule_summary.item(n,0).text():[w.rule_summary.item(n,c).text() for c in range(6)] for n in range(w.rule_summary.rowCount())}
    assert summaries['tag_text'][3]=='WARNING' and summaries['ids'][1]=='True' and summaries['ids'][3]=='mandatory'
    index=next(n for n in range(w.rule_summary.rowCount()) if w.rule_summary.item(n,0).text()=='numbers')
    w.rule_summary.selectRow(index);w.selected_rule_severity.setCurrentText('WARNING');w.set_selected_rule_severity()
    assert w.collect().data['validators']['severities']['numbers']=='WARNING'
    for source,target in [('alpha','アルファ'),('beta','ベータ')]:term_row(w.terms_table,{'source':source,'target':target},'Shared group',1)
    w.terms_table.item(0,1).setCheckState(Qt.Unchecked)
    assert w.terms_table.item(1,1).checkState()==Qt.Unchecked
    w.terms_table.item(0,3).setText('10')
    assert w.terms_table.item(1,3).text()=='10'
    assert w.collect().data['terminology']['collections'][0]['priority']==10

@pytest.mark.conformance('M11-07','automatic_gui')
def test_gui_manifest_inspector_matches_actual_state(window,fake_backend):
    """Dashboard/overview model and counts are drawn from the same project and SQLite state as the execution manifest."""
    w=window;run(w.project,backend_factory=fake_backend);w.refresh()
    info=json.loads(w.overview_info.toPlainText());assert info['model']==w.project.data['engine']['model']
    assert info['execution_plan'] and w.current_metrics['translated']==1

@pytest.mark.conformance('M11-08','automatic_gui')
def test_worker_does_not_freeze_gui(window):
    """A slow worker leaves Qt timers/events responsive, reports completion, and returns to an idle state."""
    import time
    from PySide6.QtCore import QTimer
    from PySide6.QtTest import QTest
    pulses=[];timer=QTimer(window);timer.timeout.connect(lambda:pulses.append(1));timer.start(10)
    window.start_job(lambda emit:(time.sleep(.25) or {'contract':'slow operation complete'}))
    for _ in range(80):
        QTest.qWait(10)
        if window.job is not None and not window.job.isRunning() and window.start_button.isEnabled():break
    timer.stop();assert len(pulses)>5 and window.job is not None and not window.job.isRunning()
    assert window.start_button.isEnabled()

@pytest.mark.conformance('M11-MANUAL','manual_gui')
def test_native_windows_manual_requires_separate_evidence():
    """Offscreen automation is not manual Windows verification; native interaction evidence is recorded separately when available."""
    pytest.skip('No manual Windows interaction is claimed by this automated suite')
