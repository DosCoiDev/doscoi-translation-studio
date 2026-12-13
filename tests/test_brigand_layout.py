from app.adapters.files import adapter_for
from app.validators.engine import validate, blocking


def test_brigand_applies_reused_wrapping_after_storage_validation(project):
    path = project.root / "pilot.bsl"
    raw = b'window=Observer,Observe the distant stars.\r\n'
    path.write_bytes(raw)
    project.data.update(adapter="brigand", inputs=[str(path)])
    adapter = adapter_for(project)
    rows = adapter.extract(project)
    body = next(r for r in rows if r["legacy"]["kind"] == "dialogue")
    translation = "遠い星々を静かに観測するために天文台へ向かいましょう。" * 2
    assert not blocking(validate(body, translation, project.data))
    result = adapter.render(path, rows, {body["id"]: translation})
    assert b"/r" in result
    assert result.decode("cp932").replace("/r", "").startswith("window=Observer," + translation)
    assert path.read_bytes() == raw


def test_brigand_multipage_is_quarantined(project):
    path = project.root / "pilot.bsl"
    path.write_bytes(b'window=Observer,Observe the distant stars.\r\n')
    project.data.update(adapter="brigand", inputs=[str(path)])
    row = next(r for r in adapter_for(project).extract(project) if r["legacy"]["kind"] == "dialogue")
    issues = validate(row, "星を観測する。" * 100, project.data)
    assert any(i["rule"] == "brigand_layout" for i in issues)
