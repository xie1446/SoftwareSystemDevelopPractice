# -*- coding: utf-8 -*-
"""pytest 公共夹具：造两种库——空库（跑金标准小例）与小数据集库（跑主推演）。"""
from __future__ import annotations

import contextlib
import io
import pathlib
import shutil
import sqlite3
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SCHEMA = ROOT / "sql" / "schema.sql"


def _connect(path: pathlib.Path) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.execute("PRAGMA foreign_keys = ON")
    return con


@pytest.fixture(scope="session")
def sample_db_source(tmp_path_factory) -> pathlib.Path:
    """用建库 + 灌数脚本现场生成 16 人样例库，不依赖当前运行库 data/zk_sim.db 的内容。"""
    from scripts import seed as seed_script

    dst = tmp_path_factory.mktemp("sample_src") / "zk_sample.db"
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


@pytest.fixture
def empty_db(tmp_path) -> pathlib.Path:
    """按 sql/schema.sql 现场建一个空库。"""
    db = tmp_path / "empty.db"
    con = _connect(db)
    try:
        con.executescript(SCHEMA.read_text(encoding="utf-8"))
        con.commit()
    finally:
        con.close()
    return db


@pytest.fixture
def small_db(tmp_path, sample_db_source) -> pathlib.Path:
    """复制固定的 16 人样例库，并清空四张运行结果表，保证每次测试从干净状态起跑。"""
    db = tmp_path / "small.db"
    shutil.copyfile(sample_db_source, db)
    con = _connect(db)
    try:
        for t in ("admission", "bid_log", "transfer_log", "sim_run"):
            con.execute(f"DELETE FROM {t}")
        con.commit()
    finally:
        con.close()
    return db


@pytest.fixture
def s00_db(empty_db) -> pathlib.Path:
    """S00 金标准：A 校三批 2 个名额、B 校三批 0 个名额，两人同梯度。"""
    con = _connect(empty_db)
    try:
        con.execute(
            "INSERT INTO sys_version (year, ver, base_l, base_g1, grad_step, grad_cnt,"
            " ctrl_b1, ctrl_b2, ctrl_b3, ctrl_b4, status)"
            " VALUES (2027,1,600,720,40,3,650,620,600,600,1)")
        con.executemany(
            "INSERT INTO school (school_id, school_name, school_type, district, recv_batch,"
            " zz_flag, total_quota) VALUES (?,?,?,?,?,?,?)",
            [("A", "甲高中", "H", "越秀", 3, 0, 2),
             ("B", "乙高中", "H", "海珠", 3, 0, 0),
             ("C1", "第一初中", "J", "越秀", None, 0, None)])
        con.executemany(
            "INSERT INTO student (student_id, name, junior_id, total_score, tie_no, year, ver)"
            " VALUES (?,?,?,?,?,2027,1)",
            [("JIA", "甲", "C1", 690, 5), ("YI", "乙", "C1", 710, 9)])
        con.executemany(
            "INSERT INTO volunteer (student_id, batch, vol_no, school_id) VALUES (?,?,?,?)",
            [("JIA", 3, 1, "A"), ("YI", 3, 1, "B"), ("YI", 3, 2, "A")])
        con.executemany(
            "INSERT INTO plan (year, ver, school_id, batch, category, junior_id, init_quota, ctrl_line)"
            " VALUES (2027,1,?,?,?,?,?,?)",
            [("A", 3, "TK", None, 2, 600), ("B", 3, "TK", None, 0, 600)])
        con.commit()
    finally:
        con.close()
    return empty_db
