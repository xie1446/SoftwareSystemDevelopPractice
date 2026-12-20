# -*- coding: utf-8 -*-
"""统计仓储：总览、计划明细（含最低分/末位考生）、分数/梯度分布、倒挂、原因下钻。

口径（与阶段一 R-TF-05、R-TJ-05 一致）：
  - 计划有效名额 eff_quota = init_quota + transfer_in - transfer_out（净有效口径）；
  - 最低分 min_score = 组内实际录取考生的最低 total_score；
  - min_score_tie_no = 最低分考生中按实际录取顺序最后一条的 tie_no；
  - 末位考生 = 组内实际投档录取日志（bid_log action='ADMIT' 最大 log_id）最后一条，
    计划级使用计划内最大 seq_no（与日志顺序一致）；
  - 无人录取的组，最低分、最低分同分序号、末位考生各字段统一输出 "无"。
"""
from __future__ import annotations

from .base import dicts, first

NO_VALUE = "无"


def _run_version(con, run_id: int) -> tuple[int, int] | None:
    row = con.execute("SELECT year, ver FROM sim_run WHERE run_id=?", (run_id,)).fetchone()
    return (row[0], row[1]) if row else None


def _fill_plan_display(row: dict) -> dict:
    """统一“无人录取显示无”的输出口径，且保留最低分与末位考生为两组独立字段。"""
    no_adm = row.get("_admitted_for_display", row.get("admitted", 0)) == 0 \
        or row.get("min_score") in (None, "")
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


def plan_stats(con, run_id: int, plan_id: int | None = None) -> list[dict]:
    """计划级统计：唯一权威的 SQL 口径，统计/名单/学校结果/四级统计/导出共用。"""
    pid_filter = " AND q.plan_id=?" if plan_id is not None else ""
    sql = f"""
        WITH rv AS (SELECT year, ver FROM sim_run WHERE run_id=?),
        tin AS (SELECT to_plan_id AS pid, SUM(amount) AS amt FROM transfer_log
                 WHERE run_id=? GROUP BY to_plan_id),
        tout AS (SELECT from_plan_id AS pid, SUM(amount) AS amt FROM transfer_log
                  WHERE run_id=? GROUP BY from_plan_id),
        cnt AS (SELECT plan_id AS pid, COUNT(*) AS cnt FROM admission
                 WHERE run_id=? GROUP BY plan_id),
        lgs AS (
          SELECT plan_id AS pid, student_id AS sid, MAX(log_id) AS log_id
            FROM bid_log WHERE run_id=? AND action='ADMIT'
           GROUP BY plan_id, student_id
        ),
        adm AS (
          SELECT a.plan_id, a.student_id, a.total_score, a.tie_no, a.vol_no,
                 a.grad_no, a.seq_no, IFNULL(lg.log_id, 0) AS log_id,
                 ROW_NUMBER() OVER (
                   PARTITION BY a.plan_id
                   ORDER BY a.total_score ASC, a.seq_no DESC,
                            IFNULL(lg.log_id, 0) DESC, a.student_id DESC
                 ) AS rn_min,
                 ROW_NUMBER() OVER (
                   PARTITION BY a.plan_id
                   ORDER BY IFNULL(lg.log_id, 0) DESC, a.seq_no DESC, a.student_id DESC
                 ) AS rn_last
            FROM admission a
            LEFT JOIN lgs lg ON lg.pid=a.plan_id AND lg.sid=a.student_id
           WHERE a.run_id=?
        ),
        q AS (
          SELECT p.plan_id, p.year, p.ver, p.school_id, p.batch, p.category, p.junior_id,
                 p.init_quota,
                 IFNULL(tin.amt, 0) AS transfer_in,
                 IFNULL(tout.amt, 0) AS transfer_out,
                 p.init_quota + IFNULL(tin.amt, 0) - IFNULL(tout.amt, 0) AS eff_quota,
                 IFNULL(cnt.cnt, 0) AS admitted,
                 p.init_quota + IFNULL(tin.amt, 0) - IFNULL(tout.amt, 0)
                   - IFNULL(cnt.cnt, 0) AS remain
            FROM plan p
            JOIN rv ON p.year=rv.year AND p.ver=rv.ver
            LEFT JOIN tin ON tin.pid=p.plan_id
            LEFT JOIN tout ON tout.pid=p.plan_id
            LEFT JOIN cnt ON cnt.pid=p.plan_id
           WHERE p.status=1
        )
        SELECT q.plan_id, q.year, q.ver, q.school_id, s.school_name, q.batch, q.category,
               q.junior_id, j.school_name AS junior_name, q.init_quota, q.transfer_in,
               q.transfer_out, q.eff_quota, q.admitted, q.remain,
               q.remain AS actual_remain,
               ROUND(q.admitted * 1.0 / NULLIF(q.eff_quota, 0), 4) AS rate,
               m.total_score AS min_score, m.tie_no AS min_score_tie_no,
               l.student_id AS last_student_id, st.name AS last_student,
               l.total_score AS last_score, l.vol_no AS last_vol_no,
               l.tie_no AS last_tie_no, l.grad_no AS last_grad_no,
               l.seq_no AS last_seq_no
          FROM q
          JOIN school s ON s.school_id=q.school_id
          LEFT JOIN school j ON j.school_id=q.junior_id
          LEFT JOIN adm m ON m.plan_id=q.plan_id AND m.rn_min=1
          LEFT JOIN adm l ON l.plan_id=q.plan_id AND l.rn_last=1
          LEFT JOIN student st ON st.student_id=l.student_id
         WHERE 1=1 {pid_filter}
         ORDER BY q.batch, q.school_id, q.plan_id
    """
    args: list = [run_id, run_id, run_id, run_id, run_id, run_id]
    if plan_id is not None:
        args.append(plan_id)
    rows = dicts(con.execute(sql, args))
    for r in rows:
        r["_admitted_for_display"] = r["admitted"]
        _fill_plan_display(r)
        r["last_total_score"] = r["last_score"]
        r["last_student_tie_no"] = r["last_tie_no"]
    return rows


def plan_stat(con, run_id: int, plan_id: int) -> dict | None:
    rows = plan_stats(con, run_id, plan_id=plan_id)
    return rows[0] if rows else None


def admitted_rows(con, run_id: int) -> list[dict]:
    """组级统计的原始录取行，附带实际投档录取日志的最大 log_id。"""
    return dicts(con.execute(
        "SELECT p.school_id, p.batch, p.category, p.junior_id, p.plan_id,"
        " a.student_id, s.name AS student_name, a.total_score, a.vol_no, a.tie_no,"
        " a.grad_no, a.seq_no,"
        " IFNULL((SELECT MAX(l.log_id) FROM bid_log l WHERE l.run_id=a.run_id"
        "   AND l.plan_id=a.plan_id AND l.student_id=a.student_id AND l.action='ADMIT'), 0) AS log_id"
        " FROM admission a JOIN plan p ON p.plan_id=a.plan_id AND p.status=1"
        " JOIN student s ON s.student_id=a.student_id"
        " WHERE a.run_id=? ORDER BY a.student_id", (run_id,)))


def last_by_log(rows: list[dict]) -> dict | None:
    if not rows:
        return None
    return max(rows, key=lambda r: (r.get("log_id") or 0, r.get("seq_no") or 0,
                                    str(r.get("student_id") or "")))


def min_score_row(rows: list[dict]) -> dict | None:
    """最低分中实际录取顺序最后一条（最大 seq_no，确定性 tie-breaker）。"""
    if not rows:
        return None
    low = min(r["total_score"] for r in rows)
    cands = [r for r in rows if r["total_score"] == low]
    return max(cands, key=lambda r: (r.get("seq_no") or 0, r.get("log_id") or 0,
                                     str(r.get("student_id") or "")))


def result_summary(con, run_id: int) -> list[dict]:
    """学校×批次汇总（净有效名额 + 末位考生按实际投档日志），供页面/导出共用。"""
    sql = """
        WITH rv AS (SELECT year, ver FROM sim_run WHERE run_id=?),
        p AS (
          SELECT p.plan_id, p.year, p.ver, p.school_id, p.batch, p.init_quota,
                 IFNULL(tin.amt, 0) AS transfer_in,
                 IFNULL(tout.amt, 0) AS transfer_out,
                 p.init_quota + IFNULL(tin.amt, 0) - IFNULL(tout.amt, 0) AS eff_quota,
                 IFNULL(cnt.cnt, 0) AS admitted,
                 p.init_quota + IFNULL(tin.amt, 0) - IFNULL(tout.amt, 0)
                   - IFNULL(cnt.cnt, 0) AS remain
            FROM plan p JOIN rv ON p.year=rv.year AND p.ver=rv.ver
            LEFT JOIN (SELECT to_plan_id pid, SUM(amount) amt FROM transfer_log
                        WHERE run_id=? GROUP BY to_plan_id) tin ON tin.pid=p.plan_id
            LEFT JOIN (SELECT from_plan_id pid, SUM(amount) amt FROM transfer_log
                        WHERE run_id=? GROUP BY from_plan_id) tout ON tout.pid=p.plan_id
            LEFT JOIN (SELECT plan_id pid, COUNT(*) cnt FROM admission
                        WHERE run_id=? GROUP BY plan_id) cnt ON cnt.pid=p.plan_id
           WHERE p.status=1
        ),
        ar AS (
          SELECT p.school_id, p.batch, p.plan_id, a.student_id, st.name AS student_name,
                 a.total_score, a.vol_no, a.tie_no, a.grad_no, a.seq_no,
                 IFNULL((SELECT MAX(l.log_id) FROM bid_log l WHERE l.run_id=a.run_id
                   AND l.plan_id=a.plan_id AND l.student_id=a.student_id
                   AND l.action='ADMIT'), 0) AS log_id
            FROM admission a JOIN p ON p.plan_id=a.plan_id
            JOIN student st ON st.student_id=a.student_id
           WHERE a.run_id=?
        ),
        lr AS (
          SELECT *, ROW_NUMBER() OVER (
            PARTITION BY school_id, batch
            ORDER BY log_id DESC, seq_no DESC, student_id DESC) rn
            FROM ar
        ),
        mr AS (
          SELECT *, ROW_NUMBER() OVER (
            PARTITION BY school_id, batch
            ORDER BY total_score ASC, seq_no DESC, log_id DESC, student_id DESC) rn
            FROM ar
        ),
        g AS (
          SELECT school_id, batch, MIN(total_score) AS min_score
            FROM ar GROUP BY school_id, batch
        )
        SELECT p.year, p.ver, p.school_id, s.school_name, p.batch,
               COUNT(*) AS plan_cnt,
               SUM(p.eff_quota) AS eff_quota,
               SUM(p.admitted) AS admitted,
               SUM(p.remain) AS remain,
               SUM(p.transfer_in) AS transfer_in,
               SUM(p.transfer_out) AS transfer_out,
               COALESCE(MAX(g.min_score), '无') AS min_score,
               COALESCE(MAX(mr.tie_no), '无') AS min_score_tie_no,
               COALESCE(MAX(lr.student_id), '无') AS last_student_id,
               COALESCE(MAX(lr.student_name), '无') AS last_student,
               COALESCE(MAX(lr.total_score), '无') AS last_score,
               COALESCE(MAX(lr.vol_no), '无') AS last_vol_no,
               COALESCE(MAX(lr.tie_no), '无') AS last_tie_no,
               COALESCE(MAX(lr.tie_no), '无') AS last_student_tie_no,
               COALESCE(MAX(lr.grad_no), '无') AS last_grad_no,
               COALESCE(MAX(lr.seq_no), '无') AS last_seq_no,
               ROUND(SUM(p.admitted) * 1.0 / NULLIF(SUM(p.eff_quota), 0), 4) AS rate
          FROM p JOIN school s ON s.school_id=p.school_id
          LEFT JOIN g ON g.school_id=p.school_id AND g.batch=p.batch
          LEFT JOIN lr ON lr.school_id=p.school_id AND lr.batch=p.batch AND lr.rn=1
          LEFT JOIN mr ON mr.school_id=p.school_id AND mr.batch=p.batch AND mr.rn=1
         GROUP BY p.year, p.ver, p.school_id, p.batch
         ORDER BY p.batch, p.school_id
    """
    rows = dicts(con.execute(sql, (run_id, run_id, run_id, run_id, run_id)))
    for r in rows:
        r["last_total_score"] = r["last_score"]
        r["actual_remain"] = r["remain"]
        r["last_plan_cnt"] = r.get("last_plan_cnt")
    return rows


def overview(con, run_id: int) -> dict:
    rv = _run_version(con, run_id)
    if rv is None:
        return {
            "plans": 0, "init_quota": 0, "transfer_in": 0, "transfer_out": 0,
            "eff_quota": 0, "net_eff_quota": 0, "admitted": 0, "remain": 0,
            "booked_remain": 0, "actual_remain": 0, "rate": 0, "plan_rate": 0,
            "actual_rate": 0, "students": 0, "unadmitted": 0, "admit_rate": 0,
            "student_rate": 0,
        }
    year, ver = rv
    p = first(con.execute(
        "SELECT COUNT(*) AS plans, IFNULL(SUM(init_quota),0) AS init FROM plan"
        " WHERE year=? AND ver=? AND status=1", (year, ver)))
    tr = first(con.execute(
        "SELECT IFNULL(SUM(amount),0) AS n, COUNT(*) AS cnt FROM transfer_log WHERE run_id=?",
        (run_id,)))
    # 每条结转流水从原计划转出等额、转入目标计划：全校/全系统总额守恒。
    transfer_out = tr["n"] or 0
    transfer_in = tr["n"] or 0
    admitted = first(con.execute(
        "SELECT COUNT(*) AS n FROM admission a"
        " JOIN plan p ON p.plan_id=a.plan_id AND p.status=1"
        "  AND p.year=? AND p.ver=?"
        " WHERE a.run_id=?", (year, ver, run_id)))["n"]
    students = first(con.execute(
        "SELECT COUNT(*) AS n FROM student WHERE year=? AND ver=? AND status=1",
        (year, ver)))["n"]
    unadm = first(con.execute(
        "SELECT COUNT(*) AS n FROM student s WHERE s.year=? AND s.ver=? AND s.status=1"
        " AND NOT EXISTS"
        " (SELECT 1 FROM admission a JOIN plan p ON p.plan_id=a.plan_id AND p.status=1"
        "   AND p.year=? AND p.ver=?"
        "  WHERE a.run_id=? AND a.student_id=s.student_id)",
        (year, ver, year, ver, run_id)))["n"]
    init = p["init"] or 0
    eff = init - transfer_out + transfer_in  # 净有效招生计划
    remain = eff - admitted
    rate = round(admitted / eff, 4) if eff > 0 else 0
    # 净有效口径下 transfer_in == transfer_out，eff == init；仍按同一分母显式计算，
    # 保证异常数据下 rate / plan_rate / actual_rate 三字段仍严格同值（说明书验收口径）。
    actual_rate = round(admitted / eff, 4) if eff > 0 else 0
    admit_rate = round(admitted / students, 4) if students > 0 else 0
    return {
        "plans": p["plans"] or 0,
        "init_quota": init,
        "transfer_in": transfer_in,
        "transfer_out": transfer_out,
        "eff_quota": eff,
        "net_eff_quota": eff,
        "admitted": admitted,
        "remain": remain,
        # 兼容旧字段名：统一指向净有效口径，不再保留“含未扣转出”的账面余额
        "booked_remain": remain,
        "actual_remain": remain,
        "rate": rate,
        "plan_rate": rate,
        "actual_rate": actual_rate,
        "students": students,
        "unadmitted": unadm,
        "admit_rate": admit_rate,
        "student_rate": admit_rate,
    }


def score_buckets(con, run_id: int, bucket: int = 10) -> list[dict]:
    rv = _run_version(con, run_id)
    if rv is None:
        return []
    year, ver = rv
    adm = {r["b"]: r["n"] for r in dicts(con.execute(
        f"SELECT (a.total_score/{bucket})*{bucket} AS b, COUNT(*) AS n"
        " FROM admission a JOIN plan p ON p.plan_id=a.plan_id AND p.status=1"
        " WHERE a.run_id=? GROUP BY b", (run_id,)))}
    una = {r["b"]: r["n"] for r in dicts(con.execute(
        f"SELECT (s.total_score/{bucket})*{bucket} AS b, COUNT(*) AS n FROM student s"
        " WHERE s.year=? AND s.ver=? AND s.status=1 AND NOT EXISTS"
        " (SELECT 1 FROM admission a JOIN plan p ON p.plan_id=a.plan_id AND p.status=1"
        "  WHERE a.run_id=? AND a.student_id=s.student_id)"
        " GROUP BY b", (year, ver, run_id)))}
    out = []
    for b in sorted(set(adm) | set(una)):
        out.append({"bucket": b, "admitted": adm.get(b, 0), "unadmitted": una.get(b, 0)})
    return out


def gradient_buckets(con, run_id: int, base_l: int, base_g1: int, step: int, k: int) -> list[dict]:
    """按梯度区间统计录取/未录取人数（与 engine.candidate.grad_bounds 同口径）。"""
    rv = _run_version(con, run_id)
    if rv is None:
        return []
    year, ver = rv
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
            f" JOIN plan p ON p.plan_id=a.plan_id AND p.status=1"
            f" WHERE a.run_id=? AND s.year=? AND s.ver=? AND {where}",
            (run_id, year, ver, *args)))["n"]
        una = first(con.execute(
            f"SELECT COUNT(*) AS n FROM student s"
            f" WHERE s.year=? AND s.ver=? AND s.status=1 AND {where}"
            " AND NOT EXISTS (SELECT 1 FROM admission a JOIN plan p ON p.plan_id=a.plan_id"
            "  AND p.status=1 WHERE a.run_id=? AND a.student_id=s.student_id)",
            (year, ver, *args, run_id)))["n"]
        out.append({"grad_no": g, "label": label, "low": lo, "high": hi,
                    "admitted": adm, "unadmitted": una})
    return out


def _last_for_plan(con, run_id: int, plan_id: int) -> dict:
    row = first(con.execute(
        "SELECT a.student_id, s.name AS student_name, a.total_score, a.vol_no, a.tie_no,"
        " a.grad_no, a.seq_no"
        " FROM admission a JOIN student s ON s.student_id=a.student_id"
        " JOIN plan p ON p.plan_id=a.plan_id AND p.status=1"
        " WHERE a.run_id=? AND a.plan_id=?"
        " ORDER BY IFNULL((SELECT MAX(l.log_id) FROM bid_log l WHERE l.run_id=a.run_id"
        "   AND l.plan_id=a.plan_id AND l.student_id=a.student_id AND l.action='ADMIT'),0) DESC,"
        " a.seq_no DESC, a.student_id DESC LIMIT 1", (run_id, plan_id)))
    return row or {}


def _min_for_plan(con, run_id: int, plan_id: int) -> dict:
    row = first(con.execute(
        "SELECT a.student_id, a.total_score, a.tie_no"
        " FROM admission a JOIN plan p ON p.plan_id=a.plan_id AND p.status=1"
        " WHERE a.run_id=? AND a.plan_id=?"
        " ORDER BY a.total_score ASC, a.seq_no DESC,"
        "   IFNULL((SELECT MAX(l.log_id) FROM bid_log l WHERE l.run_id=a.run_id"
        "     AND l.plan_id=a.plan_id AND l.student_id=a.student_id AND l.action='ADMIT'),0) DESC,"
        "   a.student_id DESC LIMIT 1", (run_id, plan_id)))
    return row or {}


def _min_for_school_batch(con, run_id: int, school_id: str, batch: int) -> dict:
    row = first(con.execute(
        "SELECT a.student_id, a.total_score, a.tie_no"
        " FROM admission a JOIN plan p ON p.plan_id=a.plan_id AND p.status=1"
        " WHERE a.run_id=? AND p.school_id=? AND p.batch=?"
        " ORDER BY a.total_score ASC, a.seq_no DESC,"
        "   IFNULL((SELECT MAX(l.log_id) FROM bid_log l WHERE l.run_id=a.run_id"
        "     AND l.plan_id=a.plan_id AND l.student_id=a.student_id AND l.action='ADMIT'),0) DESC,"
        "   a.student_id DESC LIMIT 1", (run_id, school_id, batch)))
    return row or {}


def _last_for_school_batch(con, run_id: int, school_id: str, batch: int) -> dict:
    row = first(con.execute(
        "SELECT a.student_id, s.name AS student_name, a.total_score, a.vol_no, a.tie_no,"
        " a.grad_no, a.seq_no"
        " FROM admission a JOIN plan p ON p.plan_id=a.plan_id AND p.status=1"
        " JOIN student s ON s.student_id=a.student_id"
        " WHERE a.run_id=? AND p.school_id=? AND p.batch=?"
        " ORDER BY IFNULL((SELECT MAX(l.log_id) FROM bid_log l WHERE l.run_id=a.run_id"
        "   AND l.plan_id=a.plan_id AND l.student_id=a.student_id AND l.action='ADMIT'),0) DESC,"
        " a.seq_no DESC, a.student_id DESC LIMIT 1",
        (run_id, school_id, batch)))
    return row or {}


def inversion(con, run_id: int) -> list[dict]:
    rows = dicts(con.execute(
        "SELECT b2.school_id, s.school_name, b2.junior_id, j.school_name AS junior_name,"
        " b2.plan_id, b2.quota, b2.min2, b3.min3, b2.min2 - b3.min3 AS diff,"
        " b2.min2 AS b2_min_score, b3.min3 AS b3_min_score,"
        " b2.min2 - b3.min3 AS gap"
        " FROM (SELECT p.school_id, p.junior_id, p.plan_id,"
        "              p.init_quota + IFNULL(t.amt,0) - IFNULL(o.amt,0) AS quota,"
        "              MIN(a.total_score) AS min2"
        "         FROM admission a JOIN plan p ON p.plan_id=a.plan_id"
        "         LEFT JOIN (SELECT to_plan_id, SUM(amount) amt FROM transfer_log"
        "                     WHERE run_id=? GROUP BY to_plan_id) t ON t.to_plan_id=p.plan_id"
        "         LEFT JOIN (SELECT from_plan_id, SUM(amount) amt FROM transfer_log"
        "                     WHERE run_id=? GROUP BY from_plan_id) o ON o.from_plan_id=p.plan_id"
        "        WHERE a.run_id=? AND a.batch=2 AND p.batch=2 AND p.status=1"
        "        GROUP BY p.school_id, p.junior_id, p.plan_id) b2"
        " JOIN (SELECT p.school_id, MIN(a.total_score) AS min3"
        "         FROM admission a JOIN plan p ON p.plan_id=a.plan_id"
        "        WHERE a.run_id=? AND a.batch=3 AND p.batch=3 AND p.status=1"
        "        GROUP BY p.school_id) b3"
        "   ON b3.school_id=b2.school_id"
        " JOIN school s ON s.school_id=b2.school_id"
        " JOIN school j ON j.school_id=b2.junior_id"
        " WHERE b2.min2 > b3.min3"
        " ORDER BY diff DESC, b2.school_id, b2.junior_id",
        (run_id, run_id, run_id, run_id)))
    for r in rows:
        b2 = _last_for_plan(con, run_id, r["plan_id"])
        b3 = _last_for_school_batch(con, run_id, r["school_id"], 3)
        b2_min = _min_for_plan(con, run_id, r["plan_id"])
        b3_min = _min_for_school_batch(con, run_id, r["school_id"], 3)
        r.update({
            "b2_min_score_tie_no": b2_min.get("tie_no", NO_VALUE),
            "b3_min_score_tie_no": b3_min.get("tie_no", NO_VALUE),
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
    rv = _run_version(con, run_id)
    if rv is None:
        return []
    year, ver = rv
    return dicts(con.execute(
        "SELECT s.student_id, s.name AS student_name, s.junior_id, s.total_score, s.tie_no"
        " FROM student s WHERE s.year=? AND s.ver=? AND s.status=1"
        " AND NOT EXISTS (SELECT 1 FROM admission a JOIN plan p ON p.plan_id=a.plan_id"
        "   AND p.status=1 AND p.year=? AND p.ver=?"
        "   WHERE a.run_id=? AND a.student_id=s.student_id)"
        " ORDER BY s.student_id", (year, ver, year, ver, run_id)))