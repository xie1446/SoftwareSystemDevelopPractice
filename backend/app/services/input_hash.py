# -*- coding: utf-8 -*-
"""输入数据哈希的统一刷新入口。

所有会修改输入表（学校、计划、考生、自招资格、志愿）的基础数据写操作，
都必须与数据写入处于同一事务内调用本模块，保证 sys_version.data_hash
与 engine.precheck.data_hash 的定义完全一致。
"""
from __future__ import annotations

import sqlite3

from .. import engine_adapter as engine
from ..core.errors import AppError


def refresh_data_hash(con: sqlite3.Connection, year: int, ver: int) -> str:
    """按 engine.precheck.data_hash 的同一口径重算并写回指定版本。"""
    row = con.execute(
        "SELECT 1 FROM sys_version WHERE year=? AND ver=?", (year, ver)).fetchone()
    if row is None:
        raise AppError("E-NOT-FOUND", f"数据版本 {year}-V{ver} 不存在", 404,
                       {"year": year, "ver": ver})
    digest = engine.data_hash(con, year=year, ver=ver)
    con.execute(
        "UPDATE sys_version SET data_hash=? WHERE year=? AND ver=?",
        (digest, year, ver))
    return digest


def list_versions(con: sqlite3.Connection) -> list[tuple[int, int]]:
    return [(r[0], r[1]) for r in con.execute(
        "SELECT year, ver FROM sys_version ORDER BY year, ver").fetchall()]


def refresh_all_versions(con: sqlite3.Connection) -> dict[str, str]:
    """学校是跨版本全局表，修改后刷新所有受影响版本的哈希。"""
    out: dict[str, str] = {}
    for year, ver in list_versions(con):
        out[f"{year}-V{ver}"] = refresh_data_hash(con, year, ver)
    return out