STYLE = """
QWidget { background: #121720; color: #dce5ef; font-family: 'Segoe UI', 'Yu Gothic UI'; font-size: 13px; }
QMainWindow { background: #121720; }
QLabel#brand { font-size: 23px; font-weight: 700; color: #f3f7fc; }
QLabel#eyebrow { color: #65dcc3; font-size: 11px; font-weight: 700; }
QLabel#heading { font-size: 28px; font-weight: 650; color: #f1f5fb; padding-bottom: 8px; }
QLabel#muted { color: #91a1b5; }
QLabel#stat { font-size: 26px; font-weight: 650; color: #6de0c8; }
QLabel#stage { background: #202b38; border: 1px solid #344153; border-radius: 8px; padding: 18px; }
QFrame#sidebar { background: #0d121a; border-right: 1px solid #273142; }
QFrame#inspector { background: #151d28; border-left: 1px solid #273142; }
QListWidget#navigation { background: #0d121a; border: none; outline: none; }
QListWidget#navigation::item { padding: 13px 12px; border-radius: 5px; margin: 2px 8px; color: #98a9bd; }
QListWidget#navigation::item:selected { background: #1d3538; color: #78e4ce; border-left: 3px solid #65dcc3; }
QListWidget#navigation::item:hover { background: #1c2735; }
QPushButton { background: #253141; border: 1px solid #3a495e; border-radius: 5px; padding: 8px 14px; }
QPushButton:hover { background: #334359; border-color: #6f899e; }
QPushButton:pressed { background: #182633; }
QPushButton:disabled { color: #6b788a; background: #1c242e; border-color: #293342; }
QPushButton#primary { background: #24796e; border-color: #44b5a1; color: #f3fffc; font-weight: 600; }
QPushButton#primary:hover { background: #2c9585; }
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {
 background: #0d131c; border: 1px solid #354154; border-radius: 4px; padding: 6px; selection-background-color: #316c6e; }
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus { border-color: #63cdb8; }
QComboBox::drop-down { border: none; width: 22px; }
QGroupBox { border: 1px solid #303d4f; border-radius: 7px; margin-top: 19px; padding: 18px 12px 12px; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; left: 13px; color: #aabacf; }
QTableWidget { background: #101720; alternate-background-color: #17212d; border: 1px solid #303d4f; gridline-color: #283547; selection-background-color: #264b50; }
QHeaderView::section { background: #212e3e; color: #a9bbce; padding: 9px; border: none; border-right: 1px solid #344356; }
QTabWidget::pane { border: 1px solid #303d4f; }
QTabBar::tab { background: #1c2735; color: #9cacc0; padding: 9px 14px; }
QTabBar::tab:selected { background: #2a3c4a; color: #74dfc8; }
QProgressBar { border: 1px solid #354154; border-radius: 4px; text-align: center; min-height: 18px; background: #111b26; }
QProgressBar::chunk { background: #287c70; }
QScrollArea { border: none; }
QSplitter::handle { background: #283345; width: 2px; height: 2px; }
QStatusBar { background: #102825; color: #83d6c4; }
QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 16px; height: 16px; }
QToolTip { color: #e0f4ef; background: #263b42; border: 1px solid #6db6aa; }
"""
