# -*- coding: utf-8 -*-
"""tests_qa/ 引擎脚本层 QA 回归测试（独立 QA 测试沉淀，2026-12-19）。

覆盖 scripts/gen_bigdata.py 的两类边界：

1. 高中数 < 3（如 high_schools=1）时数据集里没有任何“统招接收批次=4”的高中，
   曾因 tk4 为空对 len(tk4)=0 取模抛 ZeroDivisionError 导致 /api/data/generate 500
   并残留半个库文件（BUG-QA-08，main 的 fc200ae 已修复：对 tk3/tk4 判空）。
   现改为正式回归用例：生成应成功，且不再产生四批志愿。
2. 默认规模参数（L=500 / G1=620 / Δ=40 / K=3，共 4 个梯度档）与产物规模自洽。
"""
from __future__ import annotations

import pathlib
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import gen_bigdata  # noqa: E402


def test_gen_bigdata_high_schools_less_than_three(tmp_path):
    """BUG-QA-08 回归：high_schools<3 时不再崩溃，产物自洽且不生成四批志愿。"""
    out = tmp_path / "zk_gen_7_10.db"
    counts = gen_bigdata.build(out, n_stu=10, n_high=1, n_jun=1, seed=7)
    assert counts["students"] == 10
    assert counts["highs"] == 1 and counts["juniors"] == 1
    assert counts["plans"] > 0 and counts["volunteers"] > 0
    assert out.is_file() and out.stat().st_size > 0

    con = sqlite3.connect(out)
    try:
        # 唯一的高中接收批次为 3：不应有任何 fourth-batch 志愿或计划
        conn = con.execute("SELECT COUNT(*) FROM volunteer WHERE batch=4").fetchone()[0]
        plan4 = con.execute("SELECT COUNT(*) FROM plan WHERE batch=4").fetchone()[0]
        ver = con.execute(
            "SELECT base_l, base_g1, grad_step, grad_cnt FROM sys_version").fetchone()
    finally:
        con.close()
    assert conn == 0 and plan4 == 0
    assert ver == (500, 620, 40, 3)


def test_gen_bigdata_default_scale_contract(tmp_path):
    """回归保护：3 所高中（含 1 所四批高中）时生成器参数与产物规模自洽。"""
    out = tmp_path / "zk_gen_9_20.db"
    counts = gen_bigdata.build(out, n_stu=20, n_high=3, n_jun=2, seed=9)
    assert counts["students"] == 20
    assert counts["highs"] == 3 and counts["juniors"] == 2
    assert counts["plans"] > 0 and counts["volunteers"] > 0

    con = sqlite3.connect(out)
    try:
        row = con.execute(
            "SELECT base_l, base_g1, grad_step, grad_cnt FROM sys_version").fetchone()
        plan4 = con.execute("SELECT COUNT(*) FROM plan WHERE batch=4").fetchone()[0]
    finally:
        con.close()
    assert row == (500, 620, 40, 3)
    assert plan4 > 0, "3 所高中应包含 1 所四批高中，生成第四批计划"