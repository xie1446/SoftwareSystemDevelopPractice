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
                 page=None, size=None) -> dict:
    p, s = page_args(page, size)
    where = "WHERE (? = '' OR school_type = ?) AND (school_name LIKE ? ESCAPE '\\' OR school_id LIKE ? ESCAPE '\\')"
    args = (school_type or "", school_type or "", like(keyword), like(keyword))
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
    except sqlite3.IntegrityError as e:
        raise AppError("E-CONFLICT", f"学校写入冲突：{e}", 409, {"school_id": data["school_id"]})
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
    except sqlite3.IntegrityError as e:
        raise AppError("E-CONFLICT", f"学校更新违反约束：{e}", 409)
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
               p.ctrl_line, p.status, q.transfer_in, IFNULL(tout.amt, 0) AS transfer_out,
               q.eff_quota, q.admitted, q.remain,
               q.remain - IFNULL(tout.amt, 0) AS actual_remain, q.rate
          FROM v_plan_quota q
          JOIN plan p ON p.plan_id = q.plan_id
          JOIN school s ON s.school_id = q.school_id
          LEFT JOIN school j ON j.school_id = q.junior_id
          LEFT JOIN (SELECT from_plan_id, SUM(amount) AS amt FROM transfer_log GROUP BY from_plan_id) tout
                 ON tout.from_plan_id = q.plan_id
         WHERE {' AND '.join(where)}
         ORDER BY q.batch, q.school_id, q.plan_id
    """
    return dicts(con.execute(sql, args))


def get_plan(con, plan_id: int) -> dict:
    row = first(con.execute(
        "SELECT q.*, s.school_name, j.school_name AS junior_name, p.ctrl_line, p.init_quota,"
        " p.parent_id, p.status, IFNULL(tout.amt, 0) AS transfer_out,"
        " q.remain - IFNULL(tout.amt, 0) AS actual_remain"
        " FROM v_plan_quota q JOIN plan p ON p.plan_id=q.plan_id"
        " JOIN school s ON s.school_id=q.school_id LEFT JOIN school j ON j.school_id=q.junior_id"
        " LEFT JOIN (SELECT from_plan_id, SUM(amount) AS amt FROM transfer_log GROUP BY from_plan_id) tout"
        "   ON tout.from_plan_id=q.plan_id"
        " WHERE q.plan_id=?", (plan_id,)))
    if row is None:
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


def get_student(con, student_id: str):
    row = first(con.execute(
        "SELECT s.student_id, s.name, s.junior_id, j.school_name AS junior_name,"
        " s.total_score, s.tie_no, s.year, s.ver, s.status"
        " FROM student s JOIN school j ON j.school_id=s.junior_id WHERE s.student_id=?",
        (student_id,)))
    if row is None:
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
        " ctrl_b3, ctrl_b4, zz_rate, p2_rate, seed, status, remark, created_at, published_at"
        " FROM sys_version ORDER BY year DESC, ver DESC"))


def get_version(con, year: int, ver: int) -> dict:
    row = first(con.execute("SELECT * FROM sys_version WHERE year=? AND ver=?", (year, ver)))
    if row is None:
        raise AppError("E-NOT-FOUND", f"数据版本 {year}-V{ver} 不存在", 404)
    return row