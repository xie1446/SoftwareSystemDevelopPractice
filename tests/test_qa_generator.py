# -*- coding: utf-8 -*-
"""QA 回归探测（引擎脚本层，2026-12-19，分支 test/qa-regression）。

BUG-QA-08：/api/data/generate 的入参校验允许 high_schools=1（ge=1），但
scripts/gen_bigdata.py 在高中数 < 3 时没有任何“统招接收批次=4”的高中（tk4 为空），
生成四批志愿时对 len(tk4)=0 取模抛 ZeroDivisionError，接口表现为 500 且残留半个库文件。
"""
from __future__ import annotations

import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import gen_bigdata  # noqa: E402


@pytest.mark.xfail(strict=False, raises=ZeroDivisionError, reason=(
    "BUG-QA-08: high_schools<3 时无四批高中，gen_bigdata.build 对 len(tk4)=0 取模崩溃"))
def test_gen_bigdata_high_schools_less_than_three(tmp_path):
    out = tmp_path / "zk_gen_7_10.db"
    counts = gen_bigdata.build(out, n_stu=10, n_high=1, n_jun=1, seed=7)
    assert counts["students"] == 10 and counts["highs"] == 1


def test_gen_bigdata_default_scale_contract(tmp_path):
    """回归保护：3 所高中（含 1 所四批高中）时生成器参数与产物规模自洽。"""
    out = tmp_path / "zk_gen_9_20.db"
    counts = gen_bigdata.build(out, n_stu=20, n_high=3, n_jun=2, seed=9)
    assert counts["students"] == 20
    assert counts["highs"] == 3 and counts["juniors"] == 2
    assert counts["plans"] > 0 and counts["volunteers"] > 0
    # 生成库参数：L=500 / G1=620 / Δ=40 / K=3（4 档），与 admission.ck_adm_grad 1..4 对齐
    import sqlite3
    con = sqlite3.connect(out)
    try:
        row = con.execute(
            "SELECT base_l, base_g1, grad_step, grad_cnt FROM sys_version").fetchone()
    finally:
        con.close()
    assert row == (500, 620, 40, 3)