# -*- coding: utf-8 -*-
"""基础数据仓储：学校、计划、考生、资格、志愿。

所有 SQL 只出现在本层与 runs/stats；上层 service 不拼 SQL。
"""
from __future__ import annotations

import sqlite3

from ..core.errors import AppError
from .base import dicts, first, like, page_args, page_result

SCHOOL_COLS = ("school_id, school_name, school_type, district, recv_batch,"
               " zz_flag, total_quota, status")


def list_schools(con: sqlite3.Connection, *, school_type=None, keyword=None,
                 page=None, size=None, status=1, include_disabled: bool = False) -> dict:
    p, s = page_args(page, size)
    where = "WHERE (? = '' OR school_type = ?) AND (school_name LIKE ? ESCAPE '\\' OR school_id LIKE ? ESCAPE '\\')"
    args: list = [school_type or "", school_type or "", like(keyword), like(keyword)]
    if not include_disabled and str(status).lower() not in ("all", "any", "*"):
        raw = str(status).strip().lower()
        mapping = {"1": 1, "enabled": 1, "active": 1, "0": 0, "disabled": 0, "inactive": 0}
        if raw not in mapping:
            raise AppError("E-VAL-001", f"学校状态筛选值非法：{status}", 400)
        where += " AND status=?"
        args.append(mapping[raw])
    total = con.execute(f"SELECT COUNT(*) FROM school {where}", args).fetchone()[0]
    items = dicts(con.execute(
        f"SELECT {SCHOOL_COLS},"
        " (SELECT COUNT(*) FROM plan p WHERE p.school_id = school.school_id AND p.status=1) AS plan_cnt"
        f" FROM school {where} ORDER BY school_type, school_id LIMIT ? OFFSET ?",
        (*args, s, (p - 1) * s)))
    return page_result(items, total, p, s)


def get_school(con, school_id: str):
    row = first(con.execute(f"SELECT {SCHOOL_COLS} FROM school WHERE school_id=?", (school_id,)))
    if row is None:
        raise AppError("E-NOT-FOUND", f"学校 {school_id} 不存在", 404)
    return row


def create_school(con, data: dict) -> dict:
    try:
        con.execute(
            f"INSERT INTO school ({SCHOOL_COLS}) VALUES (?,?,?,?,?,?,?,?)",
            (data["school_id"], data["school_name"], data["school_type"], data.get("district"),
             data.get("recv_batch"), data.get("zz_flag", 0), data.get("total_quota"), 1))
    except sqlite3.IntegrityError:
        raise AppError("E-CONFLICT", "学校编号已存在或数据不满足约束", 409,
                       {"school_id": data["school_id"]})
    return get_school(con, data["school_id"])


def update_school(con, school_id: str, data: dict) -> dict:
    get_school(con, school_id)
    fields = ["school_name", "district", "recv_batch", "zz_flag", "total_quota", "status"]
    sets, args = [], []
    for f in fields:
        if f in data and data[f] is not None:
            sets.append(f"{f}=?")
            args.append(data[f])
    if not sets:
        return get_school(con, school_id)
    args.append(school_id)
    try:
        con.execute(f"UPDATE school SET {', '.join(sets)} WHERE school_id=?", args)
    except sqlite3.IntegrityError:
        raise AppError("E-CONFLICT", "学校更新不满足数据约束", 409)
    return get_school(con, school_id)


def soft_delete_school(con, school_id: str) -> dict:
    get_school(con, school_id)
    con.execute("UPDATE school SET status=0 WHERE school_id=?", (school_id,))
    return get_school(con, school_id)


def list_plans(con, *, year: int, ver: int, school_id=None, batch=None) -> list[dict]:
    where = ["p.year=?", "p.ver=?"]
    args: list = [year, ver]
    if school_id:
        where.append("p.school_id=?")
        args.append(school_id)
    if batch:
        where.append("p.batch=?")
        args.append(batch)
    sql = f"""
        SELECT q.plan_id, q.year, q.ver, q.school_id, s.school_name, q.batch, q.category,
               q.junior_id, j.school_name AS junior_name, p.parent_id, p.init_quota,
               p.ctrl_line, p.status, q.transfer_in, q.transfer_out,
               q.eff_quota, q.admitted, q.remain,
               q.remain AS actual_remain, q.rate
          FROM v_plan_quota q
          JOIN plan p ON p.plan_id = q.plan_id
          JOIN school s ON s.school_id = q.school_id
          LEFT JOIN school j ON j.school_id = q.junior_id
         WHERE {' AND '.join(where)}
         ORDER BY q.batch, q.school_id, q.plan_id
    """
    return dicts(con.execute(sql, args))


def get_plan(con, plan_id: int, *, run=None) -> dict:
    row = first(con.execute(
        "SELECT q.plan_id, q.year, q.ver, q.school_id, s.school_name, q.batch, q.category,"
        " q.junior_id, j.school_name AS junior_name, p.ctrl_line, p.init_quota,"
        " p.parent_id, p.status, q.transfer_in, q.transfer_out, q.eff_quota, q.admitted,"
        " q.remain, q.remain AS actual_remain, q.rate"
        " FROM v_plan_quota q JOIN plan p ON p.plan_id=q.plan_id"
        " JOIN school s ON s.school_id=q.school_id LEFT JOIN school j ON j.school_id=q.junior_id"
        " WHERE q.plan_id=?", (plan_id,)))
    if row is None or (run and (row["year"], row["ver"]) != (run["year"], run["ver"])):
        raise AppError("E-NOT-FOUND", f"计划 {plan_id} 不存在", 404)
    return row


def list_students(con, *, year: int, ver: int, junior_id=None, keyword=None,
                  page=None, size=None) -> dict:
    p, s = page_args(page, size)
    where = ("WHERE s.year=? AND s.ver=? AND (?='' OR s.junior_id=?)"
             " AND (s.name LIKE ? ESCAPE '\\' OR s.student_id LIKE ? ESCAPE '\\')")
    args = (year, ver, junior_id or "", junior_id or "", like(keyword), like(keyword))
    total = con.execute(f"SELECT COUNT(*) FROM student s {where}", args).fetchone()[0]
    items = dicts(con.execute(
        "SELECT s.student_id, s.name, s.junior_id, j.school_name AS junior_name,"
        " s.total_score, s.tie_no, s.status,"
        " (SELECT a.plan_id FROM admission a WHERE a.student_id=s.student_id"
        "   ORDER BY a.run_id DESC LIMIT 1) AS last_plan_id"
        f" FROM student s JOIN school j ON j.school_id=s.junior_id {where}"
        " ORDER BY s.total_score DESC, s.tie_no ASC, s.student_id ASC LIMIT ? OFFSET ?",
        (*args, s, (p - 1) * s)))
    return page_result(items, total, p, s)


def get_student(con, student_id: str, *, run=None):
    row = first(con.execute(
        "SELECT s.student_id, s.name, s.junior_id, j.school_name AS junior_name,"
        " s.total_score, s.tie_no, s.year, s.ver, s.status"
        " FROM student s JOIN school j ON j.school_id=s.junior_id WHERE s.student_id=?",
        (student_id,)))
    if row is None or (run and (row["year"], row["ver"]) != (run["year"], run["ver"])):
        raise AppError("E-NOT-FOUND", f"考生 {student_id} 不存在", 404)
    return row


def list_qualifications(con, *, year: int, ver: int, school_id=None) -> list[dict]:
    where = ["s.year=?", "s.ver=?"]
    args: list = [year, ver]
    if school_id:
        where.append("z.school_id=?")
        args.append(school_id)
    return dicts(con.execute(
        "SELECT z.student_id, s.name AS student_name, s.total_score, s.junior_id,"
        " z.school_id, sc.school_name, z.qual_status, z.rank_no, z.score_snapshot"
        " FROM zz_qualification z JOIN student s ON s.student_id=z.student_id"
        " JOIN school sc ON sc.school_id=z.school_id"
        f" WHERE {' AND '.join(where)} ORDER BY z.school_id, z.rank_no", args))


def list_volunteers(con, student_id: str) -> list[dict]:
    return dicts(con.execute(
        "SELECT v.student_id, v.batch, v.vol_no, v.school_id, sc.school_name,"
        " v.valid_flag, v.invalid_reason FROM volunteer v"
        " JOIN school sc ON sc.school_id=v.school_id"
        " WHERE v.student_id=? ORDER BY v.batch, v.vol_no", (student_id,)))


def list_versions(con) -> list[dict]:
    return dicts(con.execute(
        "SELECT year, ver, base_l, base_g1, grad_step, grad_cnt, ctrl_b1, ctrl_b2,"
        " ctrl_b3, ctrl_b4, zz_rate, p2_rate, seed, scale_cfg, data_hash,"
        " status, remark, created_at, published_at"
        " FROM sys_version ORDER BY year DESC, ver DESC"))


def score_counts(con, year: int, ver: int):
    """按分数从高到低统计人数，复用考生表的年度、版本、分数索引。"""
    return con.execute(
        "SELECT total_score, COUNT(*) FROM student WHERE year=? AND ver=? AND status=1"
        " GROUP BY total_score ORDER BY total_score DESC", (year, ver)).fetchall()


def get_version(con, year: int, ver: int) -> dict:
    row = first(con.execute("SELECT * FROM sys_version WHERE year=? AND ver=?", (year, ver)))
    if row is None:
        raise AppError("E-NOT-FOUND", f"数据版本 {year}-V{ver} 不存在", 404)
    return row


# ---------------------------------------------------------------- 计划逐行维护
def get_plan_raw(con, plan_id: int) -> dict:
    row = first(con.execute(
        "SELECT plan_id, year, ver, school_id, batch, category, junior_id,"
        " init_quota, ctrl_line, parent_id, status FROM plan WHERE plan_id=?", (plan_id,)))
    if row is None:
        raise AppError("E-NOT-FOUND", f"计划 {plan_id} 不存在", 404)
    return row


def create_plan(con, data: dict) -> dict:
    try:
        cur = con.execute(
            "INSERT INTO plan (year, ver, school_id, batch, category, junior_id,"
            " init_quota, ctrl_line, parent_id, status) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (data["year"], data["ver"], data["school_id"], data["batch"], data["category"],
             data.get("junior_id"), data["init_quota"], data["ctrl_line"],
             data.get("parent_id"), data.get("status", 1)))
    except sqlite3.IntegrityError:
        raise AppError("E-CONFLICT", "计划数据冲突或重复", 409)
    return get_plan_raw(con, cur.lastrowid)


def update_plan(con, plan_id: int, data: dict) -> dict:
    get_plan_raw(con, plan_id)
    fields = ["init_quota", "ctrl_line", "status", "junior_id"]
    sets, args = [], []
    for f in fields:
        if f in data:
            sets.append(f"{f}=?")
            args.append(data[f])
    if not sets:
        return get_plan_raw(con, plan_id)
    args.append(plan_id)
    try:
        con.execute(f"UPDATE plan SET {', '.join(sets)} WHERE plan_id=?", args)
    except sqlite3.IntegrityError:
        raise AppError("E-CONFLICT", "计划更新不满足数据约束", 409)
    return get_plan_raw(con, plan_id)


def delete_plan(con, plan_id: int) -> dict:
    get_plan_raw(con, plan_id)
    con.execute("DELETE FROM plan WHERE plan_id=?", (plan_id,))
    return {"plan_id": plan_id, "deleted": True, "action": "deleted"}


def plan_reference_count(con, plan_id: int) -> int:
    n = 0
    for table, col in (("admission", "plan_id"), ("bid_log", "plan_id"),
                       ("transfer_log", "from_plan_id"), ("transfer_log", "to_plan_id")):
        n += con.execute(f"SELECT COUNT(*) FROM {table} WHERE {col}=?", (plan_id,)).fetchone()[0]
    return n


# ---------------------------------------------------------------- 考生维护
def create_student(con, data: dict) -> dict:
    try:
        con.execute(
            "INSERT INTO student (student_id, name, junior_id, total_score, tie_no,"
            " year, ver, status) VALUES (?,?,?,?,?,?,?,?)",
            (data["student_id"], data["name"], data["junior_id"], data["total_score"],
             data["tie_no"], data["year"], data["ver"], data.get("status", 1)))
    except sqlite3.IntegrityError:
        raise AppError("E-CONFLICT", "考生编号已存在或数据不满足约束", 409,
                       {"student_id": data.get("student_id")})
    return get_student(con, data["student_id"])


def update_student(con, student_id: str, data: dict) -> dict:
    get_student(con, student_id)
    fields = ["name", "junior_id", "total_score", "tie_no", "status"]
    sets, args = [], []
    for f in fields:
        if f in data and data[f] is not None:
            sets.append(f"{f}=?")
            args.append(data[f])
    if not sets:
        return get_student(con, student_id)
    args.append(student_id)
    try:
        con.execute(f"UPDATE student SET {', '.join(sets)} WHERE student_id=?", args)
    except sqlite3.IntegrityError:
        raise AppError("E-CONFLICT", "考生更新不满足数据约束", 409)
    return get_student(con, student_id)


def delete_student(con, student_id: str) -> dict:
    get_student(con, student_id)
    ref = con.execute("SELECT COUNT(*) FROM admission WHERE student_id=?",
                      (student_id,)).fetchone()[0]
    if ref:
        raise AppError("E-CONFLICT", "该考生已有历史运行录取记录，不能删除", 409)
    try:
        con.execute("DELETE FROM volunteer WHERE student_id=?", (student_id,))
        con.execute("DELETE FROM zz_qualification WHERE student_id=?", (student_id,))
        con.execute("DELETE FROM student WHERE student_id=?", (student_id,))
    except sqlite3.IntegrityError:
        raise AppError("E-CONFLICT", "考生存在关联数据，无法删除", 409)
    return {"student_id": student_id, "deleted": True}


# ---------------------------------------------------------------- 自招资格维护
def get_qualification(con, student_id: str, school_id: str) -> dict:
    row = first(con.execute(
        "SELECT student_id, school_id, qual_status, rank_no, score_snapshot"
        " FROM zz_qualification WHERE student_id=? AND school_id=?", (student_id, school_id)))
    if row is None:
        raise AppError("E-NOT-FOUND", f"自招资格 {student_id}@{school_id} 不存在", 404)
    return row


def create_qualification(con, data: dict) -> dict:
    try:
        con.execute(
            "INSERT INTO zz_qualification (student_id, school_id, qual_status, rank_no, score_snapshot)"
            " VALUES (?,?,?,?,?)",
            (data["student_id"], data["school_id"], data.get("qual_status", 1),
             data["rank_no"], data.get("score_snapshot")))
    except sqlite3.IntegrityError:
        raise AppError("E-CONFLICT", "自招资格已存在或数据不满足约束", 409)
    return get_qualification(con, data["student_id"], data["school_id"])


def update_qualification(con, student_id: str, school_id: str, data: dict) -> dict:
    get_qualification(con, student_id, school_id)
    fields = ["qual_status", "rank_no", "score_snapshot"]
    sets, args = [], []
    for f in fields:
        if f in data and data[f] is not None:
            sets.append(f"{f}=?")
            args.append(data[f])
    if not sets:
        return get_qualification(con, student_id, school_id)
    args.extend([student_id, school_id])
    try:
        con.execute(f"UPDATE zz_qualification SET {', '.join(sets)}"
                    " WHERE student_id=? AND school_id=?", args)
    except sqlite3.IntegrityError:
        raise AppError("E-CONFLICT", "自招资格更新不满足数据约束", 409)
    return get_qualification(con, student_id, school_id)


def delete_qualification(con, student_id: str, school_id: str) -> dict:
    get_qualification(con, student_id, school_id)
    con.execute("DELETE FROM zz_qualification WHERE student_id=? AND school_id=?",
                (student_id, school_id))
    return {"student_id": student_id, "school_id": school_id, "deleted": True}


# ---------------------------------------------------------------- 志愿维护
def get_volunteer(con, student_id: str, batch: int, vol_no: int) -> dict:
    row = first(con.execute(
        "SELECT student_id, batch, vol_no, school_id, valid_flag, invalid_reason"
        " FROM volunteer WHERE student_id=? AND batch=? AND vol_no=?",
        (student_id, batch, vol_no)))
    if row is None:
        raise AppError("E-NOT-FOUND", f"志愿 {student_id} 第{batch}批第{vol_no}志愿不存在", 404)
    return row


def create_volunteer(con, data: dict) -> dict:
    try:
        con.execute(
            "INSERT INTO volunteer (student_id, batch, vol_no, school_id, valid_flag, invalid_reason)"
            " VALUES (?,?,?,?,?,?)",
            (data["student_id"], data["batch"], data["vol_no"], data["school_id"],
             data.get("valid_flag", 1), data.get("invalid_reason")))
    except sqlite3.IntegrityError:
        raise AppError("E-CONFLICT", "志愿数据冲突或重复", 409)
    return get_volunteer(con, data["student_id"], data["batch"], data["vol_no"])


def update_volunteer(con, student_id: str, batch: int, vol_no: int, data: dict) -> dict:
    get_volunteer(con, student_id, batch, vol_no)
    fields = ["school_id", "valid_flag", "invalid_reason"]
    sets, args = [], []
    for f in fields:
        # invalid_reason 允许显式写回 NULL（例如由无子计划的 N-05 改为有子计划的有效志愿）
        if f in data and (data[f] is not None or f == "invalid_reason"):
            sets.append(f"{f}=?")
            args.append(data[f])
    if not sets:
        return get_volunteer(con, student_id, batch, vol_no)
    args.extend([student_id, batch, vol_no])
    try:
        con.execute(f"UPDATE volunteer SET {', '.join(sets)}"
                    " WHERE student_id=? AND batch=? AND vol_no=?", args)
    except sqlite3.IntegrityError:
        raise AppError("E-CONFLICT", "志愿更新不满足数据约束", 409)
    return get_volunteer(con, student_id, batch, vol_no)


def delete_volunteer(con, student_id: str, batch: int, vol_no: int) -> dict:
    get_volunteer(con, student_id, batch, vol_no)
    con.execute("DELETE FROM volunteer WHERE student_id=? AND batch=? AND vol_no=?",
                (student_id, batch, vol_no))
    # 删除后把同批后续志愿序号依次前移，保持“从 1 连续”的约束
    rows = con.execute(
        "SELECT vol_no FROM volunteer WHERE student_id=? AND batch=? ORDER BY vol_no",
        (student_id, batch)).fetchall()
    for idx, r in enumerate(rows, 1):
        if r[0] != idx:
            con.execute("UPDATE volunteer SET vol_no=? WHERE student_id=? AND batch=? AND vol_no=?",
                        (idx, student_id, batch, r[0]))
    return {"student_id": student_id, "batch": batch, "vol_no": vol_no, "deleted": True}


def update_version(con, year: int, ver: int, data: dict) -> dict:
    sets, args = [], []
    for f in ("base_l", "base_g1", "grad_step", "grad_cnt", "ctrl_b1", "ctrl_b2",
              "ctrl_b3", "ctrl_b4", "zz_rate", "p2_rate", "status", "remark"):
        if f in data and data[f] is not None:
            sets.append(f"{f}=?")
            args.append(data[f])
    if not sets:
        return get_version(con, year, ver)
    args.extend([year, ver])
    try:
        con.execute(f"UPDATE sys_version SET {', '.join(sets)} WHERE year=? AND ver=?", args)
    except sqlite3.IntegrityError:
        raise AppError("E-CONFLICT", "版本参数更新不满足数据约束", 409)
    return get_version(con, year, ver)


def create_version(con, data: dict) -> dict:
    try:
        con.execute(
            "INSERT INTO sys_version (year, ver, base_l, base_g1, grad_step, grad_cnt,"
            " ctrl_b1, ctrl_b2, ctrl_b3, ctrl_b4, zz_rate, p2_rate, seed, scale_cfg, status, remark)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (data["year"], data["ver"], data["base_l"], data["base_g1"], data["grad_step"],
             data["grad_cnt"], data["ctrl_b1"], data["ctrl_b2"], data["ctrl_b3"], data["ctrl_b4"],
             data.get("zz_rate", 10), data.get("p2_rate", 50), data.get("seed"),
             data.get("scale_cfg"), data.get("status", 1), data.get("remark")))
    except sqlite3.IntegrityError:
        raise AppError("E-CONFLICT", "版本数据冲突或重复", 409)
    return get_version(con, data["year"], data["ver"])