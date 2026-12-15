# -*- coding: utf-8 -*-
"""未录取原因码判定（对应说明书 4.7 / 表37 的 N-01—N-10）。

口径按 4.7 的伪代码执行：
  N-09 前批已录取 → N-01 低于 L → 逐批逐志愿 N-04 / N-05 / N-06 / N-02 / N-07 / N-08
  → 都没命中则回退到 N-04，最后才是 N-10。
"""
from __future__ import annotations

import sqlite3

from engine.candidate import grad_of

CAT_OF_BATCH = {1: "ZZ", 2: "MB", 3: "TK", 4: "TK"}


def _params(con, year, ver):
    r = con.execute(
        "SELECT base_l, base_g1, grad_step, ctrl_b1, ctrl_b2, ctrl_b3, ctrl_b4"
        "  FROM sys_version WHERE year=? AND ver=?", (year, ver)).fetchone()
    if r is None:
        raise LookupError(f"找不到数据版本 {year}-V{ver}")
    return dict(L=r[0], G1=r[1], STEP=r[2], CTRL={1: r[3], 2: r[4], 3: r[5], 4: r[6]})


def _plan_of(con, *, year, ver, batch, school_id, junior_id):
    """把（批次, 志愿学校, 考生初中）解析成计划；二批按初中分子计划。"""
    if batch == 2:
        return con.execute(
            "SELECT plan_id, init_quota, ctrl_line FROM plan"
            " WHERE year=? AND ver=? AND batch=2 AND status=1"
            "   AND school_id=? AND junior_id=?", (year, ver, school_id, junior_id)).fetchone()
    return con.execute(
        "SELECT plan_id, init_quota, ctrl_line FROM plan"
        " WHERE year=? AND ver=? AND batch=? AND status=1"
        "   AND school_id=? AND category=? AND parent_id IS NULL",
        (year, ver, batch, school_id, CAT_OF_BATCH[batch])).fetchone()


def _filled_round(con, plan_id, run_id):
    """该计划“余额归零”的那一轮在哪个（批次, 梯度, 志愿）：用来区分 N-07 与 N-08。"""
    r = con.execute(
        "SELECT batch, grad_no, vol_no FROM bid_log"
        " WHERE run_id=? AND plan_id=? AND quota_after=0"
        " ORDER BY log_id LIMIT 1", (run_id, plan_id)).fetchone()
    return tuple(r) if r else None


def judge(con: sqlite3.Connection, run_id: int, student_id: str) -> str:
    """返回该考生的原因码：已录取给 N-09，未录取给 N-01—N-08 / N-10。"""
    old_factory = con.row_factory
    con.row_factory = sqlite3.Row
    try:
        if con.execute("SELECT 1 FROM admission WHERE run_id=? AND student_id=?",
                       (run_id, student_id)).fetchone():
            return "N-09"

        run = con.execute("SELECT year, ver FROM sim_run WHERE run_id=?", (run_id,)).fetchone()
        stu = con.execute("SELECT junior_id, total_score FROM student WHERE student_id=?",
                          (student_id,)).fetchone()
        if run is None or stu is None:
            raise LookupError(f"运行 {run_id} 或考生 {student_id} 不存在")
        year, ver = run["year"], run["ver"]
        p = _params(con, year, ver)
        if stu["total_score"] < p["L"]:
            return "N-01"

        fallback = None
        for batch in (1, 2, 3, 4):
            vols = con.execute(
                "SELECT vol_no, school_id FROM volunteer"
                " WHERE student_id=? AND batch=? AND valid_flag=1 ORDER BY vol_no",
                (student_id, batch)).fetchall()
            if not vols:
                fallback = fallback or "N-04"
                continue
            my_grad = grad_of(stu["total_score"], p["L"], p["G1"], p["STEP"])
            for v in vols:
                pl = _plan_of(con, year=year, ver=ver, batch=batch,
                              school_id=v["school_id"], junior_id=stu["junior_id"])
                if pl is None:
                    return "N-05" if batch == 2 else "N-06"
                if batch == 1:
                    q = con.execute(
                        "SELECT qual_status FROM zz_qualification WHERE student_id=? AND school_id=?",
                        (student_id, v["school_id"])).fetchone()
                    if not q or q["qual_status"] != 1:
                        return "N-03"
                eff_ctrl = max(p["CTRL"][batch], pl["ctrl_line"])
                if stu["total_score"] < eff_ctrl:
                    return "N-02"
                filled = _filled_round(con, pl["plan_id"], run_id)
                if filled and filled < (batch, my_grad, v["vol_no"]):
                    return "N-07"
                return "N-08"
        return fallback or "N-10"
    finally:
        con.row_factory = old_factory


def explain(con, run_id):
    """给所有人算一遍：{student_id: 原因码}，供导出和对账用。"""
    ids = [r[0] for r in con.execute("SELECT student_id FROM student ORDER BY student_id")]
    return {sid: judge(con, run_id, sid) for sid in ids}