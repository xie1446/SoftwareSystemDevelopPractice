# -*- coding: utf-8 -*-
"""SQLite 连接与事务。

约定：
  - 连接使用 autocommit（isolation_level=None），事务由 tx() 显式管理；
  - 每个请求一个连接，请求结束关闭；
  - WAL + busy_timeout，写锁冲突最多等 5 s；
  - foreign_keys=ON，清空运行表必须先子后父。
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager

from .config import DB_PATH


def connect(db_path=None) -> sqlite3.Connection:
    path = str(db_path or DB_PATH)
    con = sqlite3.connect(path, timeout=5, check_same_thread=False, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    con.execute("PRAGMA busy_timeout = 5000")
    return con


@contextmanager
def tx(con: sqlite3.Connection):
    """显式事务：BEGIN IMMEDIATE / COMMIT / ROLLBACK。"""
    con.execute("BEGIN IMMEDIATE")
    try:
        yield con
    except BaseException:
        con.execute("ROLLBACK")
        raise
    else:
        con.execute("COMMIT")


def rows(cursor) -> list[dict]:
    return [dict(r) for r in cursor.fetchall()]


def one(cursor):
    r = cursor.fetchone()
    return dict(r) if r is not None else None


@contextmanager
def read_only_con():
    con = connect()
    try:
        yield con
    finally:
        con.close()