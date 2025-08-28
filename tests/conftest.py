# tests/conftest.py
import os
import sys
import pathlib
import pytest

# ルートを Python パスに追加
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# すべてのテストで SQLite in-memory を強制
@pytest.fixture(autouse=True)
def force_sqlite(monkeypatch):
    monkeypatch.setenv("db_engine", "sqlite")
    monkeypatch.setenv("SQLITE_PATH", ":memory:")
    yield
