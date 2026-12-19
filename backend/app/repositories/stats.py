# -*- coding: utf-8 -*-
"""统计仓储：总览、计划明细（含最低分/末位考生）、分数/梯度分布、倒挂、原因下钻。"""
from __future__ import annotations

from .base import dicts, first

PLAN_EXTRA_SQL = """
WITH adm AS (
  SELECT a.plan_id, a.student_id, a.total_score, a.tie_no, a.vol_no, a.grad_no, a.seq_no,
         ROW_NUMBER() OVER (PARTITION BY a.plan_id ORDER BY a.total_score ASC, a.tie_no ASC, a.seq_no ASC) AS rn_min,
         ROW_NUMBER() OVER (PARTITION BY a.plan_id ORDER BY a.seq_no DESC) AS rn_last
    FROM admission a WHERE a.run_id=?
)
"""

NO_VALUE = "无"


def _fill_plan_display(row: dict) -> dict:
    """统一“无人录取显示无”的输出口径，且保留最低分与末位考生为两组独立字段。"""
    has_min = row.get("min_score") not in (None, "", 0) if row.get("min_score") != 0 else True
    # 用原始 attendance 是否存在判断：min_score 为 None 才是无人录取（0 分也可能是有效分数）
    no_adm = row.get("_admitted_for_display", row.get("admitted", 0)) == 0 or row.get("min_score") is None
    if no_adm:
        for k in ("min_score", "min_score_tie_no", "last_student", "last_student_id",
                  "last_score", "last_total_score", "last_vol_no", "last_tie_no",
                  "last_student_tie_no", "last_grad_no", "last_seq_no"):
            row[k] = NO_VALUE
    else:
        row["last_total_score"] = row.get("last_score")
        row["last_student_tie_no"] = row.get("last_tie_no")
    row.pop("_admitted_for_display", None)
    return row


def plan_stats(con, run_id: int) -> list[dict]:
    sql = PLAN_EXTRA_SQL + """
        SELECT q.plan_id, q.year, q.ver, q.school_id, s.school_name, q.batch, q.category,
               q.junior_id, j.school_name AS junior_name, q.init_quota, q.transfer_in,
               IFNULL(tout.amt, 0) AS transfer_out, q.eff_quota,
               q.admitted, q.remain, q.remain - IFNULL(tout.amt, 0) AS actual_remain, q.rate,
               m.total_score AS min_score, m.tie_no AS min_score_tie_no,
               l.student_id AS last_student_id, st.name AS last_student,
               l.total_score AS last_score, l.vol_no AS last_vol_no,
               l.tie_no AS last_tie_no, l.grad_no AS last_grad_no, l.seq_no AS last_seq_no
          FROM v_plan_quota q JOIN school s ON s.school_id=q.school_id
          LEFT JOIN school j ON j.school_id=q.junior_id
          LEFT JOIN (SELECT from_plan_id, SUM(amount) AS amt FROM transfer_log
                      WHERE run_id=? GROUP BY from_plan_id) tout
                 ON tout.from_plan_id=q.plan_id
          LEFT JOIN adm m ON m.plan_id=q.plan_id AND m.rn_min=1
          LEFT JOIN adm l ON l.plan_id=q.plan_id AND l.rn_last=1
          LEFT JOIN student st ON st.student_id=l.student_id
         ORDER BY q.batch, q.school_id, q.plan_id
    """
    rows = dicts(con.execute(sql, (run_id, run_id)))
    for r in rows:
        r["_admitted_for_display"] = r["admitted"]
        _fill_plan_display(r)
    return rows


def overview(con, run_id: int) -> dict:
    t = first(con.execute(
        "SELECT IFNULL(SUM(plan_cnt),0) AS plans, IFNULL(SUM(eff_quota),0) AS eff,"
        " IFNULL(SUM(admitted),0) AS admitted, IFNULL(SUM(remain),0) AS remain"
        " FROM v_result_summary")) or {}
    init = first(con.execute("SELECT IFNULL(SUM(init_quota),0) AS n FROM plan"))["n"]
    transfer_out = first(con.execute(
        "SELECT IFNULL(SUM(amount),0) AS n FROM transfer_log WHERE run_id=?",
        (run_id,)))["n"]
    students = first(con.execute("SELECT COUNT(*) AS n FROM student"))["n"]
    unadm = first(con.execute(
        "SELECT COUNT(*) AS n FROM student s WHERE NOT EXISTS"
        " (SELECT 1 FROM admission a WHERE a.run_id=? AND a.student_id=s.student_id)",
        (run_id,)))["n"]
    eff = t["eff"] or 0
    admitted = t["admitted"] or 0
    booked_remain = t["remain"] or 0
    actual_remain = booked_remain - transfer_out
    return {
        "plans": t["plans"] or 0,
        "init_quota": init,
        "transfer_in": transfer_out,
        "transfer_out": transfer_out,
        "eff_quota": eff,
        "admitted": admitted,
        "remain": booked_remain,
        "booked_remain": booked_remain,
        "actual_remain": actual_remain,
        "rate": round(admitted / eff, 4) if eff else 0,
        "actual_rate": round(admitted / init, 4) if init else 0,
        "students": students,
        "unadmitted": unadm,
        "admit_rate": round((students - unadm) / students, 4) if students else 0,
    }


def score_buckets(con, run_id: int, bucket: int = 10) -> list[dict]:
    adm = {r["b"]: r["n"] for r in dicts(con.execute(
        f"SELECT (total_score/{bucket})*{bucket} AS b, COUNT(*) AS n"
        " FROM admission WHERE run_id=? GROUP BY b", (run_id,)))}
    una = {r["b"]: r["n"] for r in dicts(con.execute(
        f"SELECT (s.total_score/{bucket})*{bucket} AS b, COUNT(*) AS n FROM student s"
        " WHERE NOT EXISTS (SELECT 1 FROM admission a WHERE a.run_id=? AND a.student_id=s.student_id)"
        " GROUP BY b", (run_id,)))}
    out = []
    for b in sorted(set(adm) | set(una)):
        out.append({"bucket": b, "admitted": adm.get(b, 0), "unadmitted": una.get(b, 0)})
    return out


def gradient_buckets(con, run_id: int, base_l: int, base_g1: int, step: int, k: int) -> list[dict]:
    """按梯度区间统计录取/未录取人数（与 engine.candidate.grad_bounds 同口径）。"""
    out = []
    for g in range(1, k + 2):
        if g == 1:
            lo, hi = base_g1, None
            label = f"第1档 ≥{base_g1}"
        else:
            lo = max(base_g1 - (g - 1) * step, base_l)
            hi = base_g1 - (g - 2) * step - 1
            label = f"第{g}档 {lo}—{hi}"
        where = "s.total_score >= ?" + (" AND s.total_score <= ?" if hi is not None else "")
        args = [lo] + ([hi] if hi is not None else [])
        adm = first(con.execute(
            f"SELECT COUNT(*) AS n FROM admission a JOIN student s ON s.student_id=a.student_id"
            f" WHERE a.run_id=? AND {where}", (run_id, *args)))["n"]
        una = first(con.execute(
            f"SELECT COUNT(*) AS n FROM student s WHERE {where} AND NOT EXISTS"
            " (SELECT 1 FROM admission a WHERE a.run_id=? AND a.student_id=s.student_id)",
            (*args, run_id)))["n"]
        out.append({"grad_no": g, "label": label, "low": lo, "high": hi,
                    "admitted": adm, "unadmitted": una})
    return out


def _last_for_plan(con, run_id: int, plan_id: int) -> dict:
    row = first(con.execute(
        "SELECT a.student_id, s.name AS student_name, a.total_score, a.vol_no, a.tie_no, a.grad_no"
        " FROM admission a JOIN student s ON s.student_id=a.student_id"
        " WHERE a.run_id=? AND a.plan_id=? ORDER BY a.seq_no DESC LIMIT 1",
        (run_id, plan_id)))
    return row or {}


def _last_for_school_batch(con, run_id: int, school_id: str, batch: int) -> dict:
    row = first(con.execute(
        "SELECT a.student_id, s.name AS student_name, a.total_score, a.vol_no, a.tie_no, a.grad_no"
        " FROM admission a JOIN plan p ON p.plan_id=a.plan_id"
        " JOIN student s ON s.student_id=a.student_id"
        " WHERE a.run_id=? AND p.school_id=? AND p.batch=?"
        " ORDER BY IFNULL((SELECT MAX(l.log_id) FROM bid_log l WHERE l.run_id=a.run_id"
        "   AND l.plan_id=a.plan_id AND l.student_id=a.student_id AND l.action='ADMIT'),0) DESC,"
        " a.plan_id DESC, a.seq_no DESC LIMIT 1",
        (run_id, school_id, batch)))
    return row or {}


def inversion(con, run_id: int) -> list[dict]:
    rows = dicts(con.execute(
        "SELECT b2.school_id, s.school_name, b2.junior_id, j.school_name AS junior_name,"
        " b2.plan_id, b2.quota, b2.min2, b3.min3, b2.min2 - b3.min3 AS diff"
        " FROM (SELECT p.school_id, p.junior_id, p.plan_id, p.init_quota + IFNULL(t.amt,0) AS quota,"
        "              MIN(a.total_score) AS min2"
        "         FROM admission a JOIN plan p ON p.plan_id=a.plan_id"
        "         LEFT JOIN (SELECT to_plan_id, SUM(amount) amt FROM transfer_log GROUP BY to_plan_id) t"
        "                ON t.to_plan_id=p.plan_id"
        "        WHERE a.run_id=? AND a.batch=2 AND p.batch=2"
        "        GROUP BY p.school_id, p.junior_id, p.plan_id) b2"
        " JOIN (SELECT p.school_id, MIN(a.total_score) AS min3"
        "         FROM admission a JOIN plan p ON p.plan_id=a.plan_id"
        "        WHERE a.run_id=? AND a.batch=3 GROUP BY p.school_id) b3"
        "   ON b3.school_id=b2.school_id"
        " JOIN school s ON s.school_id=b2.school_id"
        " JOIN school j ON j.school_id=b2.junior_id"
        " WHERE b2.min2 > b3.min3"
        " ORDER BY diff DESC, b2.school_id, b2.junior_id", (run_id, run_id)))
    for r in rows:
        b2 = _last_for_plan(con, run_id, r["plan_id"])
        b3 = _last_for_school_batch(con, run_id, r["school_id"], 3)
        r.update({
            "b2_last_student": b2.get("student_name", NO_VALUE),
            "b2_last_student_id": b2.get("student_id", NO_VALUE),
            "b2_last_score": b2.get("total_score", NO_VALUE),
            "b2_last_vol_no": b2.get("vol_no", NO_VALUE),
            "b2_last_tie_no": b2.get("tie_no", NO_VALUE),
            "b3_last_student": b3.get("student_name", NO_VALUE),
            "b3_last_student_id": b3.get("student_id", NO_VALUE),
            "b3_last_score": b3.get("total_score", NO_VALUE),
            "b3_last_vol_no": b3.get("vol_no", NO_VALUE),
            "b3_last_tie_no": b3.get("tie_no", NO_VALUE),
        })
    return rows


def reason_counts(con, run_id: int) -> list[dict]:
    """未录取原因分布：先取未录取名单，判码在 service 层做（复用 engine.reason）。"""
    return dicts(con.execute(
        "SELECT s.student_id, s.name AS student_name, s.junior_id, s.total_score, s.tie_no"
        " FROM student s"
        " WHERE NOT EXISTS (SELECT 1 FROM admission a WHERE a.run_id=? AND a.student_id=s.student_id)"
        " ORDER BY s.student_id", (run_id,)))