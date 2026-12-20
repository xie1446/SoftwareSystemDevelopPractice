# -*- coding: utf-8 -*-
"""运行与结果仓储：sim_run、admission、bid_log、transfer_log 与三个视图。"""
from __future__ import annotations

import json
import sqlite3

from ..core.errors import AppError
from .base import dicts, first, page_args, page_result

STATUS_TEXT = {0: "待运行", 1: "运行中", 2: "完成", 3: "失败"}
SCOPE_TEXT = {
    0: "完整投档（1—4批）",
    1: "第1批·自主招生",
    2: "第2批·名额分配（含结转）",
    3: "第3批·统招",
    4: "第4批·统招",
}
RUN_COLS = ("run_id, run_code, year, ver, scope_batch, param_json, mode, rerun_of,"
            " status, oper, started_at, finished_at, remark, created_at")


def _run_row(row: dict) -> dict:
    row["status_text"] = STATUS_TEXT.get(row["status"], "未知")
    scope = row.get("scope_batch", 0)
    row["scope_text"] = SCOPE_TEXT.get(scope, f"批次 {scope}")
    completed = [1, 2, 3, 4] if scope == 0 else ([scope] if scope in (1, 2, 3, 4) else [])
    continue_from = None
    if row.get("param_json"):
        try:
            obj = json.loads(row["param_json"])
            if isinstance(obj, dict):
                if isinstance(obj.get("completed_batches"), list):
                    vals = [int(x) for x in obj["completed_batches"] if x in (1, 2, 3, 4)]
                    if vals:
                        completed = sorted(set(vals))
                if obj.get("continue_from") is not None:
                    continue_from = int(obj["continue_from"])
        except Exception:
            pass
    row["completed_batches"] = completed
    row["continue_from"] = continue_from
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


def clear_run_details(con: sqlite3.Connection) -> None:
    """只清空三张明细表（保留 sim_run 历史记录），用于开启新运行或预检模拟。"""
    for t in ("transfer_log", "bid_log", "admission"):
        con.execute(f"DELETE FROM {t}")


def clear_run_tables(con: sqlite3.Connection) -> None:
    """清空四张运行表，顺序按外键依赖：先子后父。"""
    con.execute("UPDATE sim_run SET rerun_of=NULL")
    clear_run_details(con)
    con.execute("DELETE FROM sim_run")


def summary(con, run_id: int, *, school_id=None, batch=None) -> list[dict]:
    where = ["r.run_id=?"]
    args = [run_id, run_id]
    if school_id is not None:
        where.append("s.school_id=?")
        args.append(school_id)
    if batch:
        where.append("s.batch=?")
        args.append(batch)
    return dicts(con.execute(
        "SELECT s.year, s.ver, s.school_id, s.batch, s.plan_cnt, s.eff_quota, s.admitted,"
        " s.remain, IFNULL(tout.amt, 0) AS transfer_out,"
        " s.remain - IFNULL(tout.amt, 0) AS actual_remain,"
        " s.min_score, s.last_student, s.last_score"
        " FROM v_result_summary s JOIN sim_run r ON r.year=s.year AND r.ver=s.ver"
        " LEFT JOIN ("
        "   SELECT p.school_id, p.batch, SUM(t.amount) AS amt"
        "     FROM transfer_log t JOIN plan p ON p.plan_id = t.from_plan_id"
        "    WHERE t.run_id=? GROUP BY p.school_id, p.batch"
        " ) tout ON tout.school_id = s.school_id AND tout.batch = s.batch"
        f" WHERE {' AND '.join(where)} ORDER BY s.school_id, s.batch", args))


def details(con, run_id: int, *, limit=-1, offset=0) -> list[dict]:
    return dicts(con.execute(
        "SELECT run_id, student_id, student_name, junior_name, batch, grad_no, vol_no,"
        " plan_id, school_id, school_name, category, junior_id, seq_no, total_score, tie_no"
        " FROM v_bid_detail WHERE run_id=? ORDER BY batch, plan_id, seq_no"
        " LIMIT ? OFFSET ?", (run_id, limit, offset)))


def unadmitted(con, run_id: int, *, limit=-1, offset=0) -> list[dict]:
    return dicts(con.execute(
        "SELECT s.student_id, s.name AS student_name, s.junior_id, j.school_name AS junior_name,"
        " s.total_score, s.tie_no FROM student s JOIN school j ON j.school_id=s.junior_id"
        " JOIN sim_run r ON r.year=s.year AND r.ver=s.ver AND r.run_id=?"
        " WHERE NOT EXISTS (SELECT 1 FROM admission a WHERE a.run_id=r.run_id AND a.student_id=s.student_id)"
        " ORDER BY s.total_score DESC, s.tie_no, s.student_id LIMIT ? OFFSET ?",
        (run_id, limit, offset)))


def initial_quota(con, run_id: int) -> int:
    return con.execute(
        "SELECT IFNULL(SUM(p.init_quota),0) FROM plan p"
        " JOIN sim_run r ON r.year=p.year AND r.ver=p.ver"
        " WHERE r.run_id=? AND p.status=1", (run_id,)).fetchone()[0]


def totals(con, run_id: int) -> dict:
    # 运行快照中可能包含多版计划，不能直接汇总整张视图。
    return first(con.execute(
        "SELECT COUNT(*) AS plans, IFNULL(SUM(q.init_quota),0) AS init,"
        " IFNULL(SUM(q.transfer_in),0) AS tin, IFNULL(SUM(q.eff_quota),0) AS eff,"
        " IFNULL(SUM(q.admitted),0) AS admitted, IFNULL(SUM(q.remain),0) AS remain"
        " FROM v_plan_quota q JOIN sim_run r ON r.year=q.year AND r.ver=q.ver"
        " WHERE r.run_id=?", (run_id,)))


def quota_summary(con, run_id: int) -> dict:
    """双口径名额汇总：区分账面余额（含已转出）与实际最终剩余名额（扣除已转出）。"""
    t = totals(con, run_id)
    tout = t["tin"]
    actual_remain = t["remain"] - tout
    eff = t["eff"]
    init = t["init"]
    adm = t["admitted"]
    return {
        "plans": t["plans"],
        "init_quota": init,
        "transfer_in": t["tin"],
        "transfer_out": tout,
        "eff_quota": eff,
        "admitted": adm,
        "booked_remain": t["remain"],
        "actual_remain": actual_remain,
        "rate": round(adm / eff, 4) if eff else 0,
        "actual_rate": round(adm / init, 4) if init else 0,
    }


def progress(con, run_id: int) -> dict:
    run = get_run(con, run_id)
    adm = first(con.execute("SELECT COUNT(*) AS n FROM admission WHERE run_id=?", (run_id,)))["n"]
    last = first(con.execute(
        "SELECT batch, grad_no, vol_no, plan_id, student_id, action, quota_after"
        " FROM bid_log WHERE run_id=? ORDER BY log_id DESC LIMIT 1", (run_id,)))
    return {"run_id": run_id, "status": run["status"], "status_text": run["status_text"],
            "admitted": adm, "last_round": last,
            "note": "运行中可通过独立进度文件查看当前批次/梯度/志愿/计划与余额；已提交明细在运行结束后可见"}


def plan_admissions(con, run_id: int, plan_id: int) -> list[dict]:
    return dicts(con.execute(
        "SELECT a.student_id, s.name AS student_name, s.junior_id, j.school_name AS junior_name,"
        " a.batch, a.grad_no, a.vol_no, a.seq_no, a.total_score, a.tie_no"
        " FROM admission a JOIN student s ON s.student_id=a.student_id"
        " JOIN school j ON j.school_id=s.junior_id"
        " WHERE a.run_id=? AND a.plan_id=? ORDER BY a.seq_no", (run_id, plan_id)))


def school_result(con, run_id: int, school_id: str, batch=None) -> dict:
    summary_rows = summary(con, run_id, school_id=school_id, batch=batch)
    plan_rows = dicts(con.execute(
        "SELECT q.*, j.school_name AS junior_name,"
        " IFNULL(tout.amt, 0) AS transfer_out,"
        " q.remain - IFNULL(tout.amt, 0) AS actual_remain"
        " FROM v_plan_quota q"
        " LEFT JOIN school j ON j.school_id=q.junior_id"
        " JOIN sim_run r ON r.year=q.year AND r.ver=q.ver AND r.run_id=?"
        " LEFT JOIN (SELECT from_plan_id, SUM(amount) AS amt FROM transfer_log WHERE run_id=? GROUP BY from_plan_id) tout"
        "   ON tout.from_plan_id=q.plan_id"
        " WHERE q.school_id=? ORDER BY q.batch, q.plan_id", (run_id, run_id, school_id)))
    return {"school_id": school_id, "summary": summary_rows, "plans": plan_rows}


def junior_result(con, run_id: int, junior_id: str) -> dict:
    rows = dicts(con.execute(
        "SELECT q.*, s.school_name,"
        " IFNULL(tout.amt, 0) AS transfer_out,"
        " q.remain - IFNULL(tout.amt, 0) AS actual_remain"
        " FROM v_plan_quota q JOIN school s ON s.school_id=q.school_id"
        " JOIN sim_run r ON r.year=q.year AND r.ver=q.ver AND r.run_id=?"
        " LEFT JOIN (SELECT from_plan_id, SUM(amount) AS amt FROM transfer_log WHERE run_id=? GROUP BY from_plan_id) tout"
        "   ON tout.from_plan_id=q.plan_id"
        " WHERE q.batch=2 AND q.junior_id=? ORDER BY q.school_id", (run_id, run_id, junior_id)))
    for r in rows:
        r["admissions"] = plan_admissions(con, run_id, r["plan_id"])
    return {"junior_id": junior_id, "plans": rows}