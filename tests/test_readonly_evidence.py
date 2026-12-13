import hashlib
import json
import sqlite3
from app.core.pipeline import prepare
from app.storage.database import Store


def test_read_only_queue_does_not_migrate_legacy_evidence(project):
    prepare(project)
    path=project.state/'studio.sqlite3'
    db=sqlite3.connect(path)
    db.execute('DROP TABLE requests')
    db.commit();db.close()
    before=hashlib.sha256(path.read_bytes()).hexdigest()
    store=Store(project.state,read_only=True)
    row=store.rows()[0]
    assert store.request_history(row['id'])==[]
    store.close()
    assert hashlib.sha256(path.read_bytes()).hexdigest()==before
