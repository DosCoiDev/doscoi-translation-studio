"""The published version must agree across package metadata, CLI and GUI."""
from pathlib import Path
import json,tomllib,subprocess,sys,os
import pytest
from app import __version__

def test_release_version_surfaces_agree(capsys):
    from app.cli import main
    from app.gui.main import Window
    from PySide6.QtWidgets import QApplication,QLabel
    root=Path(__file__).resolve().parents[1]
    assert tomllib.loads((root/'pyproject.toml').read_text(encoding='utf-8'))['project']['version']==__version__
    with pytest.raises(SystemExit) as result:main(['--version'])
    assert result.value.code==0
    output=capsys.readouterr().out;assert __version__ in output and 'Developer Preview' in output
    # Japanese Windows consoles must not require the launcher to force UTF-8.
    process=subprocess.run([sys.executable,'-m','app.cli','--version'],cwd=root,
        env={**os.environ,'PYTHONIOENCODING':'cp932'},capture_output=True,timeout=20)
    assert process.returncode==0,process.stderr.decode('cp932',errors='replace')
    assert __version__ in process.stdout.decode('cp932') and 'Developer Preview' in process.stdout.decode('cp932')
    app=QApplication.instance() or QApplication([]);window=Window()
    try:
        assert __version__ in window.windowTitle() and 'Developer Preview' in window.windowTitle()
        assert json.loads(window.overview_info.toPlainText())['version']==__version__+' Developer Preview'
        assert any('MIT License' in label.text() and __version__ in label.text() for label in window.findChildren(QLabel))
    finally:window.close();app.processEvents()
