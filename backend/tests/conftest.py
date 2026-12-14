# -*- coding: utf-8 -*-
"""测试夹具：每条用例复制一份 data/zk_sim.db（用 backup API，避免 WAL 丢页），
通过 monkeypatch 把连接层指向副本，绝不污染运行库。"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

from app.main import app  # noqa: E402
from app.core import db  # noqa: E402
from app.services import experiment_service, import_service, run_service  # noqa: E402


@pytest.fixture()
def db_path(tmp_path):
    dst = tmp_path / "zk_test.db"
    src = sqlite3.connect(ROOT / "data" / "zk_sim.db")
    out = sqlite3.connect(dst)
    try:
        src.backup(out)
    finally:
        out.close()
        src.close()
    return dst


@pytest.fixture()
def client(db_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(db_path))
    monkeypatch.setattr(run_service, "BACKUP_DIR", db_path.parent / "backup")
    monkeypatch.setattr(import_service, "IMPORT_DIR", db_path.parent / "imports")
    monkeypatch.setattr(experiment_service, "EXPERIMENT_DIR", db_path.parent / "experiments")
    with TestClient(app) as c:
        yield c


def run_once(client, run_code="2027-V1-R01", year=2027, ver=1, scope=0):
    r = client.post("/api/runs", json={"year": year, "ver": ver, "run_code": run_code, "scope": scope})
    return r