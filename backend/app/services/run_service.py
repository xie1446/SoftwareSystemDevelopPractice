# -*- coding: utf-8 -*-
"""投档运行服务：预检、完整/单批运行、重跑、重置。

事务边界：
  - 普通运行先提交 sim_run(status=1) 的“占位行”，使其他请求能立刻看到 run_id 与进度；
    预检和投档明细在随后的事务里执行，失败整单回滚并把运行状态明确置为 3；
  - 重跑始终读取原运行快照的输入，在临时库执行后把结果写回主库并生成新快照，
    不读取被修改后的主库基础数据。
"""
from __future__ import annotations

import json
import pathlib
import sqlite3
import tempfile
import time
from datetime import datetime

from .. import engine_adapter as engine
from ..core.config import BACKUP_DIR
from ..core.errors import AppError
from ..core.lock import run_guard
from ..repositories import runs as repo
from ..repositories.base import page_args, page_result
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


def _make_progress(con: sqlite3.Connection, run_id: int):
    """进度回调：节流写独立进度文件（不依赖未提交事务，其他请求可实时读取）。"""
    state = {"t": 0.0, "stage": None}

    def cb(payload: dict):
        now = time.monotonic()
        stage = payload.get("stage")
        urgent = stage in ("precheck", "precheck_failed", "finished", "checks_failed") or stage != state["stage"]
        if urgent or now - state["t"] >= 0.08:
            snapshot_store.write_progress(con, run_id, payload)
            state["t"] = now
            state["stage"] = stage

    return cb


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


def _start_continue(con, *, year, ver, run_code, scope, continue_from):
    """分批续跑：保持阶段三的一次事务语义，继承前序运行明细与结转。"""
    snapshot_store.ensure_queryable(con, continue_from)
    snapshot_store.save_input_snapshot(con, year, ver)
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
                code = "E-RUN-SEQUENCE" if "批次衔接" in str(e) or "前序运行" in str(e) else "E-VAL-001"
                raise AppError(code, str(e), 409, {"continue_from": continue_from, "scope": scope})
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
    return res


def _start_fresh(con, *, year, ver, run_code, scope):
    """普通运行：先提交运行占位行（status=1），再在独立事务中完成预检与投档。"""
    snapshot_store.save_input_snapshot(con, year, ver)
    con.execute("BEGIN IMMEDIATE")
    try:
        busy = con.execute(
            "SELECT run_id, run_code FROM sim_run WHERE year=? AND ver=? AND status=1",
            (year, ver)).fetchone()
        if busy:
            raise AppError("E-RUN-BUSY", "同一数据版本已有运行在执行", 409,
                           {"run_id": busy[0], "run_code": busy[1]})
        repo.clear_run_details(con)
        _archive_conflicting_run_code(con, run_code)
        run_id = engine.new_run(con, year=year, ver=ver, run_code=run_code,
                                oper=f"接口运行（range={scope}）", scope=scope)
        con.execute(
            "UPDATE sim_run SET status=1, started_at=datetime('now','localtime') WHERE run_id=?",
            (run_id,))
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise

    progress = _make_progress(con, run_id)
    snapshot_store.write_progress(con, run_id, {
        "stage": "queued", "batch": 0, "grad_no": 0, "vol_no": 0,
        "plan_id": None, "admitted": 0, "rounds": 0, "note": "运行已创建，等待预检"})
    try:
        con.execute("BEGIN IMMEDIATE")
        res = engine.execute(con, run_id, progress=progress, prestarted=True)
        con.execute("COMMIT")
    except BaseException as e:
        try:
            con.execute("ROLLBACK")
        except Exception:
            pass
        # 回滚后把运行状态明确置为失败，防止残留 status=1
        try:
            con.execute("BEGIN IMMEDIATE")
            con.execute(
                "UPDATE sim_run SET status=3, remark=?, finished_at=datetime('now','localtime')"
                " WHERE run_id=?", (f"运行异常：{e}", run_id))
            con.execute("COMMIT")
        except Exception:
            pass
        snapshot_store.write_progress(con, run_id, {
            "stage": "error", "batch": 0, "grad_no": 0, "vol_no": 0, "plan_id": None,
            "admitted": 0, "rounds": 0, "note": f"运行异常：{e}"})
        raise
    return res


def start(con: sqlite3.Connection, *, year: int, ver: int, run_code: str,
          scope: int = 0, continue_from: int | None = None) -> dict:
    with run_guard():
        if continue_from is not None:
            res = _start_continue(con, year=year, ver=ver, run_code=run_code,
                                  scope=scope, continue_from=continue_from)
        else:
            res = _start_fresh(con, year=year, ver=ver, run_code=run_code, scope=scope)

        if res.get("ok"):
            snapshot_store.save_snapshot(con, res["run_id"])
            res["quota_summary"] = repo.quota_summary(con, res["run_id"])

    if not res.get("ok"):
        blocking = [i for i in res.get("precheck", [])
                    if i["level"] == "阻塞" and not i["ok"]]
        raise AppError("E-RUN-PRECHECK", "运行预检未通过，未生成任何录取", 409,
                       {"run_id": res.get("run_id"), "blocking": blocking,
                        "summary": [i for i in res.get("precheck", [])]})
    return res


def _copy_details(src_con: sqlite3.Connection, src_run_id: int,
                  dst_con: sqlite3.Connection, dst_run_id: int) -> None:
    adm = src_con.execute(
        "SELECT student_id, plan_id, batch, grad_no, vol_no, seq_no, total_score, tie_no, admitted_at"
        " FROM admission WHERE run_id=? ORDER BY plan_id, seq_no", (src_run_id,)).fetchall()
    if adm:
        dst_con.executemany(
            "INSERT INTO admission (run_id, student_id, plan_id, batch, grad_no, vol_no,"
            " seq_no, total_score, tie_no, admitted_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            [(dst_run_id, *r) for r in adm])
    logs = src_con.execute(
        "SELECT batch, grad_no, vol_no, plan_id, student_id, action, reason_code,"
        " quota_before, quota_after, seq_no, created_at FROM bid_log WHERE run_id=? ORDER BY log_id",
        (src_run_id,)).fetchall()
    if logs:
        dst_con.executemany(
            "INSERT INTO bid_log (run_id, batch, grad_no, vol_no, plan_id, student_id,"
            " action, reason_code, quota_before, quota_after, seq_no, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            [(dst_run_id, *r) for r in logs])
    trs = src_con.execute(
        "SELECT from_plan_id, to_plan_id, school_id, from_remain, amount, seq_no, created_at"
        " FROM transfer_log WHERE run_id=? ORDER BY seq_no, from_plan_id", (src_run_id,)).fetchall()
    if trs:
        dst_con.executemany(
            "INSERT INTO transfer_log (run_id, from_plan_id, to_plan_id, school_id,"
            " from_remain, amount, seq_no, created_at) VALUES (?,?,?,?,?,?,?,?)",
            [(dst_run_id, *r) for r in trs])


def _source_snapshot_path(con: sqlite3.Connection, run: dict) -> pathlib.Path | None:
    p = snapshot_store.snapshot_db_path(con, run["run_id"])
    if p is not None and p.exists():
        return p
    return None


def rerun(con: sqlite3.Connection, run_id: int, run_code: str | None = None) -> dict:
    """重跑：强制优先使用原运行快照作为输入；没有快照时退回主库并由引擎校验 data_hash。"""
    with run_guard():
        run = repo.get_run(con, run_id)
        if run["status"] != 2:
            raise AppError("E-RUN-STATE", "只能重跑已完成的运行", 409,
                           {"status": run["status"], "status_text": run["status_text"]})
        orig = con.execute(
            "SELECT year, ver, scope_batch, param_json FROM sim_run WHERE run_id=?",
            (run_id,)).fetchone()
        year, ver, scope, param_json = orig[0], orig[1], orig[2] or 0, orig[3]
        code = run_code or _next_rerun_code(con, year, ver, run_id)

        # 先提交新运行占位行，使 /runs/{id}/progress 在重跑期间也可读取
        con.execute("BEGIN IMMEDIATE")
        try:
            busy = con.execute(
                "SELECT run_id, run_code FROM sim_run WHERE year=? AND ver=? AND status=1",
                (year, ver)).fetchone()
            if busy:
                raise AppError("E-RUN-BUSY", "同一数据版本已有运行在执行", 409,
                               {"run_id": busy[0], "run_code": busy[1]})
            _archive_conflicting_run_code(con, code)
            main_id = engine.new_run(con, year=year, ver=ver, run_code=code,
                                     oper=f"重跑自 R{run_id:02d}", mode=2, rerun_of=run_id,
                                     param_json=param_json, scope=scope)
            con.execute(
                "UPDATE sim_run SET status=1, started_at=datetime('now','localtime') WHERE run_id=?",
                (main_id,))
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise

        progress = _make_progress(con, main_id)
        snapshot_store.write_progress(con, main_id, {
            "stage": "queued", "batch": 0, "grad_no": 0, "vol_no": 0,
            "plan_id": None, "admitted": 0, "rounds": 0, "note": "重跑已创建，读取原运行输入快照"})

        src_path = _source_snapshot_path(con, run)
        tmp_path = None
        tmp_con = None
        try:
            if src_path is not None:
                # 从原运行完整快照复制一份临时库执行，不触碰主库被修改后的基础数据
                fd, tmp_name = tempfile.mkstemp(prefix=f"rerun_{main_id}_", suffix=".db")
                tmp_path = pathlib.Path(tmp_name)
                try:
                    import os
                    os.close(fd)
                except Exception:
                    pass
                src = sqlite3.connect(f"file:{src_path.as_posix()}?mode=ro", uri=True)
                try:
                    dst = sqlite3.connect(tmp_path)
                    try:
                        src.backup(dst)
                    finally:
                        dst.close()
                finally:
                    src.close()
                tmp_con = sqlite3.connect(tmp_path)
                tmp_con.row_factory = sqlite3.Row
                tmp_con.execute("PRAGMA foreign_keys = ON")
                tmp_res = engine.rerun(
                    tmp_con, run_id, run_code=f"TMP-{code}", progress=progress)
                tmp_con.commit()
                if not tmp_res.get("ok"):
                    raise AppError("E-RUN-PRECHECK", "重跑预检未通过", 409,
                                   {"run_id": main_id, "precheck": tmp_res.get("precheck")})
                tmp_new_id = tmp_res["run_id"]
                con.execute("BEGIN IMMEDIATE")
                try:
                    _copy_details(tmp_con, tmp_new_id, con, main_id)
                    con.execute(
                        "UPDATE sim_run SET status=2, finished_at=datetime('now','localtime'),"
                        " remark=? WHERE run_id=?",
                        (tmp_con.execute("SELECT remark FROM sim_run WHERE run_id=?",
                                         (tmp_new_id,)).fetchone()[0], main_id))
                    con.execute("COMMIT")
                except BaseException:
                    con.execute("ROLLBACK")
                    raise
                snapshot_store.save_snapshot_from_conn(tmp_con, tmp_new_id, con, main_id)
                res = dict(tmp_res)
                res["run_id"] = main_id
                res["orig_run_id"] = run_id
                res["quota_summary"] = repo.quota_summary(tmp_con, tmp_new_id)
            else:
                # 没有历史快照：只能在主库上重跑，引擎会严格校验 data_hash，不一致直接拒绝；
            # 先移除占位行，避免 P-09 把占位行判成并行运行
                con.execute("BEGIN IMMEDIATE")
                try:
                    con.execute("DELETE FROM sim_run WHERE run_id=?", (main_id,))
                    res = engine.rerun(con, run_id, run_code=code, progress=progress)
                    con.execute("COMMIT")
                except BaseException:
                    con.execute("ROLLBACK")
                    raise
                if res.get("ok"):
                    snapshot_store.save_snapshot(con, res["run_id"])
                    res["quota_summary"] = repo.quota_summary(con, res["run_id"])
        except BaseException as e:
            try:
                con.execute("BEGIN IMMEDIATE")
                con.execute(
                    "UPDATE sim_run SET status=3, remark=?, finished_at=datetime('now','localtime')"
                    " WHERE run_id=? AND status=1", (f"重跑失败：{e}", main_id))
                con.execute("COMMIT")
            except Exception:
                pass
            snapshot_store.write_progress(con, main_id, {
                "stage": "error", "batch": 0, "grad_no": 0, "vol_no": 0, "plan_id": None,
                "admitted": 0, "rounds": 0, "note": f"重跑失败：{e}"})
            raise
        finally:
            if tmp_con is not None:
                tmp_con.close()
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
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


def _unadmitted_rows(con, run_id, *, limit=-1, offset=0):
    rows = repo.unadmitted(con, run_id, limit=limit, offset=offset)
    codes = engine.judge_many(con, run_id, [row["student_id"] for row in rows])
    for row in rows:
        row["reason_code"] = codes[row["student_id"]]
    return rows


def result_page(con, run_id, kind, page, size):
    run = snapshot_store.ensure_queryable(con, run_id)
    page, size = page_args(page, size)
    offset = (page - 1) * size
    # 翻页只读对应快照的一页，不重新执行整套约束检查。
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        total = rcon.execute("SELECT COUNT(*) FROM admission WHERE run_id=?", (run_id,)).fetchone()[0]
        if kind == "details":
            rows = repo.details(rcon, run_id, limit=size, offset=offset)
        else:
            students = rcon.execute("SELECT COUNT(*) FROM student WHERE year=? AND ver=?",
                                    (run["year"], run["ver"])).fetchone()[0]
            total = students - total
            rows = _unadmitted_rows(rcon, run_id, limit=size, offset=offset)
    return page_result(rows, total, page, size)


def result(con, run_id: int, *, include_lists=True) -> dict:
    run = snapshot_store.ensure_queryable(con, run_id)
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        details = repo.details(rcon, run_id) if include_lists else []
        unadm = _unadmitted_rows(rcon, run_id) if include_lists else []
        summary = repo.summary(rcon, run_id)
        totals = repo.totals(rcon, run_id)
        qsum = repo.quota_summary(rcon, run_id)
        chk = engine.verify(rcon, run_id)
    run["admitted"] = totals["admitted"]
    run["has_snapshot"] = snapshot_store.has_snapshot(con, run_id)
    return {"run": run, "totals": totals, "quota_summary": qsum, "summary": summary,
            "details": details, "unadmitted": unadm, "checks": chk}