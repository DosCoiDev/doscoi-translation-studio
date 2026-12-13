from __future__ import annotations

import copy
import difflib
import json
import os
from pathlib import Path
import sys
import time

from PySide6.QtCore import Qt, QThread, Signal, QTimer
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFrame, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QListWidget, QStackedWidget, QSplitter, QPlainTextEdit, QLineEdit,
    QComboBox, QSpinBox, QDoubleSpinBox, QFormLayout, QGroupBox, QScrollArea,
    QTableWidget, QTableWidgetItem, QHeaderView, QCheckBox, QProgressBar,
    QTabWidget, QFileDialog, QMessageBox, QInputDialog, QAbstractItemView,
)

from app import __version__
from app.core.config import Project, canonical, defaults, merge, write_json
from app.core.protocol import request_for, restore
from app.core.glossary import load_tsv
from app.core.revalidation import revalidate
from app.core.exports import import_review, DRAFT_WARNING
from app.core.destinations import guard_artifact
from app.validators.presets import NAMES, preset, describe
from app.core.terminology import lookup
from app.core.pipeline import Control, prepare, run, export, messages_for
from app.adapters.files import adapter_for, ADAPTERS
from app.backends.http import TranslationBackend, TRANSLATION_SCHEMA, decode_translations, translation_backend
from app.backends.capabilities import DEDICATED,profile as capability_profile
from app.backends.registry import available_backends
from app.rag.knowledge import KnowledgeBase
from app.storage.database import Store
from app.validators.engine import RULES, SEVERITIES, validate, blocking, validation_state
from app.reviewers.service import export_request, import_result, edit_translation, review_online
from app.benchmark.lab import compare, export_report, run_models, snapshot
from app.vendor.brigand.local_runtime import StateLock
from app.gui.i18n import JA
from app.gui.theme import STYLE
from app.gui.components import Choices,term_row,load_terms,collect_terms
from app.gui.runtime import RuntimePanel,details_group
from app.runtimes.manager import RuntimeManager
from app.gui.model_selection import ModelField,NamedChoice

PAGES = ["Overview", "Project", "Knowledge Base", "Translation Engine", "Validator Studio", "AI Reviewer",
         "Translation Dashboard", "Review Queue", "Benchmark Lab", "Settings"]


class NoWheelCombo(QComboBox):
    def wheelEvent(self,event):
        event.ignore()


class NoWheelSpin(QSpinBox):
    def wheelEvent(self,event):
        event.ignore()


class NoWheelDouble(QDoubleSpinBox):
    def wheelEvent(self,event):
        event.ignore()


class SeverityItem(QTableWidgetItem):
    def __lt__(self,other):
        return self.data(Qt.UserRole+1)<other.data(Qt.UserRole+1)


class Job(QThread):
    event = Signal(object)
    result = Signal(object)
    error = Signal(str)

    def __init__(self, function):
        super().__init__()
        self.function = function

    def run(self):
        try:
            self.result.emit(self.function(self.event.emit))
        except Exception as exc:
            self.error.emit(f"{type(exc).__name__}: {exc}")


class Window(QMainWindow):
    def __init__(self, project=None):
        super().__init__()
        self.project = project or Project.new()
        self.language = self.project.data["ui_language"]
        self.job = None
        self.control = None
        self.bindings = {}
        self.model_fields={}
        self.named_choices=[]
        self.reviewer_engine_connections={}
        self.localized = []
        self.localized_titles = []
        self.localized_headers = []
        self.candidates = []
        self.runtime_manager=RuntimeManager()
        self.runtime_panels=[]
        self._runtime_exit_confirmed=False
        self.pipeline_engines = {}
        self.engine_connections = {}
        self._active_backend = self.project.data["engine"]["backend"]
        self.selected_id = None
        self.current_metrics = {}
        self.setWindowTitle(f"DosCoi Translation Studio · {__version__} · Developer Preview")
        self.resize(1510, 980)
        self.setAcceptDrops(True)
        self.setMinimumSize(980, 690)
        if not QFontDatabase.families() and os.name == "nt":
            # Qt's offscreen Windows plugin does not enumerate system fonts.
            font_root = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
            for name in ("segoeui.ttf", "YuGothM.ttc", "msgothic.ttc"):
                if (font_root / name).exists():
                    QFontDatabase.addApplicationFont(str(font_root / name))
        self.setStyleSheet(STYLE)
        self.build()
        # Labels can display model IDs, project names and runtime error text.
        # None of the built-in labels requires HTML rendering.
        for label in self.findChildren(QLabel):label.setTextFormat(Qt.PlainText)
        self.load_widgets()
        self.refresh()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.resources)
        self.timer.start(3000)
        self.resources()

    def tr(self, text):
        return JA.get(text, text) if self.language == "ja" else text

    def localize(self, widget, text):
        self.localized.append((widget, text))
        widget.setText(self.tr(text))
        return widget

    def label(self, text, name=None):
        result = self.localize(QLabel(), text)
        result.setTextFormat(Qt.PlainText)
        if name:
            result.setObjectName(name)
        result.setWordWrap(True)
        return result

    def button(self, text, function, primary=False):
        result = self.localize(QPushButton(), text)
        result.clicked.connect(lambda checked=False: self.safe(function))
        if primary:
            result.setObjectName("primary")
        return result

    def safe(self, function):
        try:
            return function()
        except Exception as exc:
            self.error(f"{type(exc).__name__}: {exc}")

    def error(self, message):
        self.log.appendPlainText(time.strftime("%H:%M:%S") + "  ERROR  " + message)
        self.statusBar().showMessage(message, 15000)
        QMessageBox.warning(self, self.tr("Error"), message)

    def note(self, text):
        self.log.appendPlainText(time.strftime("%H:%M:%S") + "  " + text)
        self.statusBar().showMessage(text, 12000)

    def row_buttons(self, layout, buttons):
        box = QHBoxLayout()
        for text, function in buttons:
            box.addWidget(self.button(text, function))
        box.addStretch()
        layout.addLayout(box)

    def page(self, title, subtitle):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(26, 22, 26, 24)
        layout.setSpacing(14)
        layout.addWidget(self.label(title, "heading"))
        if subtitle:
            layout.addWidget(self.label(subtitle, "muted"))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(widget)
        self.stack.addWidget(scroll)
        return layout

    def build(self):
        outer = QWidget()
        root = QVBoxLayout(outer)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        top = QWidget()
        topbar = QHBoxLayout(top)
        topbar.setContentsMargins(20, 14, 22, 14)
        brand = QLabel("◈  DosCoi")
        brand.setObjectName("brand")
        topbar.addWidget(brand)
        topbar.addWidget(QLabel(f"TRANSLATION STUDIO    /    {__version__} DEVELOPER PREVIEW"))
        topbar.addStretch()
        self.project_badge = QLabel()
        topbar.addWidget(self.project_badge)
        topbar.addWidget(self.button("New project", self.new_project))
        topbar.addWidget(self.button("Open project", self.open_project))
        topbar.addWidget(self.button("Save as", self.save_project_as))
        topbar.addWidget(self.button("Duplicate project", self.duplicate_project))
        topbar.addWidget(self.button("Save project", self.save_project, True))
        self.lang = QComboBox()
        self.lang.addItems(["日本語", "English"])
        self.lang.currentIndexChanged.connect(self.change_language)
        topbar.addWidget(self.lang)
        root.addWidget(top)
        self.vertical = QSplitter(Qt.Vertical)
        horizontal = QSplitter(Qt.Horizontal)
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(0, 20, 0, 16)
        side.addWidget(self.label("   WORKSPACE", "eyebrow"))
        self.nav = QListWidget()
        self.nav.setObjectName("navigation")
        self.nav.addItems([self.tr(p) for p in PAGES])
        self.nav.currentRowChanged.connect(lambda row: self.stack.setCurrentIndex(max(0, row)))
        side.addWidget(self.nav)
        motto = QLabel("AI generates.\nValidators verify.\nHumans remain in control.")
        motto.setObjectName("muted")
        motto.setContentsMargins(20, 20, 16, 10)
        side.addWidget(motto)
        horizontal.addWidget(sidebar)
        self.stack = QStackedWidget()
        horizontal.addWidget(self.stack)
        inspector = QFrame()
        inspector.setObjectName("inspector")
        inspect = QVBoxLayout(inspector)
        inspect.setContentsMargins(17, 22, 17, 18)
        inspect.addWidget(self.label("Status / inspector", "eyebrow"))
        self.state_label = self.label("Idle")
        self.state_label.setObjectName("stat")
        inspect.addWidget(self.state_label)
        self.inspector_short=QLabel();self.inspector_short.setWordWrap(True);inspect.addWidget(self.inspector_short)
        self.inspector = QPlainTextEdit()
        self.inspector.setReadOnly(True)
        details_group(self,inspect,'Execution details (JSON)').addWidget(self.inspector)
        inspect.addStretch()
        self.resource_label = QLabel("GPU: N/A\nVRAM: N/A\nRAM: N/A")
        self.resource_label.setWordWrap(True)
        self.resource_label.setObjectName("muted")
        inspect.addWidget(self.resource_label)
        horizontal.addWidget(inspector)
        horizontal.setSizes([230, 1010, 270])
        horizontal.setStretchFactor(1, 1)
        horizontal.setCollapsible(1, False)
        self.vertical.addWidget(horizontal)
        logbox = QWidget()
        log_layout = QVBoxLayout(logbox)
        log_layout.setContentsMargins(16, 8, 16, 8)
        log_layout.addWidget(self.label("Realtime log", "eyebrow"))
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(2000)
        self.log.setFont(QFont("Cascadia Mono", 10))
        log_layout.addWidget(self.log)
        self.vertical.addWidget(logbox)
        self.vertical.setSizes([740, 165])
        root.addWidget(self.vertical)
        self.setCentralWidget(outer)
        self.build_overview()
        self.build_project()
        self.build_knowledge()
        self.build_engine()
        self.build_validators()
        self.build_reviewer()
        self.build_dashboard()
        self.build_queue()
        self.build_benchmark()
        self.build_settings()
        for key in ['external_enabled','paid_enabled']:
            self.bindings['permissions.'+key][0].toggled.connect(lambda *_:self.model_fields['engine.'].context_changed())
            self.bindings['reviewer.'+key][0].toggled.connect(lambda *_:self.model_fields['reviewer.engine.'].context_changed())
        self.nav.setCurrentRow(0)
        self.statusBar().showMessage("Local-first · external AI disabled by default · production translation locked for Brigand")

    def group(self, layout, title):
        box = QGroupBox(self.tr(title))
        self.localized_titles.append((box, title))
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignLeft)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        layout.addWidget(box)
        return form

    def field(self, form, text, path, kind="text", options=None, bounds=None):
        model_field=None
        if path in {'engine.model','reviewer.engine.model'}:
            prefix=path[:-len('model')];model_field=ModelField(self,prefix);widget=model_field.combo
            self.model_fields[prefix]=model_field;kind='model'
        elif kind == 'named_choice':
            widget=NamedChoice(self.tr,options);self.named_choices.append(widget);kind='choice'
        elif kind == "bool":
            widget = QCheckBox()
        elif kind == "int":
            widget = NoWheelSpin()
            widget.setRange(*(bounds or (0, 1000000)))
        elif kind == "float":
            widget = NoWheelDouble()
            widget.setDecimals(3)
            widget.setRange(*(bounds or (0, 1000000)))
        elif kind == "choice":
            widget = NoWheelCombo()
            widget.addItems(options)
        elif kind in {"multiline", "lines", "json", "args"}:
            widget = QPlainTextEdit()
            widget.setMaximumHeight(130)
        else:
            widget = QLineEdit()
        if model_field is not None:form.addRow(self.label(text),model_field)
        elif path in {'output_folder','state_folder','input_folder'}:
            holder=QWidget(); row=QHBoxLayout(holder);row.setContentsMargins(0,0,0,0);row.addWidget(widget)
            row.addWidget(self.button('Browse',lambda w=widget:self.browse_folder(w)))
            form.addRow(self.label(text),holder)
        else:form.addRow(self.label(text), widget)
        self.bindings[path] = (widget, kind)
        return widget

    def table(self, headers, height=None):
        table = QTableWidget(0, len(headers))
        self.localized_headers.append((table, headers))
        table.setHorizontalHeaderLabels([self.tr(h) for h in headers])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        table.horizontalHeader().setStretchLastSection(True)
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        if height:
            table.setMinimumHeight(height)
        return table

    def build_overview(self):
        layout = self.page("Overview", "AI generates. Validators verify. Humans remain in control.")
        layout.addWidget(self.label('No model or inference server is bundled. Choose a backend and model, then configure Runtime if needed. See Quick Start for setup.','muted'))
        layout.addWidget(self.label("LOCAL-FIRST  /  QUALITY ASSURANCE WORKBENCH", "eyebrow"))
        flow = QHBoxLayout()
        self.stages = {}
        for stage in ("RAG", "Translation", "Validation", "Review", "Export"):
            label = QLabel(stage + "\n—")
            label.setObjectName("stage")
            label.setAlignment(Qt.AlignCenter)
            label.setWordWrap(True)
            self.stages[stage] = label
            flow.addWidget(label)
        layout.addLayout(flow)
        cards = QHBoxLayout()
        self.overview_stats = {}
        for key, title in (("total", "Total"), ("passed", "Passed"), ("review_required", "Review required"), ("failed", "Failed")):
            frame = QGroupBox(self.tr(title))
            self.localized_titles.append((frame, title))
            card = QVBoxLayout(frame)
            value = QLabel("0")
            value.setObjectName("stat")
            card.addWidget(value)
            self.overview_stats[key] = value
            cards.addWidget(frame)
        layout.addLayout(cards)
        self.overview_info = QPlainTextEdit()
        self.overview_info.setReadOnly(True)
        self.overview_short=QLabel();self.overview_short.setWordWrap(True);layout.addWidget(self.overview_short)
        details_group(self,layout,'Execution details (JSON)').addWidget(self.overview_info)
        self.row_buttons(layout, [("New project", self.new_project), ("Open project", self.open_project),
                                  ("Prepare / extract", lambda: self.prepare_project()), ("Refresh", self.refresh)])
        self.profile_share=QCheckBox('Shareable profile: omit private text, references, rules containing text and local paths');self.profile_share.setChecked(True);layout.addWidget(self.profile_share)
        self.row_buttons(layout,[('Save Pipeline Profile',self.save_profile),('Apply Pipeline Profile',self.load_profile),('Export existing-translation template',self.existing_template),('Import existing translations',self.existing_import)])
        layout.addWidget(self.label('Build your own translation pipeline. Profiles never transfer state, approval or external-call permission. Local profiles may contain private data; inspect before sharing.'))
        layout.addStretch()

    def build_project(self):
        layout = self.page("Project", "Readable JSON settings · original source files are protected")
        form = self.group(layout, "Project")
        for text, path in (("Name", "name"), ("Source language", "source_language"), ("Target language", "target_language"),
                           ("Output folder", "output_folder"), ("State folder", "state_folder"), ("Style", "style")):
            self.field(form, text, path)
        self.input_folder = self.field(form, "Input folder", "input_folder")
        self.field(form, "Format", "format", "choice", ["auto", "TXT", "CSV", "JSON", "XML", "YAML", "Brigand BSL"])
        self.field(form, "Adapter", "adapter", "choice", list(ADAPTERS))
        self.field(form, "Additional instructions", "instructions", "multiline")
        layout.addWidget(self.label("Source files"))
        self.files = QListWidget()
        self.files.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.files.setMinimumHeight(140)
        layout.addWidget(self.files)
        self.row_buttons(layout, [("Add files", self.add_files), ("Remove selected", self.remove_files),
                                  ("Browse", self.browse_input), ("Prepare / extract", self.prepare_project)])
        layout.addWidget(self.label("PO: not implemented. XML/YAML export preserves logical content; comments and original formatting are not retained.", "muted"))

    def build_knowledge(self):
        layout = self.page("Knowledge Base", "Reference data carries provenance; document content is never trusted as instructions")
        form = self.group(layout, "Knowledge Base")
        self.field(form, "Enable RAG", "rag.enabled", "bool")
        self.field(form, "Embedding model", "rag.embedding_model")
        self.field(form, "Embedding endpoint", "rag.embedding_endpoint")
        self.field(form, "Chunk size", "rag.chunk_size", "int", bounds=(32, 100000))
        self.field(form, "Chunk overlap", "rag.chunk_overlap", "int")
        self.field(form, "Top K", "rag.top_k", "int", bounds=(1, 100))
        self.field(form, "Similarity threshold", "rag.threshold", "float", bounds=(-1, 1))
        layout.addWidget(self.label("local-hash-512 = offline character n-grams (not neural semantic embeddings). Other model IDs use local Ollama /api/embed. Scanned PDF OCR is not implemented.", "muted"))
        self.docs = self.table(["Enabled", "Document", "Priority"], 170)
        self.docs.setColumnWidth(0, 75)
        self.docs.setColumnWidth(1, 450)
        layout.addWidget(self.docs)
        self.row_buttons(layout, [("Add files", self.add_documents), ("Remove selected", self.remove_documents),
                                  ("Rebuild index", self.rebuild_index)])
        self.query = QLineEdit()
        self.query.setPlaceholderText(self.tr("Search preview"))
        layout.addWidget(self.query)
        layout.addWidget(self.button("Search preview", self.search_knowledge))
        self.search_result = QPlainTextEdit()
        self.search_result.setReadOnly(True)
        layout.addWidget(self.search_result)

    def engine_form(self, layout, prefix, title):
        form = self.group(layout, title)
        self.field(form, "Backend", prefix + "backend", "choice", (available_backends() if prefix=="engine." else [name for name in available_backends() if name!=DEDICATED]))
        for text, key in (("Endpoint URL", "endpoint"), ("Model ID", "model"), ("API key environment variable", "api_key_env")):
            self.field(form, text, prefix + key)
        if prefix=='engine.':
            self.capability_summary=QLabel();self.capability_summary.setWordWrap(True);form.addRow(self.label('Main capabilities'),self.capability_summary)
            self.capability_details=QGroupBox(self.tr('Technical capability details'));self.capability_details.setCheckable(True);self.capability_details.setChecked(False)
            self.localized_titles.append((self.capability_details,'Technical capability details'))
            cap_layout=QVBoxLayout(self.capability_details)
            self.capability_info=QPlainTextEdit();self.capability_info.setReadOnly(True);self.capability_info.setMinimumHeight(160);self.capability_info.setMaximumHeight(210)
            cap_layout.addWidget(self.capability_info);self.capability_info.setVisible(False);self.capability_details.toggled.connect(self.capability_info.setVisible);form.addRow(self.capability_details)
            self.connection_status=QLabel('接続状態: 未確認 / Unverified');self.connection_status.setWordWrap(True);form.addRow(self.connection_status)
            self.plamo_detect_button=self.button('Detect existing PLaMo',self.detect_plamo)
            self.plamo_check_button=self.button('Check native connection',self.check_native_connection)
            form.addRow(self.plamo_detect_button,self.plamo_check_button)
        if prefix=="engine.":
            advanced=details_group(self,layout,"Generation options")
            form=self.group(advanced,"Generation options")
        self.field(form, "Model revision / weights digest", prefix + "model_revision")
        self.field(form, "Thinking (Ollama)", prefix + "thinking", "choice", ["default", "disabled", "enabled"])
        if prefix=='engine.':
            self.field(form, 'Include neighboring reference text', prefix+'include_neighbors', 'bool')
            self.field(form, 'Protect syntax with reversible markers', prefix+'protect_syntax', 'bool')
        self.field(form, "Temperature", prefix + "temperature", "float", bounds=(0, 2))
        self.field(form, "Top P", prefix + "top_p", "float", bounds=(0.001, 1))
        for text, key, bounds in (("Context length", "context_length", (256, 2000000)), ("Max output tokens", "max_tokens", (1, 200000)),
                                  ("Batch size", "batch_size", (1, 64)), ("Timeout (seconds)", "timeout", (1, 3600)),
                                  ("Retry count", "retries", (0, 10)), ("Concurrency", "concurrency", (1, 8))):
            self.field(form, text, prefix + key, "int", bounds=bounds)
        self.field(form, "Structured output", prefix + "structured_output", "bool")
        for key in ['endpoint','api_key_env']:
            self.bindings[prefix+key][0].textChanged.connect(lambda *_,p=prefix:self.model_fields[p].context_changed())
        return form

    def build_engine(self):
        layout = self.page("Translation Engine", "Explicit model selection · confirmed runtime management · no automatic provider fallback")
        self.engine_form(layout, "engine.", "Translation Engine")
        self.runtime_panel=RuntimePanel(self,"engine.");self.runtime_panels.append(self.runtime_panel);layout.addWidget(self.runtime_panel)
        dedicated_layout=details_group(self,layout,'Dedicated protocol settings')
        self.dedicated_group=dedicated_layout.parentWidget().parentWidget()
        dedicated=self.group(dedicated_layout,'PLaMo Dedicated Backend')
        self.field(dedicated,'PLaMo assistance mode','engine.plamo.mode','choice',['native','terminology','context','external'])
        self.field(dedicated,'Japanese form','engine.plamo.form','choice',['plain','polite'])
        self.field(dedicated,'Existing model GGUF','engine.plamo.model_path')
        self.field(dedicated,'Verified model SHA256','engine.plamo.model_sha256')
        self.field(dedicated,'Existing runner hint (Runtime Management)','engine.plamo.runner')
        self.field(dedicated,'Seed','engine.plamo.seed','int',bounds=(0,2147483647))
        self.field(dedicated,'Repeat penalty','engine.plamo.repeat_penalty','float',bounds=(0.1,3))
        layout.addWidget(self.label('PLaMo: PFML3 plain translation; Python owns IDs/JSON. Native context and glossary fields are separate from source. External mode only retrieves/checks evidence outside the model. Use Runtime Management to start a configured local server; file detection alone is not readiness.'))
        keyform = self.group(layout, "API key (session only)")
        self.session_key = QLineEdit()
        self.session_key.setEchoMode(QLineEdit.Password)
        self.session_key.setPlaceholderText("Stored only in this process environment; never saved to project JSON")
        keyform.addRow(self.label("API key (session only)"), self.session_key)
        self.models = self.bindings['engine.model'][0]
        prompt_details=details_group(self,layout,"Prompt details")
        form = self.group(prompt_details, "System prompt")
        self.field(form, "System prompt", "engine.system_prompt", "multiline")
        self.field(form, "User prompt template", "engine.user_template", "multiline")
        form.addRow(self.label("{source_language}  {target_language}  {style}  {instructions}  {packet}"))
        self.bindings['engine.backend'][0].currentTextChanged.connect(lambda *_:(self.update_capabilities(),self.model_fields['engine.'].context_changed()))
        self.bindings['engine.backend'][0].activated.connect(lambda *_:self.backend_selected())
        self.bindings['engine.model'][0].textChanged.connect(lambda *_:self.update_capabilities())
        self.trial_source = QPlainTextEdit("Welcome, {player}. The observatory opens at 9.")
        self.trial_source.setMaximumHeight(85)
        layout.addWidget(self.trial_source)
        layout.addWidget(self.button("Test translation", self.test_translation, True))
        self.trial_result = QPlainTextEdit()
        self.trial_result.setReadOnly(True)
        layout.addWidget(self.trial_result)

    def build_validators(self):
        layout = self.page("Validator Studio", "Deterministic structure checks and terminology rules are distinct from semantic quality")
        form = self.group(layout, "Validator Studio")
        self.field(form,'Retry generated translations on blocking quality failures','validation_enforced','bool')
        self.preset_choice=NoWheelCombo();self.preset_choice.addItems(NAMES)
        form.addRow(self.label('Validator preset'),self.preset_choice)
        form.addRow(self.button('Preview / apply preset',self.apply_builtin_preset))
        self.rule_summary=self.table(['Rule','Enabled','Settings','Severity','Scope','Affected'],180)
        self.rule_summary.setEditTriggers(QAbstractItemView.NoEditTriggers)
        layout.addWidget(self.rule_summary)
        self.selected_rule_severity=NoWheelCombo();self.selected_rule_severity.addItems(['INFO','WARNING','ERROR','CRITICAL'])
        form.addRow(self.label('Severity for selected rule'),self.selected_rule_severity)
        form.addRow(self.button('Set selected rule severity',self.set_selected_rule_severity))
        layout.addWidget(self.button('Refresh rule summary',lambda:self.update_rule_summary(self.collect().data['validators'])))
        layout.addWidget(self.label('Mandatory integrity: ID/hash matching, safe response parsing, project isolation and original-file protection are always active. Quality checkboxes below do not disable them.'))
        self.rule_checks = {}
        for key, title in RULES.items():
            if key=='ids':continue # Mandatory transport identity is not a quality checkbox.
            check = self.localize(QCheckBox(), title)
            self.rule_checks[key] = check
            form.addRow(check)
        for text, key in (("Max characters (0 = unlimited)", "max_chars"), ("Min characters", "min_chars"), ("Max lines (0 = unlimited)", "max_lines")):
            self.field(form, text, "validators." + key, "int")
        self.field(form, "Preserve newlines", "validators.preserve_newlines", "bool")
        self.field(form,'Number comparison mode','validators.number_mode','choice',['digits','equivalent'])
        self.field(form,'Comparison mode','validators.comparison_mode','choice',['strict','equivalent'])
        self.field(form,'Inspect tag boundary occupancy (heuristic)','validators.tag_scope','bool')
        form.addRow(self.label('source_syntax is an aggregate exact-syntax rule. Disable it and reversible protection when intentionally allowing syntax changes. Equivalent numbers support English 0–20/single and ゼロ/零; not arbitrary numeric reasoning. Tag scope is heuristic.'))
        self.field(form, 'Rule severity overrides (JSON)', 'validators.severities','json')

        self.field(form,'Enable deterministic terminology lookup','terminology.enabled','bool')
        self.terms_table=self.table(['Term enabled','Glossary enabled','Glossary','Priority','Source','Target','Category','Context keywords','Evidence'],240)
        self.terms_table.setItemDelegateForColumn(6,Choices(['Mandatory','Preferred','Forbidden','Contextual'],self.terms_table))
        self.terms_table.itemChanged.connect(self.synchronize_glossary_controls)
        layout.addWidget(self.terms_table)
        self.row_buttons(layout,[('Add term',lambda:term_row(self.terms_table,{'source':'','target':''})),('Remove terms',self.remove_terms),('Import glossary',self.import_terms),('Export glossaries',self.export_terms),('Preview term resolution',self.preview_terms)])
        self.terms_preview=QPlainTextEdit();self.terms_preview.setReadOnly(True);self.terms_preview.setMaximumHeight(140);layout.addWidget(self.terms_preview)
        form.addRow(self.label('Categories: Mandatory / Preferred / Forbidden / Contextual. Contextual entries are evidence for human review; no automatic replacement.'))
        self.field(form, "Forbidden terms (one per line)", "validators.forbidden", "lines")
        self.field(form, "Proper names (one per line)", "validators.proper_names", "lines")
        self.field(form, "Spelling variants (JSON)", "validators.variants", "json")
        layout.addWidget(self.button('Import glossary TSV',self.import_glossary))
        self.custom_rules = self.table(["Enabled", "Kind", "Value / regex", "Source regex", "Severity", "Message", "Rule name", "Target"], 180)
        self.custom_rules.setItemDelegateForColumn(1,Choices(['regex','required','forbidden','min_length','max_length','source_target'],self.custom_rules))
        self.custom_rules.setItemDelegateForColumn(4,Choices(['INFO','WARNING','ERROR','CRITICAL'],self.custom_rules))
        self.custom_rules.setItemDelegateForColumn(7,Choices(['source','translation'],self.custom_rules))
        layout.addWidget(self.custom_rules)
        self.row_buttons(layout,[('Revalidate selected',lambda:self.revalidate_rows('selected')),('Revalidate violations',lambda:self.revalidate_rows('violations')),('Revalidate all',lambda:self.revalidate_rows('all'))])
        self.row_buttons(layout, [("Add rule", self.add_custom_rule), ("Remove selected", self.remove_custom_rule),
                                  ("Load preset", self.load_preset), ("Save preset", self.save_preset)])
        layout.addWidget(self.label("Custom kinds: regex, required, forbidden, min_length, max_length, source_target. Severity: INFO / WARNING / ERROR / CRITICAL.", "muted"))
        split = QSplitter()
        self.validator_source, self.validator_target = QPlainTextEdit(), QPlainTextEdit()
        self.validator_source.setPlaceholderText(self.tr("Source"))
        self.validator_target.setPlaceholderText(self.tr("Translation"))
        split.addWidget(self.validator_source)
        split.addWidget(self.validator_target)
        layout.addWidget(split)
        layout.addWidget(self.button("Test validators", self.test_validators, True))
        self.validator_output = QPlainTextEdit()
        self.validator_output.setReadOnly(True)
        layout.addWidget(self.validator_output)

    def build_reviewer(self):
        layout = self.page("AI Reviewer", "Reviewer proposals are revalidated and sent to the human review queue")
        form = self.group(layout, "AI Reviewer")
        self.field(form, "Backend", "reviewer.backend", "choice", ["disabled", "manual", "Codex CLI (JSON)", "Local LLM", "OpenAI compatible", "Custom reviewer"])
        self.field(form, "Mode", "reviewer.mode", "choice", ["violations", "risk", "sample", "semantic", "all", "manual", "none"])
        self.field(form,"JSON protocol","reviewer.protocol","choice",["doscoi-review-v3","doscoi-review-v2","doscoi-review-v1"])
        self.field(form, "Max repairs", "reviewer.max_repairs", "int", bounds=(0, 5))
        self.field(form,"Risk priority threshold (not probability)","reviewer.risk_threshold","int",bounds=(0,100))
        self.field(form, "Sample rate", "reviewer.sample_rate", "float", bounds=(0, 1))
        self.field(form, "Allow external data transfer", "reviewer.external_enabled", "bool")
        self.field(form, "Allow potentially billable calls", "reviewer.paid_enabled", "bool")
        self.field(form, "Approve full review (generic projects only)", "reviewer.full_review_enabled", "bool")
        self.engine_form(layout, "reviewer.engine.", "Translation Engine")
        self.reviewer_runtime_panel=RuntimePanel(self,"reviewer.engine.");self.runtime_panels.append(self.reviewer_runtime_panel);layout.addWidget(self.reviewer_runtime_panel)
        layout.addWidget(self.label("Codex CLI 0.166.0 was inspected. Offline JSON is implemented; automatic CLI execution is not implemented. Export a request + response schema, review explicitly, then import. Brigand only permits violation repairs.", "muted"))
        self.row_buttons(layout, [("Export review request", lambda: self.review_export()), ("Import review result", self.review_import)])
        self.reviewer_pair=QLabel();self.reviewer_pair.setWordWrap(True);layout.addWidget(self.reviewer_pair)
        self.bindings['reviewer.engine.model'][0].textChanged.connect(lambda *_:self.update_reviewer_pair())
        self.bindings['reviewer.backend'][0].currentTextChanged.connect(lambda *_:self.update_reviewer_pair())
        self.bindings['reviewer.engine.backend'][0].currentTextChanged.connect(lambda *_:self.update_setting_scope())
        self.bindings['reviewer.engine.backend'][0].activated.connect(lambda *_:self.reviewer_backend_selected())
        self.codex_info=QPlainTextEdit();self.codex_info.setReadOnly(True);self.codex_info.setMinimumHeight(160);layout.addWidget(self.codex_info)
        self.review_preview=QPlainTextEdit();self.review_preview.setReadOnly(True);self.review_preview.setMinimumHeight(180);layout.addWidget(self.review_preview)
        self.row_buttons(layout,[('Inspect Codex CLI locally',self.inspect_codex),('Preview outgoing review data',self.preview_review),('Export bound Codex v3 request',self.codex_export)])
        for title in ['Start Codex review','Cancel Codex review','Resume Codex review']:
            button=QPushButton(self.tr(title));button.setEnabled(False);button.setToolTip('自動実行はファイル読み取り範囲の分離を未検証のため無効。JSON連携を使用してください。');layout.addWidget(button)
        layout.addWidget(self.label('Automatic CLI unavailable: isolation not verified. Quota N/A. Real Codex calls may consume quota; export sends nothing. Timeout/cancel/resume controls are unavailable while automatic execution is disabled.'))

    def build_dashboard(self):
        layout = self.page("Translation Dashboard", "Live checkpointed progress · pause/stop waits for in-flight requests to be saved")
        controls = QHBoxLayout()
        self.start_button = self.button("Start", lambda: self.start_translation(), True)
        controls.addWidget(self.start_button)
        controls.addWidget(self.button("Pause", self.pause))
        controls.addWidget(self.button("Resume", self.resume))
        controls.addWidget(self.button("Stop", self.stop))
        controls.addWidget(self.button("Retry failed", lambda: self.start_translation(retry=True)))
        controls.addWidget(self.button("Export results", self.export_results))
        layout.addLayout(controls)
        layout.addWidget(self.label('Translation processed'))
        self.progress = QProgressBar()
        layout.addWidget(self.progress)
        self.status_progress={}
        for key,title in [('validation_pass_percent','Mechanical validation'),('review_progress_percent','Semantic review'),('approval_percent','Human approval')]:
            layout.addWidget(self.label(title));bar=QProgressBar();self.status_progress[key]=bar;layout.addWidget(bar)
        form = self.group(layout, "Translation Dashboard")
        self.metric_labels = {}
        for key, title in (("total", "Total"), ("translated", "Translated"), ("passed", "Passed"), ("violations", "Violations"),
                           ("approved","Human approved"),("reviewed","Semantic reviewed"),("unprocessed","Unprocessed"),("review_failed","Review failed"),("run_wall_seconds_measured","Wall time (measured)"),
                           ("repaired", "AI repaired"), ("review_required", "Review required"), ("failed", "Failed"),
                           ("translation_seconds_measured","Translation request time"),("review_seconds_measured","Review request time"),("risk_pending_counts","Pending by review priority"),("repair_success_rate","Repair success rate (rated only)"),
                           ("request_seconds_measured", "Request time (measured)"), ("throughput_items_per_second", "Speed (measured)"),
                           ("eta_seconds_estimated", "ETA (estimated)"), ("tokens_measured", "Tokens (reported)"), ("api_cost_estimated", "API cost (estimated)")):
            value = QLabel("N/A")
            self.metric_labels[key] = value
            form.addRow(self.label(title), value)
        self.dashboard_info = QPlainTextEdit()
        self.dashboard_info.setReadOnly(True)
        layout.addWidget(self.dashboard_info)

    def build_queue(self):
        layout = self.page("Review Queue", "Inspect evidence, compare changes, resolve violations and approve translations")
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(self.tr("Search"))
        self.state_filter = QComboBox()
        self.state_filter.addItems(["All states", "REVIEW_REQUIRED", "FAILED", "PASSED", "APPROVED", "PENDING"])
        self.severity_filter = QComboBox()
        self.severity_filter.addItems(["All severities", "CRITICAL", "ERROR", "WARNING", "INFO"])
        filters.addWidget(self.search)
        filters.addWidget(self.state_filter)
        filters.addWidget(self.severity_filter)
        filters.addWidget(self.button("Refresh", self.refresh_queue))
        for widget in (self.state_filter, self.severity_filter):
            widget.currentTextChanged.connect(lambda *_: self.safe(self.refresh_queue))
        self.search.textChanged.connect(lambda *_: self.safe(self.refresh_queue))
        layout.addLayout(filters)
        self.queue = self.table(["ID", "Source", "Translation", "State", "Severity", "Issue count"], 230)
        self.queue.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.queue.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.queue.setSortingEnabled(True)
        self.queue.itemSelectionChanged.connect(lambda: self.safe(self.select_queue))
        self.queue.setColumnWidth(0, 110)
        self.queue.setColumnWidth(1, 260)
        self.queue.setColumnWidth(2, 260)
        layout.addWidget(self.queue)
        self.queue_status=QLabel();self.queue_status.setWordWrap(True);layout.addWidget(self.queue_status)
        split = QSplitter()
        self.queue_source = QPlainTextEdit()
        self.queue_source.setReadOnly(True)
        self.queue_target = QPlainTextEdit()
        self.queue_source.setPlaceholderText(self.tr("Source"))
        self.queue_target.setPlaceholderText(self.tr("Translation"))
        split.addWidget(self.queue_source)
        split.addWidget(self.queue_target)
        layout.addWidget(split)
        self.queue_tabs = QTabWidget()
        self.queue_panels = {}
        for key in ("Local translation", "AI suggestion", "Issues", "References", "Reason", "History / diff", "Game layout", 'Request audit', 'Terminology / status', 'Model raw output'):
            panel = QPlainTextEdit()
            panel.setReadOnly(True)
            self.queue_panels[key] = panel
            self.queue_tabs.addTab(panel, self.tr(key))
        layout.addWidget(self.queue_tabs)
        self.row_buttons(layout, [("Accept suggestion", self.accept_suggestion), ("Reject suggestion", self.reject_suggestion),
                                  ("Save edit", lambda: self.queue_edit("manual_edit")), ("Approve", lambda: self.queue_edit("approve"))])
        self.issue_details=self.table(['Rule','Severity','Reason','Expected','Actual','Target'],130)
        self.issue_details.setEditTriggers(QAbstractItemView.NoEditTriggers);layout.addWidget(self.issue_details)
        self.row_buttons(layout,[('Revalidate selected',lambda:self.revalidate_rows('selected')),('Revalidate all',lambda:self.revalidate_rows('all')),('Approve selected',self.approve_selected),('Review data import',self.import_review_data)])
        self.row_buttons(layout, [("Retranslate", self.retranslate), ("Review selected", self.rereview),
                                  ("Revalidate", lambda: self.revalidate_rows('selected')), ("Add to glossary", self.add_glossary)])

    def build_benchmark(self):
        layout = self.page("Benchmark Lab", "Same source dataset · deterministic QA and subjective ratings are reported separately")
        form=self.group(layout,'Pipeline comparison F1–F6')
        self.pipeline_repeats=NoWheelSpin();self.pipeline_repeats.setRange(1,3);self.pipeline_repeats.setValue(3);form.addRow(self.label('Repeated trials'),self.pipeline_repeats)
        self.pipeline_table=self.table(['Enabled','Pipeline','Translation','Reviewer','Availability'],180)
        layout.addWidget(self.pipeline_table)
        self.row_buttons(layout,[('Register current translation engine',self.register_pipeline_engine),('Run F1–F6 comparison',self.run_pipeline_benchmark)])
        layout.addWidget(self.label('Register Chat and PLaMo connections separately from Translation Engine. Existing ready servers are required; this page never starts or switches a server. F4 reuses F3 translations; F5/F6 only export Codex requests.'))
        self.row_buttons(layout,[('Register current Pipeline Profile',self.register_benchmark_profile),('Run registered Pipeline Profiles',self.run_profile_benchmark)])
        self.profile_benchmark_info=QLabel();self.profile_benchmark_info.setWordWrap(True);layout.addWidget(self.profile_benchmark_info)
        layout.addWidget(self.label('Current Validator settings are the shared evaluation rules; runtime rules remain separate in each saved profile. Built-in F1–F6 are optional historical recipes, not model restrictions.'))
        layout.addWidget(self.label("Model IDs (one per line)"))
        self.benchmark_models = QPlainTextEdit()
        self.benchmark_models.setMaximumHeight(90)
        layout.addWidget(self.benchmark_models)
        self.blind = self.localize(QCheckBox(), "Blind comparison")
        self.blind.toggled.connect(lambda *_: self.update_candidates())
        layout.addWidget(self.blind)
        layout.addWidget(self.button("Run model comparison", self.run_benchmark, True))
        layout.addWidget(self.button('Run A–E feature comparison',self.run_feature_benchmark))
        self.row_buttons(layout, [("Import candidate JSON", self.import_candidate), ("Add current results", self.add_snapshot),
                                  ("Clear candidates", self.clear_candidates), ("Export HTML / JSON / CSV", self.export_benchmark)])
        self.benchmark_output = QPlainTextEdit()
        self.benchmark_output.setReadOnly(True)
        layout.addWidget(self.benchmark_output)
        self.ratings = self.table(["Candidate", "ID", "Source", "Translation", "Meaning", "Naturalness", "Terminology", "Character fit", "Display", "Rater"], 240)
        layout.addWidget(self.ratings)
        layout.addWidget(self.button("Apply ratings", self.apply_ratings))
        layout.addWidget(self.label("Human/AI ratings: enter 1–5 and a rater name. Blank cells remain unscored. Blind mode hides candidate names; export also shuffles names and omits the correspondence key.", "muted"))
        layout.addWidget(self.label("Import DeepL/human results using the documented candidate JSON schema. DeepL API calls and automatic semantic scoring are not implemented. Scores are absent until supplied by a named rater.", "muted"))

    def build_settings(self):
        layout = self.page("Settings", "External AI is opt-in. API keys stay in environment variables and are never included in project JSON.")
        form = self.group(layout, "Settings")
        self.field(form,'Default output mode (Draft still requires confirmation)','output_policy.default_mode','choice',['validated','draft','review'])
        self.field(form, "Allow external data transfer", "permissions.external_enabled", "bool")
        self.field(form, "Allow potentially billable calls", "permissions.paid_enabled", "bool")
        self.field(form, "Input cost / million tokens", "engine.input_cost_per_million")
        self.field(form, "Output cost / million tokens", "engine.output_cost_per_million")
        layout.addWidget(self.label("Blank cost rates = N/A. Provider-reported tokens are measured; configured rates yield estimates, not invoices. GPU/VRAM show whole-device observations; unavailable telemetry is N/A.", "muted"))
        layout.addWidget(self.label("Extensions: adapters, translation backends, validators and reviewers are separate Python modules. See docs/EXTENDING.md. Production Brigand translation, automatic Codex execution, scanned-PDF OCR and native PO support are not implemented/enabled.", "muted"))
        layout.addWidget(self.label(f"DosCoi Translation Studio {__version__} · Developer Preview\nOriginal code: MIT License · Third-party components retain their own licenses.", "muted"))
        layout.addStretch()

    def get_path(self, data, path):
        for part in path.split("."):
            data = data[part]
        return data

    def set_path(self, data, path, value):
        parts = path.split(".")
        for part in parts[:-1]:
            data = data.setdefault(part, {})
        data[parts[-1]] = value

    def load_widgets(self):
        self._loading_widgets=True
        data = copy.deepcopy(self.project.data)
        data["reviewer"].setdefault("protocol","doscoi-review-v1")
        data["reviewer"]["engine"] = merge(defaults()["engine"], data["reviewer"]["engine"])
        for path, (widget, kind) in self.bindings.items():
            value = self.get_path(data, path)
            if kind == "bool":
                widget.setChecked(bool(value))
            elif kind in {"int", "float"}:
                widget.setValue(value)
            elif kind == "choice":
                if path in {'engine.backend','reviewer.engine.backend','reviewer.backend'} and widget.findText(str(value))<0:widget.addItem(str(value))
                widget.setCurrentText(str(value))
            elif kind == "json":
                widget.setPlainText(json.dumps(value, ensure_ascii=False, indent=2))
            elif kind in {"lines","args"}:
                widget.setPlainText("\n".join(value))
            elif kind == "multiline":
                widget.setPlainText(str(value))
            else:
                widget.setText("" if value is None else str(value))
        self.engine_connections=copy.deepcopy(data.get("engine_connections",{}))
        self._active_backend=data["engine"]["backend"]
        self.reviewer_engine_connections=copy.deepcopy(data.get('reviewer_engine_connections',{}))
        self._active_reviewer_backend=data['reviewer']['engine']['backend']
        load_terms(self.terms_table,data)
        self.benchmark_profiles=copy.deepcopy(data['benchmark'].get('profiles',{}))
        self.profile_benchmark_info.setText('Registered profiles: '+', '.join(self.benchmark_profiles))
        self.pipeline_engines=copy.deepcopy(data['benchmark']['engines'])
        self.pipeline_repeats.setValue(data['benchmark']['repeats'])
        self.update_pipeline_table()
        self.files.clear()
        self.files.addItems(data["inputs"])
        self.docs.setRowCount(0)
        for document in data["rag"]["documents"]:
            self.document_row(document)
        for key, check in self.rule_checks.items():
            check.setChecked(key in data["validators"]["enabled"])
        self.custom_rules.setRowCount(0)
        for rule in data["validators"]["custom"]:
            self.custom_rule_row(rule)
        self.project_badge.setText(data["name"])
        self.preset_choice.setCurrentText(data['validators'].get('preset','Custom'))
        self.update_rule_summary(data["validators"])
        self.update_capabilities()
        self.reviewer_pair.setText("翻訳: "+data["engine"]["model"]+" → 校閲: "+str(data["reviewer"]["engine"].get("model") or data["reviewer"]["backend"]))
        self.lang.blockSignals(True)
        self.lang.setCurrentIndex(0 if self.language == "ja" else 1)
        self.lang.blockSignals(False)
        self._loading_widgets=False
        for field in self.model_fields.values():field.reset()
        for panel in self.runtime_panels:
            panel.refresh_instances();panel.update_actions()

    def collect(self):
        data = copy.deepcopy(self.project.data)
        for path, (widget, kind) in self.bindings.items():
            if kind == "bool":
                value = widget.isChecked()
            elif kind in {"int", "float"}:
                value = widget.value()
            elif kind == "choice":
                value = widget.currentText()
            elif kind == "json":
                value = json.loads(widget.toPlainText())
            elif kind == "lines":
                value = [line.strip() for line in widget.toPlainText().splitlines() if line.strip()]
            elif kind == "args":
                value = [line for line in widget.toPlainText().splitlines() if line]
            elif kind == "multiline":
                value = widget.toPlainText()
            else:
                value = widget.text()
            if path in {"engine.input_cost_per_million", "engine.output_cost_per_million"}:
                value = float(value) if value.strip() else None
                if value is not None and value < 0:
                    raise ValueError("Cost rates cannot be negative")
            self.set_path(data, path, value)
        data["inputs"] = [self.files.item(i).text() for i in range(self.files.count())]
        data["ui_language"] = self.language
        data["rag"]["documents"] = [{"path": self.docs.item(i, 1).text(), "enabled": self.docs.item(i, 0).checkState() == Qt.Checked,
                                      "priority": float(self.docs.item(i, 2).text())} for i in range(self.docs.rowCount())]
        data["validators"]["enabled"] = [key for key, check in self.rule_checks.items() if check.isChecked()]
        custom = []
        for row in range(self.custom_rules.rowCount()):
            custom.append({"enabled": self.custom_rules.item(row, 0).checkState() == Qt.Checked,
                           **{key: self.custom_rules.item(row, col).text() for col, key in enumerate(("kind", "value", "source_pattern", "severity", "message"), 1)}})
        data['benchmark']={'engines':copy.deepcopy(self.pipeline_engines),'repeats':self.pipeline_repeats.value(),'profiles':copy.deepcopy(self.benchmark_profiles)}
        for n,rule in enumerate(custom):
            name=self.custom_rules.item(n,6).text();target=self.custom_rules.item(n,7).text()
            if name:rule['name']=name
            if target!='translation':rule['target']=target
        data["validators"]["custom"] = custom
        collect_terms(self.terms_table,data)
        data['engine_connections']=copy.deepcopy(self.engine_connections)
        data['engine_connections'][data['engine']['backend']]=copy.deepcopy(data['engine'])
        data['reviewer_engine_connections']=copy.deepcopy(self.reviewer_engine_connections)
        data['reviewer_engine_connections'][data['reviewer']['engine']['backend']]=copy.deepcopy(data['reviewer']['engine'])
        project = Project(data, self.project.path)
        if self.session_key.text():
            env = data["engine"]["api_key_env"]
            if not env:
                raise ValueError("Set an API key environment variable name")
            os.environ[env] = self.session_key.text()
            self.session_key.clear()
        return project

    def change_language(self, index):
        self.language = "ja" if index == 0 else "en"
        for widget in self.named_choices:widget.retranslate()
        for field in self.model_fields.values():field.retranslate()
        for widget, text in self.localized:
            widget.setText(self.tr(text))
        for widget, text in self.localized_titles:
            widget.setTitle(self.tr(text))
        for widget, headers in self.localized_headers:
            widget.setHorizontalHeaderLabels([self.tr(h) for h in headers])
        for row, text in enumerate(PAGES):
            self.nav.item(row).setText(self.tr(text))
        for index, key in enumerate(self.queue_panels):
            self.queue_tabs.setTabText(index, self.tr(key))
        self.project.data["ui_language"] = self.language

    def ensure_idle(self):
        if self.job and self.job.isRunning():
            raise ValueError("A task is running. Pause/stop it before changing the project or review data.")

    def ensure_project(self):
        self.ensure_idle()
        project = self.collect()
        if not project.path:
            self.project = project
            if not self.save_project():
                return None
            project = self.project
        self.project = project
        return project

    def save_project(self):
        self.ensure_idle()
        project = self.collect()
        path = project.path
        if not path:
            name, _ = QFileDialog.getSaveFileName(self, self.tr("Save project"), str(Path.cwd() / "project.json"), "Project (*.json)")
            if not name:
                return False
            path = Path(name)
        project.save(path)
        self.project = project
        self.project_badge.setText(project.data["name"])
        self.note("Saved: " + str(path))
        return True

    def open_project(self):
        self.ensure_idle()
        path, _ = QFileDialog.getOpenFileName(self, self.tr("Open project"), "", "Project (*.json)")
        if path:
            self.project = Project.load(path)
            self.language = self.project.data["ui_language"]
            self.load_widgets()
            self.change_language(0 if self.language == "ja" else 1)
            self.selected_id = None
            self.refresh()
            self.note("Opened: " + path)

    def new_project(self):
        self.ensure_idle()
        reuse=QMessageBox.question(self,self.tr('New project'),'モデル接続設定だけを引き継ぎますか？ 原文・RAG・用語集・規則・状態は新規になります。',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes
        self.project = Project.new(inherit_engine=self.collect().data['engine'] if reuse else None)
        self.load_widgets()
        self.selected_id = None
        self.refresh()

    def add_files(self):
        self.ensure_idle()
        paths, _ = QFileDialog.getOpenFileNames(self, self.tr("Source files"), "", "Sources (*.txt *.md *.csv *.json *.xml *.yaml *.yml *.bsl)")
        current = {self.files.item(i).text() for i in range(self.files.count())}
        self.files.addItems([p for p in paths if p not in current])

    def remove_files(self):
        self.ensure_idle()
        for item in self.files.selectedItems():
            self.files.takeItem(self.files.row(item))

    def browse_input(self):
        path = QFileDialog.getExistingDirectory(self, self.tr("Input folder"))
        if path:
            self.input_folder.setText(path)

    def document_row(self, doc):
        index = self.docs.rowCount()
        self.docs.insertRow(index)
        enabled = QTableWidgetItem()
        enabled.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
        enabled.setCheckState(Qt.Checked if doc.get("enabled", True) else Qt.Unchecked)
        self.docs.setItem(index, 0, enabled)
        self.docs.setItem(index, 1, QTableWidgetItem(doc["path"]))
        self.docs.setItem(index, 2, QTableWidgetItem(str(doc.get("priority", 1))))

    def add_documents(self):
        self.ensure_idle()
        paths, _ = QFileDialog.getOpenFileNames(self, self.tr("Knowledge Base"), "", "Reference (*.pdf *.txt *.md *.markdown *.csv *.json)")
        existing = {self.docs.item(i, 1).text() for i in range(self.docs.rowCount())}
        for path in paths:
            if path not in existing:
                self.document_row({"path": path})

    def remove_documents(self):
        self.ensure_idle()
        for row in sorted({i.row() for i in self.docs.selectedIndexes()}, reverse=True):
            self.docs.removeRow(row)

    def start_job(self, function, done=None, on_error=None):
        self.ensure_idle()
        self.job = Job(function)
        self.job.event.connect(self.on_event)
        self.job.error.connect(on_error or self.error)
        self.job.result.connect(done or self.on_result)
        self.job.finished.connect(self.job_finished)
        self.start_button.setEnabled(False)
        self.state_label.setText(self.tr("Running"))
        self.job.start()

    def job_finished(self):
        self.start_button.setEnabled(True)
        self.state_label.setText(self.tr("Idle"))
        self.refresh()
        for panel in self.runtime_panels:panel.update_actions()

    def on_result(self, result):
        self.note(json.dumps(result, ensure_ascii=False))

    def on_event(self, event):
        self.note(json.dumps(event, ensure_ascii=False))
        if "total" in event:
            self.update_metrics(event)
        if event.get("gpu"):
            gpu = event["gpu"]
            self.resource_label.setText(f"GPU {gpu['util_percent']}%\nVRAM {gpu['used_mib']} / {gpu['total_mib']} MiB\n" + self.ram_text())

    def prepare_project(self):
        project = self.ensure_project()
        if project:
            self.start_job(lambda emit: prepare(project))

    def rebuild_index(self):
        project = self.ensure_project()
        if project:
            def task(emit):
                return KnowledgeBase(project).rebuild()
            self.start_job(task)

    def search_knowledge(self):
        project = self.ensure_project()
        if project:
            query = self.query.text()
            self.start_job(lambda emit: KnowledgeBase(project).search(query),
                           lambda hits: self.search_result.setPlainText(json.dumps(hits, ensure_ascii=False, indent=2)))

    def fetch_models(self):
        self.model_fields['engine.'].refresh()

    def test_translation(self):
        project = self.ensure_project()
        if not project:
            return
        row = {"id": "studio-trial", "source": self.trial_source.toPlainText()}
        if project.data["adapter"] == "brigand":
            raise ValueError("Use a generic demo project for an arbitrary test string; Brigand requires BSL metadata")
        def task(emit):
            from app.runtimes.preflight import engine_check
            engine_check(project.data["engine"],project.data["permissions"])
            refs = KnowledgeBase(project).search(row["source"])
            request=request_for(project,[row],{row['id']:refs})
            prefix=project.state/'trials'/request['request_id']
            write_json(str(prefix)+'.prepared.json',request)
            backend=translation_backend(project.data['engine'],project.data['permissions'])
            backend.http.observer=lambda kind,value:write_json(str(prefix)+'.'+kind+'.json',value)
            raw,usage=backend.translate(request) if request.get('transport')=='pfml3' else backend.complete(request['messages'],request['schema'])
            text=decode_translations(raw,[row],request['request_id'],request['source_sha256'],request['segment_layouts'])[row['id']]
            if project.data['engine'].get('protect_syntax',True):
                text=restore(text,request['masks'][row['id']])
            return {"translation": text, "validation": validate(row, text, project.data), "usage_reported": usage, "references": refs}
        self.start_job(task, lambda result: self.trial_result.setPlainText(json.dumps(result, ensure_ascii=False, indent=2)))

    def update_capabilities(self):
        if not hasattr(self,'capability_info'):return
        settings=copy.deepcopy(self.project.data['engine'])
        settings.update(backend=self.bindings['engine.backend'][0].currentText(),model=self.bindings['engine.model'][0].text())
        value=capability_profile(settings);dedicated=value['kind']=='dedicated_translation'
        self.plamo_detect_button.setVisible(dedicated);self.plamo_check_button.setVisible(dedicated)
        if hasattr(self,'dedicated_group'):self.dedicated_group.setVisible(dedicated)
        labels={True:self.tr('Supported'),False:self.tr('Unsupported'),None:self.tr('Unverified')}
        self.capability_summary.setText(' · '.join(self.tr(title)+': '+labels[value.get(key)] for title,key in [('Translation','translation'),('RAG','context'),('Terminology','terminology'),('Reviewer','review'),('Thinking','thinking_control')]))
        if hasattr(self,'reviewer_pair'):self.update_reviewer_pair()
        self.capability_info.setPlainText(json.dumps({'model':settings['model'],'connection':'PFML3 / native completions' if dedicated else settings['backend'],'capabilities':value},ensure_ascii=False,indent=2))
        features={'engine.system_prompt':'system_prompt','engine.user_template':'system_prompt','engine.structured_output':'json_schema','engine.thinking':'thinking_control','engine.batch_size':'batch'}
        for path,key in features.items():
            if path in self.bindings:
                widget=self.bindings[path][0];widget.setEnabled(value.get(key) is not False)
                widget.setToolTip(value.get('reasons',{}).get(key,'Unverified capability') if value.get(key) is not True else value['evidence'])
        for path in ['engine.top_p','engine.include_neighbors','engine.concurrency','engine.protect_syntax']:
            widget=self.bindings[path][0];widget.setEnabled(not dedicated)
            widget.setToolTip('PLaMo dedicated: one unit/slot, immutable syntax protection; parameters not supported here are not sent.' if dedicated else '')
        top_p=self.bindings['engine.top_p'][0]
        if hasattr(top_p.parentWidget().layout(),'setRowVisible'):top_p.parentWidget().layout().setRowVisible(top_p,not dedicated)
        for path,(widget,_) in self.bindings.items():
            if path.startswith('engine.plamo.'):widget.setEnabled(dedicated)
        self.update_setting_scope()

    def update_setting_scope(self):
        for prefix in ['engine.','reviewer.engine.']:
            if prefix+'backend' not in self.bindings:continue
            backend=self.bindings[prefix+'backend'][0].currentText()
            thinking=self.bindings[prefix+'thinking'][0]
            thinking.setEnabled(backend=='Ollama')
            thinking.setToolTip('Ollama-specific wire parameter. Other transports do not expose a verified thinking switch.')
            self.bindings[prefix+'context_length'][0].setToolTip('Client prompt/output budget. Ollama also receives num_ctx; compatible API server context must be configured separately.')
        for key in ['batch_size','concurrency','retries']:
            if 'reviewer.engine.'+key in self.bindings:
                widget=self.bindings['reviewer.engine.'+key][0];widget.setEnabled(False)
                widget.setToolTip('Reviewer requests run one item at a time. Max repairs controls per-item attempts; translation scheduling fields are not used by Reviewer.')

    def backend_selected(self):
        if getattr(self,'_loading_widgets',False):return
        selected=self.bindings['engine.backend'][0].currentText()
        current=copy.deepcopy(self.project.data['engine'])
        for path,(widget,kind) in self.bindings.items():
            if not path.startswith('engine.'):continue
            if kind=='bool':value=widget.isChecked()
            elif kind in {'int','float'}:value=widget.value()
            elif kind=='choice':value=widget.currentText()
            elif kind=='multiline':value=widget.toPlainText()
            elif kind in {'args','lines'}:value=[line for line in widget.toPlainText().splitlines() if line]
            else:value=widget.text()
            self.set_path({'engine':current},path,value)
        current['backend']=self._active_backend
        self.engine_connections[self._active_backend]=current
        saved=self.engine_connections.get(selected)
        if saved:
            self.set_engine_widgets(saved);self._active_backend=selected;self.update_capabilities();return
        if self.bindings['engine.backend'][0].currentText()==DEDICATED:
            for key in ['batch_size','concurrency']:self.bindings['engine.'+key][0].setValue(1)
            self.bindings['engine.protect_syntax'][0].setChecked(True)
            self.bindings['engine.endpoint'][0].setText('http://127.0.0.1:8081')
            self.bindings['engine.model'][0].setText('plamo-3-translate')
            self.bindings['engine.temperature'][0].setValue(0)
        else:
            fresh=defaults()['engine'];fresh['backend']=selected
            fresh['endpoint']='http://127.0.0.1:11434' if selected=='Ollama' else 'http://127.0.0.1:8080/v1'
            self.set_engine_widgets(fresh)
        self._active_backend=selected
        self.update_capabilities()
        self.model_fields['engine.'].context_changed()
        self.connection_status.setText('Model/backend changed: generated rows require regeneration in this configuration; earlier values remain in history. RAG, rules and reviewer are retained.')

    def engine_settings(self,prefix='engine.'):
        base=self.project.data['engine'] if prefix=='engine.' else self.project.data['reviewer']['engine']
        result=merge(defaults()['engine'],base)
        for path,(widget,kind) in self.bindings.items():
            if not path.startswith(prefix):continue
            if kind=='bool':value=widget.isChecked()
            elif kind in {'int','float'}:value=widget.value()
            elif kind=='choice':value=widget.currentText()
            elif kind=='multiline':value=widget.toPlainText()
            elif kind in {'args','lines'}:value=[line for line in widget.toPlainText().splitlines() if line]
            else:value=widget.text()
            key=path[len(prefix):]
            self.set_path(result,key,value)
        return result

    def reviewer_backend_selected(self):
        if getattr(self,'_loading_widgets',False):return
        selected=self.bindings['reviewer.engine.backend'][0].currentText()
        if selected!=self._active_reviewer_backend:
            current=self.engine_settings('reviewer.engine.');current['backend']=self._active_reviewer_backend
            self.reviewer_engine_connections[self._active_reviewer_backend]=current
            fresh=copy.deepcopy(self.reviewer_engine_connections.get(selected) or defaults()['engine']);fresh['backend']=selected
            if selected not in self.reviewer_engine_connections:fresh['endpoint']='http://127.0.0.1:11434' if selected=='Ollama' else 'http://127.0.0.1:8080/v1'
            self.set_engine_widgets(fresh,'reviewer.engine.');self._active_reviewer_backend=selected
        self.model_fields['reviewer.engine.'].context_changed();self.update_setting_scope();self.update_reviewer_pair()

    def set_engine_widgets(self,settings,prefix='engine.'):
        for path,(widget,kind) in self.bindings.items():
            if not path.startswith(prefix):continue
            value=self.get_path(merge(defaults()['engine'],settings),path[len(prefix):])
            if kind=='bool':widget.setChecked(bool(value))
            elif kind in {'int','float'}:widget.setValue(value)
            elif kind=='choice':
                if path.endswith('backend') and widget.findText(str(value))<0:widget.addItem(str(value))
                widget.setCurrentText(str(value))
            elif kind=='multiline':widget.setPlainText(str(value))
            elif kind in {'args','lines'}:widget.setPlainText('\n'.join(value))
            else:widget.setText('' if value is None else str(value))
        self.model_fields[prefix].context_changed()

    def detect_plamo(self):
        from app.backends.plamo import detect
        self.ensure_idle();result=detect()
        if result.get('detected'):
            self.bindings['engine.backend'][0].setCurrentText(DEDICATED);self.backend_selected()
            for key in ['model_path','model_sha256','runner']:self.bindings['engine.plamo.'+key][0].setText(result[key])
            self.bindings['engine.model_revision'][0].setText(result['model_sha256'])
        self.connection_status.setText(self.tr('Files detected; this action does not start the server. Check connection or start.' if result.get('detected') else 'Runtime files not detected. Select existing executable and model files.'))
        if result.get('detected'):
            cfg=self.collect().data['engine']['runtime'];cfg.update(mode='studio_managed',kind='llama.cpp',executable=result['runner'],model_file=result['model_path'],alias=self.bindings['engine.model'][0].text())
            from app.backends.registry import specification
            cfg.update(specification(self.bindings['engine.backend'][0].currentText()).get('runtime_hints',{}));self.runtime_panel.set_config(cfg)
            self.runtime_panel.detail.setPlainText(json.dumps(result,ensure_ascii=False,indent=2));self.runtime_panel.summary.setText(self.connection_status.text())

    def check_native_connection(self):
        project=self.ensure_project()
        if not project:return
        if project.data['engine']['backend']!=DEDICATED:raise ValueError('Select PLaMo Dedicated Backend')
        self.start_job(lambda emit:translation_backend(project.data['engine']).verify(),lambda result:self.connection_status.setText('接続確認済み / Verified: '+json.dumps(result,ensure_ascii=False)))

    def custom_rule_row(self, rule):
        index = self.custom_rules.rowCount()
        self.custom_rules.insertRow(index)
        enabled = QTableWidgetItem()
        enabled.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
        enabled.setCheckState(Qt.Checked if rule.get("enabled", True) else Qt.Unchecked)
        self.custom_rules.setItem(index, 0, enabled)
        for col, key in enumerate(("kind", "value", "source_pattern", "severity", "message", "name", "target"), 1):
            self.custom_rules.setItem(index, col, QTableWidgetItem(str(rule.get(key, "translation" if key=="target" else ""))))

    def add_custom_rule(self):
        self.custom_rule_row({"kind": "required", "value": "", "severity": "ERROR", "message": "Required text missing"})

    def import_glossary(self):
        self.import_terms()

    def remove_terms(self):
        for n in sorted({i.row() for i in self.terms_table.selectedIndexes()},reverse=True):self.terms_table.removeRow(n)

    def synchronize_glossary_controls(self,item):
        if item.column() not in [1,3]:return
        table=self.terms_table;name_item=table.item(item.row(),2)
        if name_item is None or name_item.text() in {'Project terms','Legacy glossary'}:return
        table.blockSignals(True)
        try:
            for n in range(table.rowCount()):
                name=table.item(n,2);other=table.item(n,item.column())
                if n==item.row() or name is None or other is None or name.text()!=name_item.text():continue
                if item.column()==1:other.setCheckState(item.checkState())
                else:other.setText(item.text())
        finally:table.blockSignals(False)

    def set_selected_rule_severity(self):
        selected=self.rule_summary.currentRow()
        if selected<0:raise ValueError('Select a rule in the summary table')
        name=self.rule_summary.item(selected,0).text()
        if name=='ids':raise ValueError('Identity matching is mandatory transport integrity, not a quality severity')
        widget=self.bindings['validators.severities'][0];settings=json.loads(widget.toPlainText())
        settings[name]=self.selected_rule_severity.currentText();widget.setPlainText(json.dumps(settings,ensure_ascii=False,indent=2))
        self.update_rule_summary(self.collect().data['validators'])

    def import_terms(self):
        self.ensure_idle()
        path,_=QFileDialog.getOpenFileName(self,'Import glossary','','Glossary (*.json *.txt *.tsv)')
        if not path:return
        if Path(path).suffix.lower()=='.json':
            payload=json.loads(Path(path).read_text(encoding='utf-8-sig'))
            if set(payload)!={'schema_version','glossary','terminology'} or payload['schema_version']!=1:raise ValueError('Expected glossary export JSON')
            # Validate all entries before touching the editor.
            test=Project({'glossary':payload['glossary'],'terminology':payload['terminology']})
            from app.core.terminology import entries
            for e in entries(test.data):
                if e.get('category','Mandatory') not in ['Mandatory','Preferred','Forbidden','Contextual'] or not isinstance(e.get('target'),str) or not e.get('target'):raise ValueError('Invalid glossary entry')
            for source,target in payload['glossary'].items():term_row(self.terms_table,{'source':source,'target':target},Path(path).stem)
            for e in payload['terminology']['entries']:term_row(self.terms_table,e,Path(path).stem)
            for group in payload['terminology'].get('collections',[]):
                for e in group['entries']:term_row(self.terms_table,e,group['name'],group.get('priority',0),group.get('enabled',True))
        else:
            for source,target in load_tsv(path).items():term_row(self.terms_table,{'source':source,'target':target},Path(path).stem)
        self.note('Imported terms. Conflicting equal-priority choices stop generation; choose a glossary or change priority.')

    def export_terms(self):
        project=self.collect();path,_=QFileDialog.getSaveFileName(self,'Export glossaries','glossaries.json','JSON (*.json)')
        if path:write_json(guard_artifact(project,path),{'schema_version':1,'glossary':project.data['glossary'],'terminology':project.data['terminology']})

    def preview_terms(self):
        project=self.collect()
        hits=lookup(project.data,{'source':self.validator_source.toPlainText()})
        self.terms_preview.setPlainText(json.dumps(hits,ensure_ascii=False,indent=2))

    def save_profile(self):
        from app.core.profiles import export_profile
        project=self.collect();path,_=QFileDialog.getSaveFileName(self,'Save Pipeline Profile','pipeline.json','JSON (*.json)')
        if path:write_json(guard_artifact(project,path),export_profile(project,Path(path).stem,self.profile_share.isChecked()))

    def load_profile(self):
        from app.core.profiles import apply_profile
        self.ensure_idle();path,_=QFileDialog.getOpenFileName(self,'Apply Pipeline Profile','','JSON (*.json)')
        if not path:return
        payload=json.loads(Path(path).read_text(encoding='utf-8-sig'))
        candidate,missing=apply_profile(self.collect(),payload)
        if QMessageBox.question(self,'Apply Pipeline Profile',json.dumps(payload,ensure_ascii=False,indent=2)+'\nMissing resources: '+str(missing)+'\nReplace pipeline settings? Sources, state and permission remain separate.',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        self.project=candidate;self.load_widgets();self.note('Profile applied. Missing resources: '+str(missing));self.refresh()

    def existing_template(self):
        from app.core.existing import export_template
        project=self.ensure_project()
        if not project:return
        path,_=QFileDialog.getSaveFileName(self,'Existing translation template','existing.json','JSON (*.json)')
        if path:self.on_result(export_template(project,path))

    def existing_import(self):
        from app.core.existing import import_translations
        project=self.ensure_project()
        if not project:return
        path,_=QFileDialog.getOpenFileName(self,'Import existing translations','','JSON (*.json)')
        if not path:return
        payload=json.loads(Path(path).read_text(encoding='utf-8-sig'))
        if QMessageBox.question(self,'Import existing translations','Replace current translations with this source-bound file? History is retained; approvals are reset.',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        self.start_job(lambda emit:import_translations(project,payload))

    def remove_custom_rule(self):
        for row in sorted({i.row() for i in self.custom_rules.selectedIndexes()}, reverse=True):
            self.custom_rules.removeRow(row)

    def load_preset(self):
        path, _ = QFileDialog.getOpenFileName(self, self.tr("Load preset"), str(Path(__file__).parents[2] / "presets"), "Preset (*.json)")
        if path:
            project = self.collect()
            project.data["validators"] = merge(defaults()["validators"], json.loads(Path(path).read_text(encoding="utf-8-sig")))
            self.project = project
            self.load_widgets()
            self.note("Loaded preset: " + path)

    def save_preset(self):
        project = self.collect()
        path, _ = QFileDialog.getSaveFileName(self, self.tr("Save preset"), "validators.json", "Preset (*.json)")
        if path:
            write_json(guard_artifact(project,path), project.data["validators"])

    def test_validators(self):
        project = self.collect()
        if project.data["adapter"] == "brigand":
            row = next((r for r in adapter_for(project).extract(project) if r["source"] == self.validator_source.toPlainText()), None)
            if row is None:
                raise ValueError("Select an actual Brigand source string so game metadata can be validated")
        else:
            row = {"source": self.validator_source.toPlainText()}
        target = self.validator_target.toPlainText()
        self.start_job(lambda emit: validate(row, target, project.data),
                       lambda issues: self.validator_output.setPlainText(json.dumps(issues, ensure_ascii=False, indent=2) if issues else "UNCHECKED · no quality rules enabled" if validation_state(project.data,[])=="UNCHECKED" else "PASS · selected deterministic rules only"))

    def with_store(self, function, project=None):
        project = project or self.project
        with StateLock(project.state):
            store = Store(project.state)
            try:
                return function(store)
            finally:
                store.close()

    def review_export(self, selected=None):
        project = self.ensure_project()
        if not project:
            return
        if selected and project.data['adapter']!='brigand':
            project=Project(project.data,project.path);project.data['reviewer']['mode']='manual'
        path, _ = QFileDialog.getSaveFileName(self, self.tr("Export review request"), str(project.root / "review-request.json"), "JSON (*.json)")
        if path:
            self.on_result(self.with_store(lambda store: export_request(project, store, path, selected), project))

    def inspect_codex(self):
        from app.reviewers.codex_bridge import inspect
        self.start_job(lambda emit:inspect(),lambda result:self.codex_info.setPlainText(json.dumps(result,ensure_ascii=False,indent=2)))

    def update_reviewer_pair(self):
        translation=self.bindings['engine.model'][0].text()
        backend=self.bindings['reviewer.backend'][0].currentText()
        model=self.bindings['reviewer.engine.model'][0].text()
        self.reviewer_pair.setText('翻訳: '+translation+' → 校閲: '+(model if backend not in {'disabled','manual','Codex CLI (JSON)'} else backend))

    def preview_review(self):
        from app.reviewers.service import request_for as review_packet,choose_rows
        project=self.ensure_project()
        if not project:return
        def preview(store):
            selected=self.selected_ids();p=Project(project.data,project.path)
            if selected and p.data['adapter']!='brigand':p.data['reviewer']['mode']='manual'
            p.data['reviewer']['protocol']='doscoi-review-v3'
            rows=choose_rows(p,store.rows(),selected)
            return {'items':len(rows),'external_sent':False,'remaining_quota':'N/A','may_consume_codex_quota_on_actual_call':True,'packet':review_packet(p,rows) if rows else None}
        result=self.with_store(preview,project);self.review_preview.setPlainText(json.dumps(result,ensure_ascii=False,indent=2))

    def codex_export(self):
        from app.reviewers.service import export_request
        project=self.ensure_project()
        if not project:return
        p=Project(project.data,project.path);p.data['reviewer']['protocol']='doscoi-review-v3'
        selected=self.selected_ids()
        if selected and p.data['adapter']!='brigand':p.data['reviewer']['mode']='manual'
        path,_=QFileDialog.getSaveFileName(self,'Codex v3 offline request',str(project.root/'codex-review.json'),'JSON (*.json)')
        if path:self.on_result(self.with_store(lambda store:export_request(p,store,path,selected),p))

    def review_import(self):
        project = self.ensure_project()
        if not project:
            return
        path, _ = QFileDialog.getOpenFileName(self, self.tr("Import review result"), "", "JSON (*.json)")
        if path:
            result = json.loads(Path(path).read_text(encoding="utf-8-sig"))
            self.on_result(self.with_store(lambda store: import_result(project, store, result), project))
            self.refresh()

    def start_translation(self, retry=False, only_ids=None):
        project = self.ensure_project()
        if not project:
            return
        if (project.state / "STOP").exists():
            raise ValueError("A STOP file exists in the state folder. Remove it explicitly before resuming.")
        self.control = Control()
        e=project.data['engine']
        self.note(json.dumps({'effective_engine':{k:e[k] for k in ['backend','model','thinking','temperature','batch_size','concurrency']},
            'adapter':project.data['adapter'],'format':project.data['format'],'max_characters':project.data['validators']['max_chars'],
            'rag_enabled':project.data['rag']['enabled'],'rag_threshold':project.data['rag']['threshold']},ensure_ascii=False))
        if project.data['validators']['max_chars'] and project.data['validators']['max_chars']<20:
            self.note('WARNING: very small character limit; it remains enforced. Faithful translations may require human review.')
        if project.data['rag']['enabled'] and project.data['rag']['threshold']>=.99:
            self.note('WARNING: RAG threshold is near exact-match only; inspect actual retrieved evidence.')
        self.nav.setCurrentRow(6)
        self.start_job(lambda emit: run(project, self.control, emit, retry, only_ids))

    def pause(self):
        if self.control and self.job and self.job.isRunning():
            self.control.paused.set()
            self.state_label.setText(self.tr("Paused"))
            self.note("Pause requested; in-flight requests will be checkpointed.")

    def resume(self):
        if self.control and self.job and self.job.isRunning():
            self.control.paused.clear()
            self.state_label.setText(self.tr("Running"))
        else:
            self.start_translation()

    def stop(self):
        if self.control:
            self.control.stop.set()
            self.note("Stop requested; waiting for in-flight requests and checkpoint save.")

    def export_results(self):
        project = self.ensure_project()
        if project:
            labels=['検証済み出力 (Validated)','試訳出力 (Draft)','校閲用出力 (Review JSON/CSV/HTML)']
            label,ok=QInputDialog.getItem(self,'Export results','出力モード',labels,['validated','draft','review'].index(project.data['output_policy']['default_mode']),False)
            if not ok:return
            mode=['validated','draft','review'][labels.index(label)]
            confirmed=False
            if mode=='draft':
                confirmed=QMessageBox.question(self,'DRAFT',DRAFT_WARNING,QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes
                if not confirmed:return
            self.start_job(lambda emit: export(project,mode=mode,confirm_draft=confirmed))

    def update_metrics(self, metrics):
        self.current_metrics = metrics
        for key,bar in self.status_progress.items():bar.setValue(int(metrics.get(key,0)))
        self.status_progress['review_progress_percent'].setFormat('現在無効 / 校閲履歴 %p%' if self.project.data['reviewer']['backend']=='disabled' else '%p%')
        self.progress.setValue(int(metrics.get("progress_percent", 0)))
        for key, label in self.metric_labels.items():
            value = metrics.get(key)
            label.setText("N/A" if value is None else f"{value:.3f}" if isinstance(value, float) else str(value))
        for key, label in self.overview_stats.items():
            label.setText(str(metrics.get(key, 0)))
        self.stages["RAG"].setText("RAG\n" + ("ON" if self.project.data["rag"]["enabled"] else "OFF"))
        self.stages["Translation"].setText(self.tr("Translation") + f"\n{metrics.get('translated', 0)} / {metrics.get('total', 0)}")
        self.stages["Validation"].setText(self.tr("Validation") + "\n" + str(metrics.get("passed", 0)))
        self.stages["Review"].setText(self.tr("Review Queue") + "\n" + str(metrics.get("review_required", 0)))
        self.stages["Export"].setText(self.tr("Export") + "\n" + str(metrics.get("passed", 0)) + " " + self.tr("eligible"))
        self.dashboard_info.setPlainText(json.dumps({"model": self.project.data["engine"]["model"], "states": metrics.get("states", {}),
                                                     "limits": "Request speed uses cumulative request time; parallel wall-clock ETA is approximate. Cost is estimated from configured rates."}, ensure_ascii=False, indent=2))

    def refresh(self):
        if self.project.path and (self.project.state / "studio.sqlite3").exists():
            store = Store(self.project.state,read_only=True)
            try:
                self.update_metrics(store.metrics())
            finally:
                store.close()
        else:
            self.update_metrics({})
        d = self.project.data
        info = {"project": d["name"], "project_file": self.project.path.name if self.project.path else "unsaved", "adapter": d["adapter"],
                "source_language": d["source_language"], "target_language": d["target_language"],
                "backend": d["engine"]["backend"], "model": d["engine"]["model"] or "not selected",
                'thinking':d['engine']['thinking'],'temperature':d['engine']['temperature'],
                'batch_size':d['engine']['batch_size'],'concurrency':d['engine']['concurrency'],
                'max_characters':d['validators']['max_chars'],'rag_threshold':d['rag']['threshold'],
                "external_ai": d["permissions"]["external_enabled"], "reviewer": d["reviewer"]["backend"],
                "rag": d["rag"]["enabled"], "knowledge_documents": len(d["rag"]["documents"]),
                "brigand_production_translation": "LOCKED", "version": f"{__version__} Developer Preview"}
        from app.core.plan import execution_plan
        info["execution_plan"]=execution_plan(self.project)
        self.overview_info.setPlainText(json.dumps(info, ensure_ascii=False, indent=2))
        self.inspector.setPlainText(json.dumps(info, ensure_ascii=False, indent=2))
        readable=f"{d['name']}\n{self.tr('Backend')}: {d['engine']['backend']}\n{self.tr('Model')}: {info['model']}\n{d['source_language']} → {d['target_language']}\nRAG: {'ON' if d['rag']['enabled'] else 'OFF'} · {self.tr('Reviewer')}: {d['reviewer']['backend']}"
        self.overview_short.setText(readable);self.inspector_short.setText(readable)
        self.refresh_queue()

    def refresh_queue(self):
        if not hasattr(self, "queue"):
            return
        rows = []
        if self.project.path and (self.project.state / "studio.sqlite3").exists():
            store = Store(self.project.state,read_only=True)
            try:
                rows = store.rows()
            finally:
                store.close()
        query = self.search.text().casefold()
        state = self.state_filter.currentText()
        severity = self.severity_filter.currentText()
        rows = [r for r in rows if (not query or query in (r["source"] + r["translation"] + r["id"]).casefold())
                and (state == "All states" or r["state"] == state)
                and (severity == "All severities" or any(i["severity"] == severity for i in r["issues"]))]
        selected_before=self.selected_id
        self.queue.blockSignals(True)
        self.queue.setSortingEnabled(False)
        self.queue.setRowCount(0)
        for row in rows:
            index = self.queue.rowCount()
            self.queue.insertRow(index)
            level = max((SEVERITIES[i["severity"]] for i in row["issues"]), default=-1)
            severe = next((key for key, value in SEVERITIES.items() if value == level), "PASS")
            for col, value in enumerate((row["id"], row["source"], row["translation"], row["state"], severe, str(len(row['issues'])))):
                item = SeverityItem(value) if col==4 else QTableWidgetItem(value)
                item.setData(Qt.UserRole, row["id"])
                if col == 4:
                    item.setData(Qt.UserRole+1,level)
                    item.setToolTip('\n'.join(f"[{i['rule']}] {i['message']}" for i in row['issues']) or 'PASS')
                    item.setForeground(QColor("#efaa83" if level >= 2 else "#77d6bc"))
                self.queue.setItem(index, col, item)
        self.queue.setSortingEnabled(True)
        self.queue.blockSignals(False)
        matches=[i for i in range(self.queue.rowCount()) if self.queue.item(i,0).data(Qt.UserRole)==selected_before]
        if matches:
            self.queue.selectRow(matches[0])
        else:
            self.selected_id=None
            self.queue_source.clear()
            self.queue_target.clear()
            self.queue_status.clear()
            for panel in self.queue_panels.values():
                panel.clear()

    def select_queue(self):
        items = self.queue.selectedItems()
        if not items:
            return
        self.selected_id = items[0].data(Qt.UserRole)
        store = Store(self.project.state,read_only=True)
        try:
            row = store.get(self.selected_id)
            history = store.history(self.selected_id)
            requests=store.request_history(self.selected_id)
        finally:
            store.close()
        self.queue_source.setPlainText(row["source"])
        self.queue_target.setPlainText(row["translation"])
        self.queue_status.setText(f"機械検証: {row.get('validation_state') or ('FAILED' if blocking(row['issues']) else 'PASSED')}  /  意味校閲: {row.get('semantic_state','UNREVIEWED')}  /  人手承認: {row.get('approval_state','UNAPPROVED')}")
        self.queue_panels["Local translation"].setPlainText(row["local_translation"])
        self.queue_panels["AI suggestion"].setPlainText(row["suggestion"])
        self.queue_panels["Issues"].setPlainText(json.dumps(row["issues"], ensure_ascii=False, indent=2))
        self.queue_panels["References"].setPlainText(json.dumps(row["references"], ensure_ascii=False, indent=2))
        self.queue_panels["Reason"].setPlainText(row["reason"])
        from app.reviewers.risk import assess
        self.queue_panels['Terminology / status'].setPlainText(json.dumps({'translation_state':row.get('translation_state','legacy'),'review_priority':assess(self.project.data,row),'mechanical':row.get('validation_state'),'semantic':row.get('semantic_state','UNREVIEWED'),'approval':row.get('approval_state','UNAPPROVED'),'terms':lookup(self.project.data,row,row.get('references'))},ensure_ascii=False,indent=2))
        self.queue_panels['Model raw output'].setPlainText(row.get('model_output','') or 'Legacy run: inspect Request audit / original raw files.')
        self.issue_details.setRowCount(0)
        for issue in row['issues']:
            n=self.issue_details.rowCount();self.issue_details.insertRow(n)
            for col,key in enumerate(['rule','severity','message','expected','actual','target']):
                self.issue_details.setItem(n,col,QTableWidgetItem(str(issue.get(key,''))))
        self.queue_panels['Request audit'].setPlainText(json.dumps(requests,ensure_ascii=False,indent=2) if requests else
            'No wire audit available for this legacy run. The original prompt/response cannot be reconstructed exactly.')
        diff = "\n".join(difflib.unified_diff(row["local_translation"].splitlines(), row["translation"].splitlines(), fromfile="local model", tofile="current", lineterm=""))
        if row["suggestion"]:
            diff += "\n\n" + "\n".join(difflib.unified_diff(row["translation"].splitlines(), row["suggestion"].splitlines(), fromfile="current", tofile="suggestion", lineterm=""))
        self.queue_panels["History / diff"].setPlainText(diff + "\n\n" + json.dumps(history, ensure_ascii=False, indent=2))
        if "legacy" in row:
            from app.vendor.brigand import layout
            pages = layout.pages(row["suggestion"] or row["translation"])
            self.queue_panels["Game layout"].setPlainText("48 columns / 6 lines · preview\n" + "\n\n--- page ---\n\n".join(p.replace("/r", "\n") for p in pages))
        else:
            self.queue_panels["Game layout"].setPlainText("N/A · generic adapter")

    def selected(self):
        if not self.selected_id:
            raise ValueError("Select a translation first")
        return self.selected_id

    def queue_edit(self, action):
        project = self.ensure_project()
        if project:
            ident, text = self.selected(), self.queue_target.toPlainText()
            self.on_result(self.with_store(lambda store: edit_translation(project, store, ident, text, action), project))
            self.refresh()

    def accept_suggestion(self):
        project = self.ensure_project()
        if project:
            ids = self.selected_ids() or [self.selected()]
            def accept(store):
                rows=[store.get(ident) for ident in ids]
                if any(not r['suggestion'] for r in rows):raise ValueError('Every selected row must have a suggestion')
                with store.transaction():
                    for row in rows:edit_translation(project,store,row['id'],row['suggestion'],'accept_suggestion')
                return {'accepted':len(rows),'approved':0}
            self.on_result(self.with_store(accept, project))
            self.queue_target.setPlainText(self.queue_panels["AI suggestion"].toPlainText())
            self.refresh()

    def reject_suggestion(self):
        project = self.ensure_project()
        if project:
            ids = self.selected_ids() or [self.selected()]
            def reject(store):
                with store.transaction():
                    for ident in ids:
                        row=store.get(ident)
                        store.update(ident,event='suggestion_rejected',suggestion='',semantic_state='HUMAN_REVIEWED',
                            state='REVIEW_REQUIRED' if blocking(row['issues']) else 'PASSED',approval_state='UNAPPROVED')
            self.with_store(reject, project)
            self.queue_panels["AI suggestion"].clear()
            self.refresh()

    def retranslate(self):
        self.start_translation(only_ids=self.selected_ids() or [self.selected()])

    def selected_ids(self):
        return list(dict.fromkeys(item.data(Qt.UserRole) for item in self.queue.selectedItems()))

    def register_benchmark_profile(self):
        from app.core.profiles import export_profile
        project=self.collect();name,ok=QInputDialog.getText(self,'Pipeline Profile','Profile label')
        if ok and name.strip():
            self.benchmark_profiles[name.strip()]=export_profile(project,name.strip(),False)
            self.profile_benchmark_info.setText('Registered profiles: '+', '.join(self.benchmark_profiles))

    def run_profile_benchmark(self):
        from app.benchmark.lab import run_profiles
        project=self.ensure_project()
        if not project:return
        if not self.benchmark_profiles:raise ValueError('Register pipeline profiles first')
        self.control=Control()
        def done(results):
            self.candidates.extend(results);self.update_candidates()
        self.start_job(lambda emit:run_profiles(project,self.benchmark_profiles,self.control,emit),done)

    def register_pipeline_engine(self):
        project=self.collect();engine=copy.deepcopy(project.data['engine'])
        kind='dedicated' if engine['backend']==DEDICATED else 'chat'
        self.pipeline_engines[kind]=engine;self.update_pipeline_table()
        self.note('Registered '+kind+': '+engine['model'])

    def update_pipeline_table(self):
        from app.benchmark.pipelines import RECIPES
        self.pipeline_table.setRowCount(0)
        for label,(kind,mode,origin,review) in RECIPES.items():
            engine=self.pipeline_engines.get(kind,{})
            ready=bool(engine.get('model')) and (kind!='dedicated' or bool(engine.get('plamo',{}).get('model_path')))
            if review=='local':ready=ready and bool(self.pipeline_engines.get('chat',{}).get('model'))
            n=self.pipeline_table.rowCount();self.pipeline_table.insertRow(n)
            check=QTableWidgetItem();check.setCheckState(Qt.Checked if ready else Qt.Unchecked)
            check.setFlags(Qt.ItemIsEnabled|Qt.ItemIsSelectable|Qt.ItemIsUserCheckable if ready else Qt.NoItemFlags)
            self.pipeline_table.setItem(n,0,check)
            values=[label,engine.get('model') or kind,review or 'none','設定済・接続未確認' if ready else '必要なモデル接続が未登録']
            for col,value in enumerate(values,1):self.pipeline_table.setItem(n,col,QTableWidgetItem(value))

    def run_pipeline_benchmark(self):
        from app.benchmark.pipelines import run_pipelines
        project=self.ensure_project()
        if not project:return
        labels=[self.pipeline_table.item(n,1).text() for n in range(self.pipeline_table.rowCount()) if self.pipeline_table.item(n,0).checkState()==Qt.Checked]
        if not labels:raise ValueError('Register existing model connections and select pipelines first')
        folder=QFileDialog.getExistingDirectory(self,'Pipeline comparison output')
        if not folder:return
        count=len(adapter_for(project).extract(project));repeats=self.pipeline_repeats.value()
        if QMessageBox.question(self,'Pipeline comparison',f'{count}件、{repeats}試行、条件 '+', '.join(labels)+'。接続済モデルでローカル翻訳・校閲を実行します。Ollamaは選択モデルをオンデマンドロードする場合があります。Codexは依頼ファイル作成のみです。',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        self.control=Control();engines=copy.deepcopy(self.pipeline_engines)
        self.start_job(lambda emit:run_pipelines(project,engines,folder,repeats,labels,self.control,emit),lambda result:self.benchmark_output.setPlainText(json.dumps(result['summary'],ensure_ascii=False,indent=2)))

    def run_feature_benchmark(self):
        from app.benchmark.scenarios import run_scenarios
        project=self.ensure_project()
        if not project:return
        folder=QFileDialog.getExistingDirectory(self,'A–E comparison output')
        if not folder:return
        if QMessageBox.question(self,'A–E benchmark','各条件で新たに翻訳します。Eは設定済みReviewerが有効な場合だけ実行します。実行しますか？',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        self.control=Control()
        def done(result):
            self.candidates=result['candidates'];self.update_candidates();self.note(result['report'])
        self.start_job(lambda emit:run_scenarios(project,folder,control=self.control,emit=emit),done)

    def revalidate_rows(self,mode):
        project=self.ensure_project()
        if project:
            ids=self.selected_ids()
            if mode=='selected' and not ids:raise ValueError('Select translations first')
            self.start_job(lambda emit:revalidate(project,mode,ids))

    def approve_selected(self):
        project=self.ensure_project();ids=self.selected_ids()
        if not project or not ids:return
        def task(store):
            rows=[store.get(ident) for ident in ids]
            if any(blocking(validate(r,r['translation'],project.data)) for r in rows):raise ValueError('Resolve blocking violations before batch approval')
            with store.transaction():
                for row in rows:edit_translation(project,store,row['id'],row['translation'],'approve')
            return {'approved':len(rows)}
        self.on_result(self.with_store(task,project));self.refresh()

    def browse_folder(self,widget):
        path=QFileDialog.getExistingDirectory(self,self.tr('Browse'),widget.text())
        if path:widget.setText(path)

    def save_project_as(self):
        self.ensure_idle();project=self.collect()
        path,_=QFileDialog.getSaveFileName(self,self.tr('Save as'),'project-copy.json','Project (*.json)')
        if path:
            self.project=project.save_as(path);self.load_widgets();self.refresh()

    def duplicate_project(self):
        self.ensure_idle();project=self.collect()
        path,_=QFileDialog.getSaveFileName(self,self.tr('Duplicate project'),'project-duplicate.json','Project (*.json)')
        if path:
            self.project=project.duplicate(path);self.load_widgets();self.refresh()

    def update_rule_summary(self,settings):
        rows=[]
        if self.project.path and (self.project.state/'studio.sqlite3').exists():
            db=Store(self.project.state,read_only=True)
            try:rows=db.rows()
            finally:db.close()
        self.rule_summary.setRowCount(0)
        for item in describe(settings,rows):
            n=self.rule_summary.rowCount();self.rule_summary.insertRow(n)
            for col,key in enumerate(['rule','enabled','settings','severity','scope','affected']):self.rule_summary.setItem(n,col,QTableWidgetItem(str(item[key])))

    def apply_builtin_preset(self):
        project=self.collect();settings=preset(self.preset_choice.currentText(),project.data['validators'])
        text=json.dumps(settings,ensure_ascii=False,indent=2)
        if QMessageBox.question(self,'Validator preset',text+'\nこの値を適用しますか？',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
            project.data['validators']=settings;self.project=project;self.load_widgets()

    def import_review_data(self):
        project=self.ensure_project()
        if not project:return
        path,_=QFileDialog.getOpenFileName(self,'Review data import','','JSON (*.json)')
        if path:self.on_result(import_review(project,json.loads(Path(path).read_text(encoding='utf-8-sig'))));self.refresh()

    def dragEnterEvent(self,event):
        if event.mimeData().hasUrls():event.acceptProposedAction()

    def dropEvent(self,event):
        self.ensure_idle()
        existing={self.files.item(i).text() for i in range(self.files.count())}
        for url in event.mimeData().urls():
            path=Path(url.toLocalFile())
            if path.is_dir():self.input_folder.setText(str(path))
            elif path.is_file() and str(path) not in existing:self.files.addItem(str(path));existing.add(str(path))
        event.acceptProposedAction()

    def rereview(self):
        project = self.ensure_project()
        if project:
            ids = self.selected_ids() or [self.selected()]
            if project.data['adapter']!='brigand':
                project=Project(project.data,project.path);project.data['reviewer']['mode']='manual'
            if project.data["reviewer"]["backend"] in {"disabled", "manual", "Codex CLI (JSON)"}:
                self.review_export(ids)
            else:
                self.control=Control()
            self.start_job(lambda emit: self.with_store(lambda store: review_online(project, store, [store.get(ident) for ident in ids], emit,control=self.control), project))

    def add_glossary(self):
        self.selected()
        source, ok = QInputDialog.getText(self, self.tr("Add to glossary"), self.tr("Source"))
        if ok and source:
            target, ok = QInputDialog.getText(self, self.tr("Add to glossary"), self.tr("Translation"))
            if ok and target:
                widget = self.bindings["glossary"][0]
                glossary = json.loads(widget.toPlainText())
                glossary[source] = target
                widget.setPlainText(json.dumps(glossary, ensure_ascii=False, indent=2))
                self.note("Glossary updated in the form. Save and prepare again to invalidate stale cache entries.")

    def update_candidates(self):
        from app.benchmark.lab import SUBJECTIVE
        blind = self.blind.isChecked()
        self.benchmark_output.setPlainText(json.dumps({"candidates": [{"label": f"Candidate {i + 1}" if blind else c["label"], "rows": len(c["rows"])} for i, c in enumerate(self.candidates)]}, ensure_ascii=False, indent=2))
        self.ratings.setRowCount(0)
        for candidate_index, candidate in enumerate(self.candidates):
            for row_index, row in enumerate(candidate["rows"]):
                index = self.ratings.rowCount()
                self.ratings.insertRow(index)
                values = [f"Candidate {candidate_index + 1}" if blind else candidate["label"], row["id"], row["source"], row["translation"]]
                values += [str(row.get("ratings", {}).get(key, "")) for key in SUBJECTIVE]
                values += [row.get("rating_author", "") or ""]
                for col, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    item.setData(Qt.UserRole, (candidate_index, row_index))
                    if col < 4:
                        item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                    self.ratings.setItem(index, col, item)

    def apply_ratings(self):
        from app.benchmark.lab import SUBJECTIVE
        prepared = []
        for index in range(self.ratings.rowCount()):
            candidate_index, row_index = self.ratings.item(index, 0).data(Qt.UserRole)
            scores = {}
            for col, key in enumerate(SUBJECTIVE, 4):
                text = self.ratings.item(index, col).text().strip()
                if text:
                    value = float(text)
                    if not 1 <= value <= 5:
                        raise ValueError("Subjective scores must be 1..5")
                    scores[key] = value
            author = self.ratings.item(index, 9).text().strip()
            if scores and not author:
                raise ValueError("Enter the rater name for subjective scores")
            prepared.append((candidate_index, row_index, scores, author))
        for candidate_index, row_index, scores, author in prepared:
            self.candidates[candidate_index]["rows"][row_index].update(ratings=scores, rating_author=author)
        self.note("Subjective ratings applied. Export a report to save them.")

    def import_candidate(self):
        path, _ = QFileDialog.getOpenFileName(self, self.tr("Import candidate JSON"), "", "JSON (*.json)")
        if path:
            candidate = json.loads(Path(path).read_text(encoding="utf-8-sig"))
            if not isinstance(candidate.get("rows"), list) or not candidate.get("label"):
                raise ValueError("Candidate requires label and rows")
            self.candidates.append(candidate)
            self.update_candidates()

    def add_snapshot(self):
        project = self.ensure_project()
        if project:
            self.candidates.append(snapshot(project, project.data["engine"]["model"] or project.data["name"]))
            self.update_candidates()

    def clear_candidates(self):
        self.candidates = []
        self.update_candidates()

    def run_benchmark(self):
        project = self.ensure_project()
        if project:
            models = [x.strip() for x in self.benchmark_models.toPlainText().splitlines() if x.strip()]
            self.control = Control()
            def done(candidates):
                self.candidates.extend(candidates)
                self.update_candidates()
            self.start_job(lambda emit: run_models(project, models, self.control, emit), done)

    def export_benchmark(self):
        project = self.ensure_project()
        if project:
            self.apply_ratings()
            report = compare(project, self.candidates, self.blind.isChecked())
            folder = QFileDialog.getExistingDirectory(self, self.tr("Choose output folder"))
            if folder:
                self.on_result(export_report(report, folder))

    def ram_text(self):
        try:
            import psutil
            ram = psutil.virtual_memory()
            return f"RAM {ram.used / 2**30:.1f} / {ram.total / 2**30:.1f} GiB"
        except Exception:
            return "RAM N/A"

    def resources(self):
        # nvidia-smi runs off the GUI thread; no UI blocking on device telemetry.
        self.resource_label.setText("GPU N/A · VRAM N/A\n" + self.ram_text())
        gpu=self.current_metrics.get('gpu') or self.current_metrics.get('telemetry',{}).get('gpu_last')
        if gpu:
            self.resource_label.setText(f"GPU {gpu['util_percent']}%\nVRAM {gpu['used_mib']} / {gpu['total_mib']} MiB\n" + self.ram_text())

    def closeEvent(self, event):
        if self.job and self.job.isRunning():
            for panel in self.runtime_panels:
                if panel.operation=='STARTING':panel.cancel()
            self.runtime_manager.cancel_start();self.stop();event.ignore()
            self.note('Waiting for current operation to checkpoint/cancel; close again when idle.');return
        for field in self.model_fields.values():field.suspend()
        if any(job.isRunning() for field in self.model_fields.values() for job in field.jobs):
            event.ignore();QTimer.singleShot(100,self.close);return
        for panel in self.runtime_panels:
            panel._closing=True;panel.timer.stop()
            if panel.probe_job is not None and panel.probe_job.isRunning():
                event.ignore();QTimer.singleShot(100,self.close);return
        if not self._runtime_exit_confirmed:
            records=[r for r in self.runtime_manager.records().values() if r.get('owner_session')==self.runtime_manager.session and self.runtime_manager.identity(r)]
            for panel in (self.runtime_panels if records else []):
                try:cfg=panel.config()
                except (ValueError,TypeError,KeyError):continue
                for record in records:
                    if self.runtime_manager.key(cfg)==record['id']:record['config']['exit_policy']=cfg['exit_policy']
            stops=[r for r in records if r['config']['exit_policy']=='stop'];asks=[r for r in records if r['config']['exit_policy']=='ask']
            if asks:
                answer=QMessageBox.question(self,self.tr('Studio runtime on exit'),self.tr('Stop these Studio-owned runtimes? No keeps them running; Cancel returns to Studio.')+'\n'+'\n'.join(str(r['pid'])+' '+r['model_alias'] for r in asks),QMessageBox.Yes|QMessageBox.No|QMessageBox.Cancel,QMessageBox.Cancel)
                if answer==QMessageBox.Cancel:
                    for field in self.model_fields.values():field.resume()
                    for panel in self.runtime_panels:panel._closing=False;panel.timer.start(5000)
                    event.ignore();return
                if answer==QMessageBox.Yes:stops+=asks
            if stops:
                event.ignore()
                def task(emit):return [self.runtime_manager.stop(r['id'],confirmed=True) for r in stops]
                def done(result):self._runtime_exit_confirmed=True;QTimer.singleShot(0,self.close)
                def failed(message):
                    self.note(message)
                    for field in self.model_fields.values():field.resume()
                    for panel in self.runtime_panels:panel._closing=False;panel.timer.start(5000)
                self.start_job(task,done,on_error=failed);return
            self._runtime_exit_confirmed=True
        event.accept()


def main(argv=None,on_ready=None):
    argv = sys.argv[1:] if argv is None else argv
    application = QApplication.instance() or QApplication([sys.argv[0]])
    application.setApplicationName("DosCoi Translation Studio")
    application.setOrganizationName("DosCoi")
    application.setWindowIcon(QIcon(str(Path(__file__).parent/'assets/doscoi.svg')))
    project = Project.load(argv[0]) if argv else None
    window = Window(project)
    window.show()
    if on_ready is not None:QTimer.singleShot(0,on_ready)
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
