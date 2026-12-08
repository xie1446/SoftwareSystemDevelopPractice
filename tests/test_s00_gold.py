# -*- coding: utf-8 -*-
"""S00 金标准：验证「顺序先于分数」——低分先录、高分因志愿错位先记 N-07 再滑到志愿 2。"""
from __future__ import annotations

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


def test_s00_gold(s00_db):
    con = _connect(s00_db)
    try:
        res = run_engine(con, year=2027, ver=1, run_code="S00-GOLD")
        con.commit()

        # 1. A 校录 2 人
        rows = con.execute(
            "SELECT a.student_id, a.total_score, a.vol_no, a.seq_no, a.batch"
            "  FROM admission a JOIN plan p ON p.plan_id = a.plan_id"
            " WHERE p.school_id = 'A' AND a.run_id = ? ORDER BY a.seq_no",
            (res["run_id"],)).fetchall()
        assert [r[0] for r in rows] == ["JIA", "YI"], f"A 校录取名单错：{rows}"
        assert rows[0][1] == 690 and rows[1][1] == 710, f"分数错：{rows}"

        # 2. 甲先录（志愿 1，seq 1），乙后录（志愿 2，seq 2）——顺序先于分数
        assert (rows[0][2], rows[0][3]) == (1, 1), f"甲应为志愿 1、seq 1：{rows[0]}"
        assert (rows[1][2], rows[1][3]) == (2, 2), f"乙应为志愿 2、seq 2：{rows[1]}"
        assert rows[0][3] < rows[1][3], "seq 顺序错"

        # 3. A 校最低录取分 = 690（不是末位考生的 710）
        min_score = con.execute(
            "SELECT MIN(a.total_score) FROM admission a JOIN plan p ON p.plan_id = a.plan_id"
            " WHERE p.school_id = 'A' AND a.run_id = ?", (res["run_id"],)).fetchone()[0]
        assert min_score == 690, f"最低录取分应为 690，实际 {min_score}"

        # 4. 末位考生 = 乙 710 志愿 2
        last = con.execute(
            "SELECT a.student_id, a.total_score, a.vol_no, a.seq_no"
            "  FROM admission a JOIN plan p ON p.plan_id = a.plan_id"
            " WHERE p.school_id = 'A' AND a.run_id = ? ORDER BY a.seq_no DESC LIMIT 1",
            (res["run_id"],)).fetchone()
        assert last == ("YI", 710, 2, 2), f"末位考生应为 乙/710/志愿2，实际 {last}"

        # 5. 乙在 B 校记 N-07（计划余额为 0，属于“更早轮次已满”）
        n07 = con.execute(
            "SELECT COUNT(*) FROM bid_log"
            " WHERE run_id=? AND student_id='YI' AND action='REJECT' AND reason_code='N-07'",
            (res["run_id"],)).fetchone()[0]
        assert n07 == 1, f"乙应记 1 条 N-07，实际 {n07}"

        # 6. 总量：录 2、转 0
        assert res["admitted"] == 2, f"应录 2 人，实际 {res['admitted']}"
        assert res["transfers"] == [], "本项目不应发生结转"
    finally:
        con.close()
