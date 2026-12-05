import os, tempfile, pytest

@pytest.fixture(autouse=True)
def fresh_db(monkeypatch):
    path = os.path.join(tempfile.mkdtemp(), "test.db")
    import app.db as db
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setenv("MESSAGING_MODE", "simulated")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    db.init_db()
    from app.importer import import_workbook
    import_workbook(os.path.join(os.path.dirname(__file__), "..", "data", "candidate-export.xlsx"))
    yield
