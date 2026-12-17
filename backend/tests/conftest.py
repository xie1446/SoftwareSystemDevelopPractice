# -*- coding: utf-8 -*-
"""测试夹具：在临时目录用建库 + 灌数脚本生成固定的 16 人样例库，每条用例复制一份
（用 backup API，避免 WAL 丢页），绝不受“当前运行库被切换成大数据集”的影响。"""
from __future__ import annotations

import contextlib
import io
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

from app.main import app  # noqa: E402
from app.core import db  # noqa: E402
from app.services import experiment_service, import_service, run_service  # noqa: E402


@pytest.fixture(scope="session")
def sample_db(tmp_path_factory):
    """固定的 16 人样例库（不读 data/zk_sim.db，避免运行库切换后测试基线漂移）。"""
    from scripts import seed as seed_script

    dst = tmp_path_factory.mktemp("sample") / "zk_sample.db"
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "init_db.py"), "--db", str(dst)],
                       cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert p.returncode == 0, p.stdout + p.stderr
    old = seed_script.DB_PATH
    seed_script.DB_PATH = dst
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = seed_script.main()
    finally:
        seed_script.DB_PATH = old
    assert rc == 0
    return dst


@pytest.fixture()
def db_path(tmp_path, sample_db):
    dst = tmp_path / "zk_test.db"
    src = sqlite3.connect(sample_db)
    out = sqlite3.connect(dst)
    try:
        src.backup(out)
    finally:
        out.close()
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