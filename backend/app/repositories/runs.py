# -*- coding: utf-8 -*-
"""运行与结果仓储：sim_run、admission、bid_log、transfer_log 与三个视图。"""
from __future__ import annotations

import json
import logging
import sqlite3

from ..core.errors import AppError
from . import stats as stats_repo
from .base import dicts, first, page_args, page_result

logger = logging.getLogger(__name__)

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
RUN_SELECT_COLS = (
    RUN_COLS +
    ", (SELECT v.data_hash FROM sys_version v"
    "   WHERE v.year=sim_run.year AND v.ver=sim_run.ver) AS data_hash"
)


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
        except (TypeError, ValueError, json.JSONDecodeError) as e:
            logger.warning("解析运行 R%s 的 param_json 失败：%s", row.get("run_id"), e)
    row["completed_batches"] = completed
    row["continue_from"] = continue_from
    return row


def list_runs(con, *, page=None, size=None) -> dict:
    p, s = page_args(page, size)
    total = con.execute("SELECT COUNT(*) FROM sim_run").fetchone()[0]
    items = dicts(con.execute(
        f"SELECT {RUN_SELECT_COLS},"
        " (SELECT COUNT(*) FROM admission a WHERE a.run_id=sim_run.run_id) AS admitted,"
        " (SELECT COUNT(*) FROM transfer_log t WHERE t.run_id=sim_run.run_id) AS transfer_cnt"
        " FROM sim_run ORDER BY run_id DESC LIMIT ? OFFSET ?", (s, (p - 1) * s)))
    return page_result([_run_row(r) for r in items], total, p, s)


def get_run(con, run_id: int) -> dict:
    row = first(con.execute(
        f"SELECT {RUN_SELECT_COLS},"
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


def _resolve_run_id(con: sqlite3.Connection, run_id: int | None = None) -> int | None:
    if run_id is not None:
        return run_id
    row = con.execute(
        "SELECT run_id FROM sim_run WHERE status=2 ORDER BY run_id DESC LIMIT 1").fetchone()
    if row is not None:
        return row[0]
    row = con.execute("SELECT MAX(run_id) FROM sim_run").fetchone()
    return row[0] if row and row[0] is not None else None


def summary(con, run_id: int | None = None) -> list[dict]:
    rid = _resolve_run_id(con, run_id)
    if rid is None:
        return []
    return stats_repo.result_summary(con, rid)


def details(con, run_id: int, *, limit=-1, offset=0) -> list[dict]:
    if limit < 0:
        return dicts(con.execute(
            "SELECT * FROM v_bid_detail WHERE run_id=? ORDER BY batch, plan_id, seq_no", (run_id,)))
    # 先从录取表定位本页考号，再关联学校和姓名，避免深分页时读取前面所有人的信息。
    return dicts(con.execute(
        "SELECT * FROM v_bid_detail WHERE run_id=? AND student_id IN ("
        " SELECT student_id FROM admission WHERE run_id=? ORDER BY batch, plan_id, seq_no"
        " LIMIT ? OFFSET ?) ORDER BY batch, plan_id, seq_no", (run_id, run_id, limit, offset)))


def unadmitted(con, run_id: int, *, limit=-1, offset=0) -> list[dict]:
    # 单版本库按分数索引回表会产生大量随机读取，顺序筛选后再排序。
    return dicts(con.execute(
        "SELECT s.student_id, s.name AS student_name, s.junior_id, j.school_name AS junior_name,"
        " s.total_score, s.tie_no FROM student s NOT INDEXED JOIN school j ON j.school_id=s.junior_id"
        " JOIN sim_run r ON r.run_id=? AND s.year=r.year AND s.ver=r.ver"
        " WHERE s.status=1 AND NOT EXISTS"
        " (SELECT 1 FROM admission a WHERE a.run_id=? AND a.student_id=s.student_id)"
        " ORDER BY s.total_score DESC, s.tie_no, s.student_id"
        " LIMIT ? OFFSET ?", (run_id, run_id, limit, offset)))


def totals(con, run_id: int | None = None) -> dict:
    rid = _resolve_run_id(con, run_id)
    if rid is None:
        return {"plans": 0, "init": 0, "tin": 0, "eff": 0, "admitted": 0, "remain": 0}
    return totals_from_summary(quota_summary(con, rid))


def totals_from_summary(ov: dict) -> dict:
    return {"plans": ov["plans"], "init": ov["init_quota"], "tin": ov["transfer_in"],
            "eff": ov["eff_quota"], "admitted": ov["admitted"], "remain": ov["remain"]}


def quota_summary(con, run_id: int | None = None) -> dict:
    """统一净有效名额口径的名额汇总：与总览、计划统计、四级统计、导出同源。"""
    rid = _resolve_run_id(con, run_id)
    if rid is None:
        return {
            "plans": 0, "init_quota": 0, "transfer_in": 0, "transfer_out": 0,
            "eff_quota": 0, "admitted": 0, "remain": 0, "booked_remain": 0,
            "actual_remain": 0, "rate": 0, "plan_rate": 0, "actual_rate": 0,
            "students": 0, "admit_rate": 0, "student_rate": 0,
        }
    ov = stats_repo.overview(con, rid)
    return {
        "plans": ov["plans"],
        "init_quota": ov["init_quota"],
        "transfer_in": ov["transfer_in"],
        "transfer_out": ov["transfer_out"],
        "eff_quota": ov["eff_quota"],
        "net_eff_quota": ov["eff_quota"],
        "admitted": ov["admitted"],
        "remain": ov["remain"],
        # 兼容旧字段：统一为净有效余额，不再输出重复计算的账面余
        "booked_remain": ov["remain"],
        "actual_remain": ov["remain"],
        "rate": ov["rate"],
        "plan_rate": ov["plan_rate"],
        "actual_rate": ov["actual_rate"],
        "students": ov["students"],
        "admit_rate": ov["admit_rate"],
        "student_rate": ov["student_rate"],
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
    summary_rows = [
        r for r in stats_repo.result_summary(con, run_id)
        if r["school_id"] == school_id and (not batch or r["batch"] == batch)
    ]
    plan_rows = [
        r for r in stats_repo.plan_stats(con, run_id)
        if r["school_id"] == school_id and (not batch or r["batch"] == batch)
    ]
    return {"school_id": school_id, "summary": summary_rows, "plans": plan_rows}


def junior_result(con, run_id: int, junior_id: str) -> dict:
    rows = [r for r in stats_repo.plan_stats(con, run_id)
            if r["batch"] == 2 and r.get("junior_id") == junior_id]
    for r in rows:
        r["admissions"] = plan_admissions(con, run_id, r["plan_id"])
    return {"junior_id": junior_id, "plans": rows}