# -*- coding: utf-8 -*-
"""导出服务：CSV 流式输出，UTF-8-SIG，列序固定，首行带运行号与参数快照。"""
from __future__ import annotations

import csv
import io
from datetime import datetime

from ..core.errors import AppError
from ..repositories import runs as run_repo
from . import stats_service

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
    run = run_repo.get_run(con, run_id)
    run_repo.require_finished(con, run)

    buf = io.StringIO()
    w = _w(buf)
    # R-TJ-09 导出首行带运行号与参数快照；BOM 让 Excel 按 UTF-8 打开
    yield "\ufeff# run_code=%s year=%s ver=%s scope=%s params=%s generated=%s\n" % (
        run["run_code"], run["year"], run["ver"], run["scope_batch"],
        run["param_json"], datetime.now().isoformat(timespec="seconds"))

    if kind == "summary":
        cols = ["year", "ver", "school_id", "batch", "plan_cnt", "eff_quota", "admitted",
                "remain", "min_score", "last_student", "last_score"]
        rows = con.execute(f"SELECT {','.join(cols)} FROM v_result_summary ORDER BY school_id, batch")
    elif kind == "details":
        cols = ["run_id", "student_id", "student_name", "junior_name", "batch", "grad_no",
                "vol_no", "plan_id", "school_id", "school_name", "category", "junior_id",
                "seq_no", "total_score", "tie_no"]
        rows = con.execute(
            f"SELECT {','.join(cols)} FROM v_bid_detail WHERE run_id=? ORDER BY batch, plan_id, seq_no",
            (run_id,))
    elif kind == "plans":
        cols = ["year", "ver", "school_id", "batch", "plan_id", "category", "junior_id",
                "init_quota", "transfer_in", "eff_quota", "admitted", "remain", "rate"]
        rows = con.execute(
            f"SELECT q.year,q.ver,q.school_id,q.batch,q.plan_id,q.category,q.junior_id,"
            f"q.init_quota,q.transfer_in,q.eff_quota,q.admitted,q.remain,q.rate"
            " FROM v_plan_quota q ORDER BY q.batch, q.school_id, q.plan_id")
    elif kind == "students":
        cols = ["student_id", "name", "junior_id", "total_score", "tie_no",
                "admitted_plan_id", "admitted_batch", "admitted_vol_no", "seq_no"]
        rows = con.execute(
            "SELECT s.student_id, s.name, s.junior_id, s.total_score, s.tie_no,"
            " a.plan_id, a.batch, a.vol_no, a.seq_no"
            " FROM student s LEFT JOIN admission a"
            "   ON a.student_id=s.student_id AND a.run_id=?"
            " ORDER BY s.total_score DESC, s.tie_no, s.student_id", (run_id,))
    else:  # reasons
        cols = ["student_id", "student_name", "junior_id", "total_score", "tie_no", "reason_code", "reason_title"]
        yield _line_header(w, buf, cols)
        for r in run_repo.unadmitted(con, run_id):
            code = stats_service.engine.judge(con, run_id, r["student_id"])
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