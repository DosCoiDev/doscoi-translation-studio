"""Portable launcher contracts; real Windows setup/launch evidence is separate."""
from pathlib import Path
import json
from unittest.mock import Mock
ROOT=Path(__file__).resolve().parents[1]

def test_bat_wrappers_delegate_to_one_launcher():
    setup=(ROOT/'Setup.bat').read_text(encoding='ascii')
    normal=(ROOT/'DosCoi Translation Studio.bat').read_text(encoding='ascii')
    assert '%~dp0launch.ps1' in setup and '%~dp0launch.ps1' in normal
    assert '-Setup -SetupOnly -Interactive' in setup and '-Desktop' in normal
    assert all('DisableDelayedExpansion' in s for s in [setup,normal])
    assert all('pip ' not in s and 'venv ' not in s for s in [setup,normal])

def test_desktop_success_is_bound_to_this_launch(tmp_path,monkeypatch):
    import app.gui.main
    from app.desktop import main
    ready=tmp_path/'日本語 空白'/'ready.json';failure=tmp_path/'error.json'
    def gui(argv,on_ready):
        assert argv==['demo project.json'];on_ready();return 0
    monkeypatch.setattr(app.gui.main,'main',gui)
    assert main(['--ready-file',str(ready),'--error-file',str(failure),'--nonce','unique-launch-fixture','--project','demo project.json'])==0
    value=json.loads(ready.read_text());assert value['nonce']=='unique-launch-fixture' and value['pid']>0
    assert not failure.exists()

def test_desktop_import_failure_has_setup_guidance(tmp_path,monkeypatch):
    import app.gui.main
    from app.desktop import main
    monkeypatch.setattr(app.gui.main,'main',Mock(side_effect=ModuleNotFoundError('SYNTHETIC_PRIVATE_TEXT')))
    error=tmp_path/'error.json'
    assert main(['--ready-file',str(tmp_path/'ready.json'),'--error-file',str(error),'--nonce','fixture'])==1
    value=json.loads(error.read_text());assert 'Setup.bat' in value['help'] and 'SYNTHETIC_PRIVATE_TEXT' not in error.read_text()
