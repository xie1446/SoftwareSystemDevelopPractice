# -*- coding: utf-8 -*-
"""S11 专项测试：四类脏数据导入校验与回滚（重复考生、非法分数、非法志愿序号、重复同分序号）。

同时覆盖：
  1. 函数级导入校验（直接调用 scripts/import_data.py 的 import_csv_file / import_csv_bytes）；
  2. 混合脏数据原子性（哪怕包含合法行，只要存在阻塞级错误，整批零写入）；
  3. CLI 命令行端到端（subprocess 运行 scripts/import_data.py，检查退出码与 JSON 报告）。
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT / "backend"), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.services import import_service  # noqa: E402
from scripts.import_data import import_csv_bytes, import_csv_file  # noqa: E402

FIX_DIR = ROOT / "tests" / "fixtures" / "s11"


def _con(db: Path) -> sqlite3.Connection:
    con = sqlite3.connect(db)
    con.execute("PRAGMA foreign_keys = ON")
    return con


def _count(db: Path, table: str) -> int:
    con = _con(db)
    try:
        return con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        con.close()


# ---------------------------------------------------------------- 1. 重复考生编号
def test_s11_duplicate_student_blocked(small_db, tmp_path, monkeypatch):
    monkeypatch.setattr(import_service, "IMPORT_DIR", tmp_path / "imports")
    before = _count(small_db, "student")
    con = _con(small_db)
    try:
        res = import_csv_file(con, "student", FIX_DIR / "s11_dup_student.csv")
    finally:
        con.close()

    assert res["ok"] is False and res["code"] == "E-IMP-BLOCK"
    errs = res["report"]["blocking"]
    assert len(errs) == 2
    assert {(e["row"], e["field"], e["value"]) for e in errs} == {
        (2, "student_id", "K01"),
        (4, "student_id", "S11_D1"),
    }
    assert _count(small_db, "student") == before, "阻塞错误时不得写入任何正常行"


# ---------------------------------------------------------------- 2. 非法分数（900 / -5）
def test_s11_invalid_score_blocked(small_db, tmp_path, monkeypatch):
    monkeypatch.setattr(import_service, "IMPORT_DIR", tmp_path / "imports")
    before = _count(small_db, "student")
    con = _con(small_db)
    try:
        res = import_csv_file(con, "student", FIX_DIR / "s11_bad_score.csv")
    finally:
        con.close()

    assert res["ok"] is False and res["code"] == "E-IMP-BLOCK"
    errs = res["report"]["blocking"]
    assert [(e["row"], e["field"], e["value"]) for e in errs] == [
        (2, "total_score", "900"),
        (3, "total_score", "-5"),
    ]
    assert _count(small_db, "student") == before


# ---------------------------------------------------------------- 3. 非法志愿序号（7 / 越界 / 跳号）
def test_s11_invalid_vol_no_blocked(small_db, tmp_path, monkeypatch):
    monkeypatch.setattr(import_service, "IMPORT_DIR", tmp_path / "imports")
    before = _count(small_db, "volunteer")
    con = _con(small_db)
    try:
        res = import_csv_file(con, "volunteer", FIX_DIR / "s11_bad_vol_no.csv")
    finally:
        con.close()

    assert res["ok"] is False and res["code"] == "E-IMP-BLOCK"
    errs = res["report"]["blocking"]
    assert len(errs) == 2
    assert [(e["row"], e["field"], e["value"]) for e in errs] == [
        (2, "vol_no", 7),
        (3, "vol_no", 2),
    ]
    assert _count(small_db, "volunteer") == before

    # 额外验证：志愿序号跳号（缺少第 1 志愿直接填第 2 志愿）同样必须阻塞拒绝
    gap_csv = "student_id,batch,vol_no,school_id\nK16,2,2,H1\n".encode("utf-8-sig")
    con = _con(small_db)
    try:
        res_gap = import_csv_bytes(con, "volunteer", "gap.csv", gap_csv)
    finally:
        con.close()
    assert res_gap["ok"] is False and res_gap["code"] == "E-IMP-BLOCK"
    assert any(e["field"] == "vol_no" and "不连续" in e["message"]
               for e in res_gap["report"]["blocking"])
    assert _count(small_db, "volunteer") == before


# ---------------------------------------------------------------- 4. 重复同分序号
def test_s11_duplicate_tie_no_blocked(small_db, tmp_path, monkeypatch):
    monkeypatch.setattr(import_service, "IMPORT_DIR", tmp_path / "imports")
    before = _count(small_db, "student")
    con = _con(small_db)
    try:
        # 4a. CSV 文件内部重复同分序号（712/1 出现两次）
        res_file = import_csv_file(con, "student", FIX_DIR / "s11_dup_tie_no.csv")
        # 4b. 与库中已有考生（K01: 735分, tie_no=3）冲突
        dup_db_csv = (
            "student_id,name,junior_id,total_score,tie_no,year,ver\n"
            "S11_T3,与库冲突,C2,735,3,2027,1\n"
        ).encode("utf-8-sig")
        res_db = import_csv_bytes(con, "student", "dup_db_tie.csv", dup_db_csv)
    finally:
        con.close()

    assert res_file["ok"] is False and res_file["code"] == "E-IMP-BLOCK"
    assert res_file["report"]["blocking"][0]["row"] == 3
    assert res_file["report"]["blocking"][0]["field"] == "total_score/tie_no"
    assert res_file["report"]["blocking"][0]["value"] == "712/1"

    assert res_db["ok"] is False and res_db["code"] == "E-IMP-BLOCK"
    assert res_db["report"]["blocking"][0]["row"] == 2
    assert res_db["report"]["blocking"][0]["field"] == "total_score/tie_no"
    assert res_db["report"]["blocking"][0]["value"] == "735/3"
    assert _count(small_db, "student") == before


# ---------------------------------------------------------------- 5. 混合脏数据原子回滚
def test_s11_mixed_dirty_batch_rolls_back_all(small_db, tmp_path, monkeypatch):
    """同一 CSV 同时包含 1 条合法考生 + 3 类脏数据：一次性报出全部错误，且合法行也不入库。"""
    monkeypatch.setattr(import_service, "IMPORT_DIR", tmp_path / "imports")
    before = _count(small_db, "student")
    mixed = (
        "student_id,name,junior_id,total_score,tie_no,year,ver\n"
        "S11_OK,合法考生,C1,655,1,2027,1\n"
        "K01,重复学号,C1,656,1,2027,1\n"
        "S11_B1,超高分,C1,900,1,2027,1\n"
        "S11_B2,重复同分序号,C2,655,1,2027,1\n"
    ).encode("utf-8-sig")
    con = _con(small_db)
    try:
        res = import_csv_bytes(con, "student", "mixed.csv", mixed)
    finally:
        con.close()

    assert res["ok"] is False
    fields = [e["field"] for e in res["report"]["blocking"]]
    assert fields == ["student_id", "total_score", "total_score/tie_no"]
    assert res["report"]["imported"] == 0
    assert _count(small_db, "student") == before


# ---------------------------------------------------------------- 6. CLI 端到端验证
def test_s11_cli_rejects_dirty_and_accepts_clean(small_db, tmp_path):
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")

    # 脏数据：退出码 1，返回结构化 JSON 报错
    p_bad = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "import_data.py"),
         "--db", str(small_db), "--kind", "student",
         "--file", str(FIX_DIR / "s11_bad_score.csv"), "--json"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", env=env,
    )
    assert p_bad.returncode == 1
    out_bad = json.loads(p_bad.stdout)
    assert out_bad["ok"] is False and out_bad["code"] == "E-IMP-BLOCK"
    assert out_bad["report"]["blocking_count"] == 2

    # 合法数据：退出码 0，成功写入 1 条
    clean_csv = tmp_path / "clean_student.csv"
    clean_csv.write_text(
        "student_id,name,junior_id,total_score,tie_no,year,ver\n"
        "S11_CLEAN,合法测试生,C1,666,1,2027,1\n",
        encoding="utf-8-sig",
    )
    before = _count(small_db, "student")
    p_ok = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "import_data.py"),
         "--db", str(small_db), "--kind", "student",
         "--file", str(clean_csv), "--json"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", env=env,
    )
    assert p_ok.returncode == 0
    out_ok = json.loads(p_ok.stdout)
    assert out_ok["ok"] is True and out_ok["report"]["imported"] == 1
    assert _count(small_db, "student") == before + 1
