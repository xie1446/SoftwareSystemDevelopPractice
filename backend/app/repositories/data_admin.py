# -*- coding: utf-8 -*-
"""生成库切换仓储：候选库校验、运行状态查询、摘要读取。

只放 SQL / PRAGMA 查询，不碰文件系统；候选库连接由 service 打开并传入。
"""
from __future__ import annotations

import sqlite3

from ..core.errors import AppError

REQUIRED_TABLES = (
    "sys_version", "school", "student", "plan", "volunteer",
    "zz_qualification", "sim_run", "admission", "bid_log", "transfer_log",
)
REQUIRED_VIEWS = ("v_plan_quota", "v_bid_detail", "v_result_summary")


def has_running_run(con) -> bool:
    """主库是否存在进行中的投档运行（status=1）。"""
    return con.execute("SELECT 1 FROM sim_run WHERE status=1 LIMIT 1").fetchone() is not None


def validate_candidate(con) -> dict:
    """校验候选库是本系统数据库且可用于投档；返回版本与数据规模摘要。"""
    try:
        chk = con.execute("PRAGMA quick_check").fetchone()
    except sqlite3.DatabaseError as e:
        raise AppError("E-VAL-001", f"不是有效的 SQLite 数据库：{e}", 422)
    if not chk or chk[0] != "ok":
        raise AppError("E-VAL-001", "SQLite 完整性检查未通过，拒绝切换", 422)
    try:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        views = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='view'")}
    except sqlite3.DatabaseError as e:
        raise AppError("E-VAL-001", f"读取表结构失败：{e}", 422)
    missing = sorted([t for t in REQUIRED_TABLES if t not in tables]
                     + [v for v in REQUIRED_VIEWS if v not in views])
    if missing:
        raise AppError("E-VAL-001", f"不是本系统的数据库，缺少：{', '.join(missing)}", 422)

    ver_cnt = con.execute("SELECT COUNT(*) FROM sys_version").fetchone()[0]
    if ver_cnt != 1:
        raise AppError(
            "E-VAL-001",
            f"候选库包含 {ver_cnt} 个数据版本；系统同一数据库仅支持一个数据版本，拒绝切换",
            422,
        )
    row = con.execute(
        "SELECT year, ver, base_l, base_g1, grad_step, grad_cnt, ctrl_b1, ctrl_b2,"
        " ctrl_b3, ctrl_b4, seed, scale_cfg, status"
        " FROM sys_version ORDER BY year DESC, ver DESC LIMIT 1").fetchone()
    if row is None:
        raise AppError("E-VAL-001", "候选库没有数据版本（sys_version 为空），拒绝切换", 422)
    if row["status"] != 1:
        raise AppError(
            "E-VAL-001",
            f"候选库最新版本 {row['year']}-V{row['ver']} 不是生效状态（status={row['status']}）",
            422,
        )
    if con.execute("SELECT 1 FROM sim_run WHERE status=1 LIMIT 1").fetchone() is not None:
        raise AppError("E-CONFLICT", "候选库中存在未结束的运行记录，拒绝切换", 409)

    students = con.execute("SELECT COUNT(*) FROM student").fetchone()[0]
    if not students:
        raise AppError("E-VAL-001", "候选库没有考生数据，拒绝切换", 422)
    return {
        "year": row["year"],
        "ver": row["ver"],
        "base_l": row["base_l"],
        "base_g1": row["base_g1"],
        "grad_step": row["grad_step"],
        "grad_cnt": row["grad_cnt"],
        "seed": row["seed"],
        "scale_cfg": row["scale_cfg"],
        "students": students,
        "highs": con.execute("SELECT COUNT(*) FROM school WHERE school_type='H'").fetchone()[0],
        "juniors": con.execute("SELECT COUNT(*) FROM school WHERE school_type='J'").fetchone()[0],
        "plans": con.execute("SELECT COUNT(*) FROM plan").fetchone()[0],
        "quota": con.execute("SELECT IFNULL(SUM(init_quota),0) FROM plan").fetchone()[0] or 0,
    }


def fill_data_hash(con, year: int, ver: int, digest: str) -> int:
    """运行库切换到生成库后，按引擎口径补写空的 data_hash（已有哈希不覆盖）。"""
    cur = con.execute(
        "UPDATE sys_version SET data_hash=? WHERE year=? AND ver=?"
        " AND (data_hash IS NULL OR data_hash='')", (digest, year, ver))
    return cur.rowcount


def peek_summary(con) -> dict | None:
    """列表展示用的轻量摘要；表不存在或文件损坏时返回 None。"""
    try:
        row = con.execute(
            "SELECT year, ver, seed, scale_cfg, base_l, base_g1, grad_step, grad_cnt"
            " FROM sys_version ORDER BY year DESC, ver DESC LIMIT 1").fetchone()
        if row is None:
            return None
        student_cnt = con.execute("SELECT COUNT(*) FROM student").fetchone()[0]
    except sqlite3.Error:
        return None
    return {
        "year": row[0], "ver": row[1], "seed": row[2], "scale_cfg": row[3],
        "base_l": row[4], "base_g1": row[5], "grad_step": row[6], "grad_cnt": row[7],
        "student_cnt": student_cnt,
    }