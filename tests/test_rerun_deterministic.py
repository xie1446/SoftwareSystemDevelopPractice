# -*- coding: utf-8 -*-
"""同一快照、同一参数重跑，结果必须逐条一致（阶段一成功标准③ / R-YX-02）。

做法是复制两份一模一样的库各跑一次，再逐行比对，不靠“看起来一样”。
覆盖四类：录取明细、投档日志、结转流水、汇总视图。
"""
from __future__ import annotations

import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.batch import run_engine


def _connect(path) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.execute("PRAGMA foreign_keys = ON")
    return con


def _snapshot(con, run_id: int) -> dict:
    def rows(sql, params=()):
        return [tuple(r) for r in con.execute(sql, params).fetchall()]

    return dict(
        admission=rows(
            "SELECT student_id, plan_id, batch, grad_no, vol_no, seq_no, total_score, tie_no"
            "  FROM admission WHERE run_id=? ORDER BY student_id", (run_id,)),
        bid_log=rows(
            "SELECT batch, grad_no, vol_no, plan_id, IFNULL(student_id,''), action,"
            "       IFNULL(reason_code,''), quota_before, quota_after, IFNULL(seq_no,-1)"
            "  FROM bid_log WHERE run_id=? ORDER BY log_id", (run_id,)),
        transfer_log=rows(
            "SELECT from_plan_id, to_plan_id, amount, seq_no, from_remain"
            "  FROM transfer_log WHERE run_id=? ORDER BY from_plan_id", (run_id,)),
        summary=rows(
            "SELECT school_id, batch, plan_cnt, eff_quota, admitted, remain,"
            "       IFNULL(min_score,-1), IFNULL(last_student,''), IFNULL(last_score,-1)"
            "  FROM v_result_summary ORDER BY school_id, batch"),
    )


def _run_once(db, run_code="RERUN-1"):
    con = _connect(db)
    try:
        res = run_engine(con, year=2027, ver=1, run_code=run_code)
        con.commit()
        snap = _snapshot(con, res["run_id"])
    finally:
        con.close()
    meta = (res["rounds"], res["admitted"], res["totals"], res["transfers"])
    return snap, meta


def test_rerun_same_snapshot_is_identical(small_db, tmp_path):
    other = tmp_path / "second.db"
    shutil.copyfile(small_db, other)

    snap_a, meta_a = _run_once(small_db)
    snap_b, meta_b = _run_once(other)

    assert meta_a == meta_b, "两次运行的轮次/录取数/名额账本/结转不一致"
    for part in ("admission", "bid_log", "transfer_log", "summary"):
        assert snap_a[part] == snap_b[part], f"{part} 两次运行不一致"