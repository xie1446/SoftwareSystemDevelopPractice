# -*- coding: utf-8 -*-
"""统计仓储：总览、计划明细、分数分布、倒挂；原因分布需要引擎判码，放在 service 层。"""
from __future__ import annotations

from .base import dicts, first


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


def plan_stats(con, run_id: int) -> list[dict]:
    return dicts(con.execute(
        "SELECT q.plan_id, q.year, q.ver, q.school_id, s.school_name, q.batch, q.category,"
        " q.junior_id, j.school_name AS junior_name, q.init_quota, q.transfer_in,"
        " IFNULL(tout.amt, 0) AS transfer_out, q.eff_quota,"
        " q.admitted, q.remain, q.remain - IFNULL(tout.amt, 0) AS actual_remain, q.rate"
        " FROM v_plan_quota q JOIN school s ON s.school_id=q.school_id"
        " LEFT JOIN school j ON j.school_id=q.junior_id"
        " LEFT JOIN (SELECT from_plan_id, SUM(amount) AS amt FROM transfer_log"
        "             WHERE run_id=? GROUP BY from_plan_id) tout"
        "   ON tout.from_plan_id=q.plan_id"
        " ORDER BY q.batch, q.school_id, q.plan_id", (run_id,)))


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


def inversion(con, run_id: int) -> list[dict]:
    return dicts(con.execute(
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


def reason_counts(con, run_id: int) -> list[dict]:
    """未录取原因分布：先取未录取名单，判码在 service 层做（复用 engine.reason）。"""
    return dicts(con.execute(
        "SELECT s.student_id, s.total_score FROM student s"
        " WHERE NOT EXISTS (SELECT 1 FROM admission a WHERE a.run_id=? AND a.student_id=s.student_id)"
        " ORDER BY s.student_id", (run_id,)))