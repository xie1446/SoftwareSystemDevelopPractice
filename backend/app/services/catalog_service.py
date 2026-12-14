# -*- coding: utf-8 -*-
"""基础数据服务：学校维护、计划切分与生成。"""
from __future__ import annotations

import sqlite3

from ..core.db import tx
from ..core.errors import AppError
from ..repositories import catalog as repo
from ..repositories.base import dicts, first


def create_school(con, data: dict) -> dict:
    with tx(con):
        return repo.create_school(con, data)


def update_school(con, school_id: str, data: dict) -> dict:
    with tx(con):
        return repo.update_school(con, school_id, data)


def delete_school(con, school_id: str) -> dict:
    with tx(con):
        return repo.soft_delete_school(con, school_id)


def _split(total: int, zz_flag: int, recv_batch: int | None) -> dict:
    """R-PL-02/03/04：10%、50% 向下取整；第四批不切分；三批合计必须等于总计划。"""
    if total < 0:
        raise AppError("E-VAL-001", "总计划不能为负")
    if recv_batch == 4:
        return {"zz": 0, "mb": 0, "tk": total, "total": total}
    if recv_batch != 3:
        raise AppError("E-VAL-001", "高中的统招接收批次必须是 3 或 4")
    zz = total // 10 if zz_flag else 0
    mb = total // 2
    tk = total - zz - mb
    if tk < 0 or mb < 0 or zz < 0:
        raise AppError("E-VAL-001", "切分结果为负，拒绝生成")
    if zz + mb + tk != total:
        raise AppError("E-VAL-001", "切分合计不等于总计划，拒绝生成")
    return {"zz": zz, "mb": mb, "tk": tk, "total": total}


def _distribute(amount: int, juniors: list[str]) -> list[dict]:
    if amount <= 0:
        return []
    if not juniors:
        raise AppError("E-VAL-001", "名额分配数为正，但没有任何初中可分配")
    n = len(juniors)
    base, rem = divmod(amount, n)
    return [{"junior_id": j, "quota": base + (1 if i < rem else 0)}
            for i, j in enumerate(juniors)]


def junior_list(con) -> list[dict]:
    return dicts(con.execute(
        "SELECT school_id, school_name FROM school WHERE school_type='J' AND status=1"
        " ORDER BY school_id"))


def preview(con, *, school_id: str, total_quota: int, zz_flag: int) -> dict:
    school = repo.get_school(con, school_id)
    if school["school_type"] != "H":
        raise AppError("E-VAL-001", "只有高中可以设计划")
    split = _split(total_quota, zz_flag, school["recv_batch"])
    juniors = [j["school_id"] for j in junior_list(con)] if school["recv_batch"] == 3 else []
    subplans = _distribute(split["mb"], juniors)
    return {
        "school": school,
        "split": split,
        "subplans": subplans,
        "checks": {
            "sum_eq_total": split["zz"] + split["mb"] + split["tk"] == total_quota,
            "subplan_sum": sum(x["quota"] for x in subplans) == split["mb"],
        },
        "params": {"zz_rate": 10, "p2_rate": 50, "rounding": "向下取整"},
    }


def generate(con, *, year: int, ver: int, school_id: str, total_quota: int,
             zz_flag: int, junior_alloc=None, ctrl_line_b1=None, ctrl_line_b2=None) -> dict:
    with tx(con):
        return _generate(con, year=year, ver=ver, school_id=school_id, total_quota=total_quota,
                         zz_flag=zz_flag, junior_alloc=junior_alloc,
                         ctrl_line_b1=ctrl_line_b1, ctrl_line_b2=ctrl_line_b2)


def _generate(con, *, year, ver, school_id, total_quota, zz_flag, junior_alloc,
              ctrl_line_b1, ctrl_line_b2) -> dict:
    school = repo.get_school(con, school_id)
    if school["school_type"] != "H":
        raise AppError("E-VAL-001", "只有高中可以设计划")
    ver_row = repo.get_version(con, year, ver)
    split = _split(total_quota, zz_flag, school["recv_batch"])
    existing = con.execute(
        "SELECT COUNT(*) FROM plan WHERE year=? AND ver=? AND school_id=?",
        (year, ver, school_id)).fetchone()[0]
    if existing:
        raise AppError("E-CONFLICT", f"{school_id} 在 {year}-V{ver} 已有 {existing} 条计划，先删除再生成", 409)

    if junior_alloc:
        alloc = [{"junior_id": a.junior_id if hasattr(a, "junior_id") else a["junior_id"],
                  "quota": a.quota if hasattr(a, "quota") else a["quota"]} for a in junior_alloc]
    else:
        alloc = _distribute(split["mb"], [j["school_id"] for j in junior_list(con)])
    if sum(x["quota"] for x in alloc) != split["mb"]:
        raise AppError("E-VAL-001",
                       f"子计划合计 {sum(x['quota'] for x in alloc)} ≠ 二批计划 {split['mb']}")
    for x in alloc:
        if not con.execute("SELECT 1 FROM school WHERE school_id=? AND school_type='J'",
                           (x["junior_id"],)).fetchone():
            raise AppError("E-VAL-001", f"初中 {x['junior_id']} 不存在或不是 J 类学校")

    ctrl1 = ctrl_line_b1 or ver_row["ctrl_b1"]
    ctrl2 = ctrl_line_b2 or ver_row["ctrl_b2"]
    if ctrl1 < ver_row["base_l"] or ctrl2 < ver_row["base_l"]:
        raise AppError("E-VAL-001", "一批/二批控制线不得低于 L")

    created = []
    if split["zz"] > 0:
        cur = con.execute(
            "INSERT INTO plan (year, ver, school_id, batch, category, junior_id, init_quota, ctrl_line)"
            " VALUES (?,?,?,1,'ZZ',NULL,?,?)", (year, ver, school_id, split["zz"], ctrl1))
        created.append(cur.lastrowid)
    for x in alloc:
        if x["quota"] <= 0:
            continue
        cur = con.execute(
            "INSERT INTO plan (year, ver, school_id, batch, category, junior_id, init_quota, ctrl_line)"
            " VALUES (?,?,?,2,'MB',?,?,?)", (year, ver, school_id, x["junior_id"], x["quota"], ctrl2))
        created.append(cur.lastrowid)
    tk_batch = 3 if school["recv_batch"] == 3 else 4
    if split["tk"] > 0:
        cur = con.execute(
            "INSERT INTO plan (year, ver, school_id, batch, category, junior_id, init_quota, ctrl_line)"
            " VALUES (?,?,?,?, 'TK', NULL, ?, ?)",
            (year, ver, school_id, tk_batch, split["tk"], ver_row["base_l"]))
        created.append(cur.lastrowid)
    return {"created": created, "count": len(created), "split": split,
            "subplans": alloc, "school_id": school_id, "year": year, "ver": ver}