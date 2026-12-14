# -*- coding: utf-8 -*-
"""投档运行服务：预检、完整/单批运行、重跑、重置。

事务边界：service 内只开一次事务，commit 在 start/rerun/reset 内完成；
引擎自身不提交，失败时整单回滚。
"""
from __future__ import annotations

import pathlib
import sqlite3
from datetime import datetime

from .. import engine_adapter as engine
from ..core.config import BACKUP_DIR
from ..core.errors import AppError
from ..core.lock import run_guard
from ..repositories import runs as repo


def backup(con: sqlite3.Connection, prefix: str = "zk_sim") -> str:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    name = f"{prefix}_{datetime.now():%Y%m%d%H%M%S_%f}.db"
    dst_path = BACKUP_DIR / name
    dst = sqlite3.connect(dst_path)
    try:
        con.backup(dst)
    finally:
        dst.close()
    files = sorted(BACKUP_DIR.glob(f"{prefix}_*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in files[5:]:
        old.unlink(missing_ok=True)
    return name


def precheck(con: sqlite3.Connection, *, year: int, ver: int) -> dict:
    """预检要模拟“清空运行表之后”的状态：开事务、清表、预检、回滚，不落任何数据。"""
    con.execute("BEGIN IMMEDIATE")
    try:
        repo.clear_run_tables(con)
        items = engine.precheck(con, year=year, ver=ver, run_id=-1)
    finally:
        con.execute("ROLLBACK")
    blocking = [i for i in items if i["level"] == "阻塞" and not i["ok"]]
    return {"items": items, "blocking": blocking, "passed": not blocking}


def start(con: sqlite3.Connection, *, year: int, ver: int, run_code: str, scope: int = 0) -> dict:
    with run_guard():
        con.execute("BEGIN IMMEDIATE")
        try:
            # 先看有没有 in-flight 运行（status=1）；有则 409，不能清掉别人的现场。
            busy = con.execute(
                "SELECT run_id, run_code FROM sim_run WHERE year=? AND ver=? AND status=1",
                (year, ver)).fetchone()
            if busy:
                raise AppError("E-RUN-BUSY", "同一数据版本已有运行在执行", 409,
                               {"run_id": busy[0], "run_code": busy[1]})
            # 阶段二口径：库里只保留一次运行结果。先清旧明细（先子后父），
            # 同一 run_code 重新运行时不会撞 uk_run_code；run_id 由自增续号。
            repo.clear_run_tables(con)
            res = engine.run_engine(con, year=year, ver=ver, run_code=run_code,
                                    oper=f"接口运行（range={scope}）", scope=scope)
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
    if not res.get("ok"):
        blocking = [i for i in res.get("precheck", [])
                    if i["level"] == "阻塞" and not i["ok"]]
        raise AppError("E-RUN-PRECHECK", "运行预检未通过，未生成任何录取", 409,
                       {"run_id": res.get("run_id"), "blocking": blocking,
                        "summary": [i for i in res.get("precheck", [])]})
    return res


def rerun(con: sqlite3.Connection, run_id: int, run_code: str | None = None) -> dict:
    with run_guard():
        run = repo.get_run(con, run_id)
        if run["status"] != 2:
            raise AppError("E-RUN-STATE", "只能重跑已完成的运行", 409,
                           {"status": run["status"], "status_text": run["status_text"]})
        con.execute("BEGIN IMMEDIATE")
        try:
            res = engine.rerun(con, run_id, run_code=run_code)
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
    if not res.get("ok"):
        raise AppError("E-RUN-PRECHECK", "重跑预检未通过", 409,
                       {"run_id": res.get("run_id"), "precheck": res.get("precheck")})
    return res


def reset(con: sqlite3.Connection) -> dict:
    with run_guard():
        name = backup(con)
        con.execute("BEGIN IMMEDIATE")
        try:
            repo.clear_run_tables(con)
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
    return {"backup": name, "cleared": ["transfer_log", "bid_log", "admission", "sim_run"]}


def checks(con, run_id: int) -> list[dict]:
    return engine.verify(con, run_id)


def result(con, run_id: int) -> dict:
    run = repo.get_run(con, run_id)
    repo.require_finished(con, run)
    details = repo.details(con, run_id)
    unadm = repo.unadmitted(con, run_id)
    for u in unadm:
        u["reason_code"] = engine.judge(con, run_id, u["student_id"])
    summary = repo.summary(con)
    totals = repo.totals(con)
    return {"run": run, "totals": totals, "summary": summary, "details": details,
            "unadmitted": unadm, "checks": engine.verify(con, run_id)}