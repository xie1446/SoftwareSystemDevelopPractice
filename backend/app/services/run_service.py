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
from . import snapshot_store


def _archive_conflicting_run_code(con: sqlite3.Connection, run_code: str) -> None:
    """若历史 sim_run 占用了同名 run_code，保留历史记录并将其旧编号归档重命名。"""
    row = con.execute("SELECT run_id FROM sim_run WHERE run_code=?", (run_code,)).fetchone()
    if row is None:
        return
    old_id = row[0]
    candidate = f"{run_code}#R{old_id}"
    idx = 2
    while con.execute("SELECT 1 FROM sim_run WHERE run_code=?", (candidate,)).fetchone():
        candidate = f"{run_code}#R{old_id}-{idx}"
        idx += 1
    con.execute("UPDATE sim_run SET run_code=? WHERE run_id=?", (candidate, old_id))


def _next_rerun_code(con: sqlite3.Connection, year: int, ver: int, orig_run_id: int) -> str:
    base = f"{year}-V{ver}-R{orig_run_id:02d}-RE"
    if not con.execute("SELECT 1 FROM sim_run WHERE run_code=?", (base,)).fetchone():
        return base
    idx = 2
    while con.execute("SELECT 1 FROM sim_run WHERE run_code=?", (f"{base}{idx}",)).fetchone():
        idx += 1
    return f"{base}{idx}"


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
    """预检要模拟“清空当前明细表之后”的状态：开事务、清明细、预检、回滚，不落任何数据。"""
    con.execute("BEGIN IMMEDIATE")
    try:
        repo.clear_run_details(con)
        items = engine.precheck(con, year=year, ver=ver, run_id=-1)
    finally:
        con.execute("ROLLBACK")
    blocking = [i for i in items if i["level"] == "阻塞" and not i["ok"]]
    return {"items": items, "blocking": blocking, "passed": not blocking}


def start(con: sqlite3.Connection, *, year: int, ver: int, run_code: str,
          scope: int = 0, continue_from: int | None = None) -> dict:
    with run_guard():
        # 若为分批续跑，提前在锁内校验前序运行可用（可来自主库或历史快照）
        if continue_from is not None:
            snapshot_store.ensure_queryable(con, continue_from)

        if continue_from is not None:
            with snapshot_store.open_run_conn(con, continue_from) as prev_con:
                con.execute("BEGIN IMMEDIATE")
                try:
                    busy = con.execute(
                        "SELECT run_id, run_code FROM sim_run WHERE year=? AND ver=? AND status=1",
                        (year, ver)).fetchone()
                    if busy:
                        raise AppError("E-RUN-BUSY", "同一数据版本已有运行在执行", 409,
                                       {"run_id": busy[0], "run_code": busy[1]})
                    _archive_conflicting_run_code(con, run_code)
                    try:
                        res = engine.continue_run(
                            con, year=year, ver=ver, run_code=run_code,
                            scope=scope, prev_run_id=continue_from, prev_con=prev_con,
                            oper=f"分批续跑（第{scope}批，接 R{continue_from}）",
                        )
                    except (RuntimeError, ValueError, LookupError) as e:
                        raise AppError("E-RUN-SEQUENCE", str(e), 409,
                                       {"continue_from": continue_from, "scope": scope})
                    con.execute("COMMIT")
                except BaseException:
                    con.execute("ROLLBACK")
                    raise
        else:
            con.execute("BEGIN IMMEDIATE")
            try:
                # 先看有没有 in-flight 运行（status=1）；有则 409，不能清掉别人的现场。
                busy = con.execute(
                    "SELECT run_id, run_code FROM sim_run WHERE year=? AND ver=? AND status=1",
                    (year, ver)).fetchone()
                if busy:
                    raise AppError("E-RUN-BUSY", "同一数据版本已有运行在执行", 409,
                                   {"run_id": busy[0], "run_code": busy[1]})
                # 只清三张明细表，保留 sim_run 历史记录；历史结果由 run_snapshots 独立保存。
                repo.clear_run_details(con)
                _archive_conflicting_run_code(con, run_code)
                res = engine.run_engine(con, year=year, ver=ver, run_code=run_code,
                                        oper=f"接口运行（range={scope}）", scope=scope)
                con.execute("COMMIT")
            except BaseException:
                con.execute("ROLLBACK")
                raise

        if res.get("ok"):
            snapshot_store.save_snapshot(con, res["run_id"])
            res["quota_summary"] = repo.quota_summary(con)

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
            code = run_code or _next_rerun_code(con, run["year"], run["ver"], run_id)
            _archive_conflicting_run_code(con, code)
            res = engine.rerun(con, run_id, run_code=code)
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
        if res.get("ok"):
            snapshot_store.save_snapshot(con, res["run_id"])
            res["quota_summary"] = repo.quota_summary(con)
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
        snapshot_store.clear_snapshots(con)
    return {"backup": name, "cleared": ["transfer_log", "bid_log", "admission", "sim_run"]}


def checks(con, run_id: int) -> list[dict]:
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        return engine.verify(rcon, run_id)


def result(con, run_id: int) -> dict:
    run = snapshot_store.ensure_queryable(con, run_id)
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        details = repo.details(rcon, run_id)
        unadm = repo.unadmitted(rcon, run_id)
        reason_codes = engine.judge_many(rcon, run_id, [u["student_id"] for u in unadm])
        for u in unadm:
            u["reason_code"] = reason_codes[u["student_id"]]
        summary = repo.summary(rcon)
        totals = repo.totals(rcon)
        qsum = repo.quota_summary(rcon)
        chk = engine.verify(rcon, run_id)
    run["admitted"] = totals["admitted"]
    run["has_snapshot"] = snapshot_store.has_snapshot(con, run_id)
    return {"run": run, "totals": totals, "quota_summary": qsum, "summary": summary,
            "details": details, "unadmitted": unadm, "checks": chk}