# -*- coding: utf-8 -*-
"""运行与结果仓储：sim_run、admission、bid_log、transfer_log 与三个视图。"""
from __future__ import annotations

import sqlite3

from ..core.errors import AppError
from .base import dicts, first, page_args, page_result

STATUS_TEXT = {0: "待运行", 1: "运行中", 2: "完成", 3: "失败"}
RUN_COLS = ("run_id, run_code, year, ver, scope_batch, param_json, mode, rerun_of,"
            " status, oper, started_at, finished_at, remark, created_at")


def _run_row(row: dict) -> dict:
    row["status_text"] = STATUS_TEXT.get(row["status"], "未知")
    return row


def list_runs(con, *, page=None, size=None) -> dict:
    p, s = page_args(page, size)
    total = con.execute("SELECT COUNT(*) FROM sim_run").fetchone()[0]
    items = dicts(con.execute(
        f"SELECT {RUN_COLS},"
        " (SELECT COUNT(*) FROM admission a WHERE a.run_id=sim_run.run_id) AS admitted,"
        " (SELECT COUNT(*) FROM transfer_log t WHERE t.run_id=sim_run.run_id) AS transfer_cnt"
        " FROM sim_run ORDER BY run_id DESC LIMIT ? OFFSET ?", (s, (p - 1) * s)))
    return page_result([_run_row(r) for r in items], total, p, s)


def get_run(con, run_id: int) -> dict:
    row = first(con.execute(
        f"SELECT {RUN_COLS},"
        " (SELECT COUNT(*) FROM admission a WHERE a.run_id=sim_run.run_id) AS admitted,"
        " (SELECT COUNT(*) FROM transfer_log t WHERE t.run_id=sim_run.run_id) AS transfer_cnt"
        " FROM sim_run WHERE run_id=?", (run_id,)))
    if row is None:
        raise AppError("E-NOT-FOUND", f"运行 {run_id} 不存在", 404)
    return _run_row(row)


def require_finished(con: sqlite3.Connection, run: dict) -> None:
    """运行必须已完成，且是库里最近一次运行。

    阶段二口径是“库里只保留一次运行结果”（三个视图全表聚合），重跑/新运行会清掉
    旧明细；旧 run 行仍在 sim_run 里，但明细已不存在，直接查会给空结果，必须报错。
    """
    if run["status"] != 2:
        raise AppError("E-EXPIRED", f"运行 {run['run_id']} 未完成（当前状态：{run['status_text']}），结果不可查询", 409)
    latest = con.execute("SELECT MAX(run_id) FROM sim_run").fetchone()[0]
    if latest != run["run_id"]:
        raise AppError("E-EXPIRED",
                       f"运行 {run['run_id']} 的明细已被后续运行 R{latest} 替换，仅保留最近一次",
                       409, {"latest_run_id": latest})


def clear_run_tables(con: sqlite3.Connection) -> None:
    """清空四张运行表，顺序按外键依赖：先子后父。"""
    con.execute("UPDATE sim_run SET rerun_of=NULL")
    for t in ("transfer_log", "bid_log", "admission"):
        con.execute(f"DELETE FROM {t}")
    con.execute("DELETE FROM sim_run")


def summary(con) -> list[dict]:
    return dicts(con.execute(
        "SELECT year, ver, school_id, batch, plan_cnt, eff_quota, admitted, remain,"
        " min_score, last_student, last_score FROM v_result_summary"
        " ORDER BY school_id, batch"))


def details(con, run_id: int) -> list[dict]:
    return dicts(con.execute(
        "SELECT run_id, student_id, student_name, junior_name, batch, grad_no, vol_no,"
        " plan_id, school_id, school_name, category, junior_id, seq_no, total_score, tie_no"
        " FROM v_bid_detail WHERE run_id=? ORDER BY batch, plan_id, seq_no", (run_id,)))


def unadmitted(con, run_id: int) -> list[dict]:
    return dicts(con.execute(
        "SELECT s.student_id, s.name AS student_name, s.junior_id, j.school_name AS junior_name,"
        " s.total_score, s.tie_no FROM student s JOIN school j ON j.school_id=s.junior_id"
        " WHERE NOT EXISTS (SELECT 1 FROM admission a WHERE a.run_id=? AND a.student_id=s.student_id)"
        " ORDER BY s.total_score DESC, s.tie_no, s.student_id", (run_id,)))


def totals(con) -> dict:
    r = first(con.execute(
        "SELECT IFNULL(SUM(plan_cnt),0) AS plans, IFNULL(SUM(eff_quota),0) AS eff,"
        " IFNULL(SUM(admitted),0) AS admitted, IFNULL(SUM(remain),0) AS remain"
        " FROM v_result_summary"))
    init = first(con.execute("SELECT IFNULL(SUM(init_quota),0) AS n FROM plan"))["n"]
    tin = first(con.execute("SELECT IFNULL(SUM(amount),0) AS n FROM transfer_log"))["n"]
    return {"plans": r["plans"], "init": init, "tin": tin, "eff": r["eff"],
            "admitted": r["admitted"], "remain": r["remain"]}


def progress(con, run_id: int) -> dict:
    run = get_run(con, run_id)
    adm = first(con.execute("SELECT COUNT(*) AS n FROM admission WHERE run_id=?", (run_id,)))["n"]
    last = first(con.execute(
        "SELECT batch, grad_no, vol_no, plan_id, student_id, action, quota_after"
        " FROM bid_log WHERE run_id=? ORDER BY log_id DESC LIMIT 1", (run_id,)))
    return {"run_id": run_id, "status": run["status"], "status_text": run["status_text"],
            "admitted": adm, "last_round": last,
            "note": "引擎单事务提交，运行中只能看到状态；轮次明细在提交后可见"}


def plan_admissions(con, run_id: int, plan_id: int) -> list[dict]:
    return dicts(con.execute(
        "SELECT a.student_id, s.name AS student_name, s.junior_id, j.school_name AS junior_name,"
        " a.batch, a.grad_no, a.vol_no, a.seq_no, a.total_score, a.tie_no"
        " FROM admission a JOIN student s ON s.student_id=a.student_id"
        " JOIN school j ON j.school_id=s.junior_id"
        " WHERE a.run_id=? AND a.plan_id=? ORDER BY a.seq_no", (run_id, plan_id)))


def school_result(con, run_id: int, school_id: str, batch=None) -> dict:
    where = ["school_id=?"]
    args: list = [school_id]
    if batch:
        where.append("batch=?")
        args.append(batch)
    summary_rows = dicts(con.execute(
        f"SELECT * FROM v_result_summary WHERE {' AND '.join(where)} ORDER BY batch", args))
    plan_rows = dicts(con.execute(
        "SELECT q.*, j.school_name AS junior_name FROM v_plan_quota q"
        " LEFT JOIN school j ON j.school_id=q.junior_id"
        " WHERE q.school_id=? ORDER BY q.batch, q.plan_id", (school_id,)))
    return {"school_id": school_id, "summary": summary_rows, "plans": plan_rows}


def junior_result(con, run_id: int, junior_id: str) -> dict:
    rows = dicts(con.execute(
        "SELECT q.*, s.school_name FROM v_plan_quota q JOIN school s ON s.school_id=q.school_id"
        " WHERE q.batch=2 AND q.junior_id=? ORDER BY q.school_id", (junior_id,)))
    for r in rows:
        r["admissions"] = plan_admissions(con, run_id, r["plan_id"])
    return {"junior_id": junior_id, "plans": rows}