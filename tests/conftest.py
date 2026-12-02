"""Kazdy test dostaje pusta, swieza baze w katalogu tymczasowym -
prawdziwe dane z data/ nigdy nie sa dotykane."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# Ustawione PRZED importem mini_erp - get_app_dir() nie wskaze na data/ projektu.
os.environ["PIESEL_DATA_DIR"] = tempfile.mkdtemp(prefix="piesel_test_")

import pytest  # noqa: E402


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("PIESEL_DATA_DIR", str(tmp_path))
    from mini_erp import database
    monkeypatch.setattr(database, "DATABASE_PATH", tmp_path / "test.sqlite3")
    database.init_db()
    return database
