# -*- coding: utf-8 -*-
"""导出服务：CSV 流式输出，UTF-8-SIG，列序固定，首行带运行号与参数快照。"""
from __future__ import annotations

import csv
import io
from datetime import datetime

from ..core.errors import AppError
from ..repositories import runs as run_repo
from . import snapshot_store, stats_service

KINDS = ("summary", "details", "plans", "students", "reasons")


def _w(buf: io.StringIO):
    return csv.writer(buf)


def _line(buf: io.StringIO) -> str:
    v = buf.getvalue()
    buf.seek(0)
    buf.truncate(0)
    return v


def stream(con, run_id: int, kind: str):
    if kind not in KINDS:
        raise AppError("E-VAL-001", f"未知导出类型 {kind}，可选 {', '.join(KINDS)}")
    run = snapshot_store.ensure_queryable(con, run_id)

    buf = io.StringIO()
    w = _w(buf)
    # R-TJ-09 导出首行带运行号与参数快照；BOM 让 Excel 按 UTF-8 打开
    yield "\ufeff# run_code=%s year=%s ver=%s scope=%s params=%s generated=%s\n" % (
        run["run_code"], run["year"], run["ver"], run["scope_batch"],
        run["param_json"], datetime.now().isoformat(timespec="seconds"))

    with snapshot_store.open_run_conn(con, run_id) as rcon:
        if kind == "summary":
            cols = ["year", "ver", "school_id", "batch", "plan_cnt", "eff_quota", "admitted",
                    "remain", "min_score", "last_student", "last_score"]
            rows = rcon.execute(f"SELECT {','.join(cols)} FROM v_result_summary ORDER BY school_id, batch").fetchall()
        elif kind == "details":
            cols = ["run_id", "student_id", "student_name", "junior_name", "batch", "grad_no",
                    "vol_no", "plan_id", "school_id", "school_name", "category", "junior_id",
                    "seq_no", "total_score", "tie_no"]
            rows = rcon.execute(
                f"SELECT {','.join(cols)} FROM v_bid_detail WHERE run_id=? ORDER BY batch, plan_id, seq_no",
                (run_id,)).fetchall()
        elif kind == "plans":
            cols = ["year", "ver", "school_id", "batch", "plan_id", "category", "junior_id",
                    "init_quota", "transfer_in", "transfer_out", "eff_quota", "admitted",
                    "remain", "actual_remain", "rate"]
            rows = rcon.execute(
                "SELECT q.year,q.ver,q.school_id,q.batch,q.plan_id,q.category,q.junior_id,"
                "q.init_quota,q.transfer_in,IFNULL(tout.amt,0),q.eff_quota,q.admitted,"
                "q.remain,q.remain-IFNULL(tout.amt,0),q.rate"
                " FROM v_plan_quota q"
                " LEFT JOIN (SELECT from_plan_id, SUM(amount) AS amt FROM transfer_log"
                "             WHERE run_id=? GROUP BY from_plan_id) tout"
                "   ON tout.from_plan_id=q.plan_id"
                " ORDER BY q.batch, q.school_id, q.plan_id", (run_id,)).fetchall()
        elif kind == "students":
            cols = ["student_id", "name", "junior_id", "total_score", "tie_no",
                    "admitted_plan_id", "admitted_batch", "admitted_vol_no", "seq_no"]
            rows = rcon.execute(
                "SELECT s.student_id, s.name, s.junior_id, s.total_score, s.tie_no,"
                " a.plan_id, a.batch, a.vol_no, a.seq_no"
                " FROM student s LEFT JOIN admission a"
                "   ON a.student_id=s.student_id AND a.run_id=?"
                " ORDER BY s.total_score DESC, s.tie_no, s.student_id", (run_id,)).fetchall()
        else:  # reasons
            cols = ["student_id", "student_name", "junior_id", "total_score", "tie_no", "reason_code", "reason_title"]
            yield _line_header(w, buf, cols)
            unadm = run_repo.unadmitted(rcon, run_id)
            codes = stats_service.engine.judge_many(
                rcon, run_id, [r["student_id"] for r in unadm])
            for r in unadm:
                code = codes[r["student_id"]]
                w.writerow([r["student_id"], r["student_name"], r["junior_id"],
                            r["total_score"], r["tie_no"], code,
                            stats_service.REASON_TITLE.get(code, code)])
                yield _line(buf)
            return

    yield _line_header(w, buf, cols)
    for row in rows:
        w.writerow(list(row))
        yield _line(buf)


def _line_header(w, buf, cols) -> str:
    w.writerow(cols)
    v = buf.getvalue()
    buf.seek(0)
    buf.truncate(0)
    return v


def filename(run, kind: str) -> str:
    return f"{run['run_code']}_{kind}.csv"