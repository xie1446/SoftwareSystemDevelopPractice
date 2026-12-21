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
import logging
import os
import pathlib
import re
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
from . import snapshot_store, stats_service

logger = logging.getLogger(__name__)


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
    if prefix == "zk_sim":
        # 普通备份与切换备份各自保留 5 份；不能把 zk_sim_switch_*.db 混进普通备份序列
        exact = re.compile(r"^zk_sim_\d{8}_\d{6}_\d{6}\.db$")
        files = [p for p in BACKUP_DIR.glob("zk_sim_*.db") if exact.match(p.name)]
    else:
        files = list(BACKUP_DIR.glob(f"{prefix}_*.db"))
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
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
    try:
        with run_guard():
            busy = con.execute(
                "SELECT run_id, run_code FROM sim_run WHERE year=? AND ver=? AND status=1",
                (year, ver)).fetchone()
            if busy:
                raise AppError("E-RUN-BUSY", "同一数据版本已有运行在执行，暂不能预检", 409,
                               {"run_id": busy[0], "run_code": busy[1]})
            con.execute("BEGIN IMMEDIATE")
            try:
                repo.clear_run_details(con)
                items = engine.precheck(con, year=year, ver=ver, run_id=-1)
            finally:
                con.execute("ROLLBACK")
    except sqlite3.OperationalError as e:
        if "locked" in str(e).lower() or "busy" in str(e).lower():
            raise AppError("E-RUN-BUSY", "数据库正被其他运行占用，请等待结束后重试", 409) from e
        raise
    blocking = [i for i in items if i["level"] == "阻塞" and not i["ok"]]
    return {"items": items, "blocking": blocking, "passed": not blocking}


def _progress_payload(note: str, stage: str = "error") -> dict:
    return {"stage": stage, "batch": 0, "grad_no": 0, "vol_no": 0, "plan_id": None,
            "admitted": 0, "rounds": 0, "note": note}


def _failure_remark(res: dict) -> str:
    """把引擎返回的预检/守恒断言失败结果还原成可读 remark（事务回滚后用于落库）。"""
    failed_checks = [c.get("code") for c in res.get("checks", []) if not c.get("ok")]
    if failed_checks:
        return "断言失败：" + "、".join(str(c) for c in failed_checks) + "（已回滚本次运行的明细）"
    blocking = [i.get("code") for i in res.get("precheck", [])
                if i.get("level") == "阻塞" and not i.get("ok")]
    if blocking:
        return "预检未通过：" + "、".join(str(c) for c in blocking)
    return "运行未通过预检"


def _mark_run_failed(con: sqlite3.Connection, run_id: int, remark: str) -> None:
    """把运行明确置为失败并写入可读原因；失败时保留告警日志而不是静默吞异常。"""
    try:
        if con.in_transaction:
            con.execute("ROLLBACK")
        con.execute("BEGIN IMMEDIATE")
        con.execute(
            "UPDATE sim_run SET status=3, remark=?, finished_at=datetime('now','localtime')"
            " WHERE run_id=? AND status<>2", (remark, run_id))
        con.execute("COMMIT")
    except sqlite3.Error as e:
        logger.error("标记运行 R%s 失败状态时出错：%s", run_id, e)
        try:
            if con.in_transaction:
                con.execute("ROLLBACK")
        except sqlite3.Error as rb_err:
            logger.error("回滚失败状态事务出错：%s", rb_err)


def _discard_failed_run_details(con: sqlite3.Connection, run_id: int) -> None:
    """快照保存失败时清理本次运行的明细，避免失败运行遗留半成品录取数据。"""
    try:
        if con.in_transaction:
            con.execute("ROLLBACK")
        con.execute("BEGIN IMMEDIATE")
        for table in ("transfer_log", "bid_log", "admission"):
            con.execute(f"DELETE FROM {table} WHERE run_id=?", (run_id,))
        con.execute("COMMIT")
    except sqlite3.Error as e:
        logger.error("清理失败运行 R%s 明细出错：%s", run_id, e)
        try:
            if con.in_transaction:
                con.execute("ROLLBACK")
        except sqlite3.Error as rb_err:
            logger.error("回滚清理事务出错：%s", rb_err)


def _remove_run_snapshot_files(con: sqlite3.Connection, run_id: int) -> None:
    for path in (snapshot_store.snapshot_db_path(con, run_id),
                 snapshot_store.snapshot_meta_path(con, run_id)):
        if path is None:
            continue
        try:
            path.unlink(missing_ok=True)
        except OSError as e:
            logger.warning("清理运行 R%s 的新快照文件失败 %s: %s", run_id, path, e)


def _finalize_success(con: sqlite3.Connection, res: dict, main_id: int | None = None) -> dict:
    """运行成功提交后保存完成快照；保存失败必须把运行置为失败并抛出明确错误。"""
    rid = main_id if main_id is not None else res["run_id"]
    try:
        snapshot_store.save_snapshot(con, rid, checks=res.get('checks'))
    except AppError as e:
        _discard_failed_run_details(con, rid)
        _mark_run_failed(con, rid, f"运行快照保存失败：{e.message}")
        snapshot_store.write_progress(con, rid, _progress_payload(f"运行快照保存失败：{e.message}"))
        raise
    res["quota_summary"] = repo.quota_summary(con, rid)
    return res


def _start_continue(con, *, year, ver, run_code, scope, continue_from):
    """分批续跑：先建占位运行并保存绑定的输入快照，再在一次事务内继承并执行。"""
    snapshot_store.ensure_queryable(con, continue_from)
    try:
        param_json = engine.continue_param_snapshot(
            con, year=year, ver=ver, prev_run_id=continue_from, scope=scope)
    except (LookupError, RuntimeError, ValueError) as e:
        code = ("E-RUN-SEQUENCE" if any(k in str(e) for k in ("批次衔接", "前序运行",
                                                               "续跑目标批次"))
                else "E-VAL-001")
        raise AppError(code, str(e), 409, {"continue_from": continue_from, "scope": scope})

    # 输入冻结：续跑必须基于与前序运行完全一致的基础数据；数据已变则拒绝混合口径
    with snapshot_store.open_run_conn(con, continue_from) as prev_con:
        stored_row = prev_con.execute(
            "SELECT data_hash FROM sys_version WHERE year=? AND ver=?", (year, ver)).fetchone()
        if stored_row is None:
            raise AppError("E-RUN-HASH", f"前序运行 R{continue_from} 的快照缺少版本输入，不能续跑",
                           409, {"continue_from": continue_from})
        stored_hash = stored_row[0]
        try:
            prev_actual = engine.data_hash(prev_con, year=year, ver=ver)
        except sqlite3.Error as e:
            logger.warning("计算前序运行 R%s 快照哈希失败：%s", continue_from, e)
            raise AppError("E-RUN-SNAPSHOT", f"读取前序运行 R{continue_from} 的输入快照失败",
                           500, {"continue_from": continue_from}) from e
        if not stored_hash:
            # 兼容早期未写 data_hash 的旧快照：退回用快照实际内容重算，不能跳过冻结校验
            stored_hash = prev_actual
        elif prev_actual != stored_hash:
            raise AppError("E-RUN-HASH",
                           f"前序运行 R{continue_from} 快照内的数据与记录的 data_hash 不一致，不能续跑",
                           409, {"continue_from": continue_from, "expected_hash": stored_hash,
                                  "snapshot_actual_hash": prev_actual})
    now_hash = engine.data_hash(con, year=year, ver=ver)
    if now_hash != stored_hash:
        raise AppError("E-RUN-HASH",
                       f"当前数据哈希与前序运行 R{continue_from} 冻结输入不一致，不能续跑；"
                       "请重跑前序运行或恢复输入数据", 409,
                       {"continue_from": continue_from,
                        "expected_hash": stored_hash, "current_hash": now_hash})

    # 先提交占位运行，取得 run_id 后再保存与 run_id 绑定的输入快照
    con.execute("BEGIN IMMEDIATE")
    try:
        busy = con.execute(
            "SELECT run_id, run_code FROM sim_run WHERE year=? AND ver=? AND status=1",
            (year, ver)).fetchone()
        if busy:
            raise AppError("E-RUN-BUSY", "同一数据版本已有运行在执行", 409,
                           {"run_id": busy[0], "run_code": busy[1]})
        _archive_conflicting_run_code(con, run_code)
        run_id = engine.new_run(
            con, year=year, ver=ver, run_code=run_code,
            oper=f"分批续跑（第{scope}批，接 R{continue_from}）",
            param_json=param_json, scope=scope)
        con.execute(
            "UPDATE sim_run SET status=1, started_at=datetime('now','localtime') WHERE run_id=?",
            (run_id,))
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise

    try:
        snapshot_store.save_input_snapshot(con, year, ver, run_id)
    except AppError as e:
        _mark_run_failed(con, run_id, f"输入快照保存失败：{e.message}")
        snapshot_store.write_progress(con, run_id, _progress_payload(f"输入快照保存失败：{e.message}"))
        raise

    progress = _make_progress(con, run_id)
    snapshot_store.write_progress(con, run_id, {
        "stage": "queued", "batch": 0, "grad_no": 0, "vol_no": 0,
        "plan_id": None, "admitted": 0, "rounds": 0, "note": "续跑已创建，等待预检"})
    try:
        with snapshot_store.open_run_conn(con, continue_from) as prev_con:
            con.execute("BEGIN IMMEDIATE")
            try:
                try:
                    res = engine.continue_run(
                        con, year=year, ver=ver, run_code=run_code,
                        scope=scope, prev_run_id=continue_from, prev_con=prev_con,
                        oper=f"分批续跑（第{scope}批，接 R{continue_from}）",
                        progress=progress, prestarted_run_id=run_id,
                    )
                except (RuntimeError, ValueError, LookupError) as e:
                    code = ("E-RUN-SEQUENCE"
                            if any(k in str(e) for k in ("批次衔接", "前序运行"))
                            else "E-VAL-001")
                    raise AppError(code, str(e), 409,
                                   {"continue_from": continue_from, "scope": scope})
                if res.get("ok"):
                    con.execute("COMMIT")
                else:
                    # 预检/断言失败：回滚恢复旧明细，占位运行随后独立置为失败
                    con.execute("ROLLBACK")
            except BaseException:
                if con.in_transaction:
                    con.execute("ROLLBACK")
                raise
    except BaseException as e:
        if isinstance(e, AppError):
            msg = e.message
        else:
            logger.exception("续跑执行异常 run_id=%s", run_id)
            msg = "内部错误，请查看服务端日志"
        _mark_run_failed(con, run_id, f"续跑失败：{msg}")
        snapshot_store.write_progress(con, run_id, _progress_payload(f"续跑失败：{msg}"))
        if isinstance(e, AppError):
            raise
        raise AppError("E-RUN-FAILED", "续跑执行失败，请查看服务端日志", 500,
                       {"run_id": run_id}) from e
    if not res.get("ok"):
        remark = _failure_remark(res)
        _mark_run_failed(con, run_id, remark)
        snapshot_store.write_progress(con, run_id,
                                      _progress_payload(remark, stage="precheck_failed"))
        return res
    return _finalize_success(con, res, run_id)


def _start_fresh(con, *, year, ver, run_code, scope):
    """普通运行：先提交运行占位行（status=1），保存输入快照，再在独立事务中清旧明细并执行。

    旧明细的清空与投档写入放在同一事务中：预检失败或异常时回滚即可完整恢复旧运行明细，
    占位运行再独立标为失败（status=3），不会出现“新运行已失败但旧结果被误删”。
    """
    con.execute("BEGIN IMMEDIATE")
    try:
        busy = con.execute(
            "SELECT run_id, run_code FROM sim_run WHERE year=? AND ver=? AND status=1",
            (year, ver)).fetchone()
        if busy:
            raise AppError("E-RUN-BUSY", "同一数据版本已有运行在执行", 409,
                           {"run_id": busy[0], "run_code": busy[1]})
        _archive_conflicting_run_code(con, run_code)
        run_id = engine.new_run(con, year=year, ver=ver, run_code=run_code,
                                oper=f"接口运行（range={scope}）", scope=scope)
        con.execute(
            "UPDATE sim_run SET status=1, started_at=datetime('now','localtime') WHERE run_id=?",
            (run_id,))
        con.execute("COMMIT")
    except LookupError as e:
        con.execute("ROLLBACK")
        raise AppError("E-NOT-FOUND", f"数据版本 {year}-V{ver} 不存在", 404,
                       {"year": year, "ver": ver}) from e
    except BaseException:
        con.execute("ROLLBACK")
        raise

    try:
        snapshot_store.save_input_snapshot(con, year, ver, run_id)
    except AppError as e:
        _mark_run_failed(con, run_id, f"输入快照保存失败：{e.message}")
        snapshot_store.write_progress(con, run_id, _progress_payload(f"输入快照保存失败：{e.message}"))
        raise

    progress = _make_progress(con, run_id)
    snapshot_store.write_progress(con, run_id, {
        "stage": "queued", "batch": 0, "grad_no": 0, "vol_no": 0,
        "plan_id": None, "admitted": 0, "rounds": 0, "note": "运行已创建，等待预检"})
    try:
        con.execute("BEGIN IMMEDIATE")
        try:
            repo.clear_run_details(con)
            res = engine.execute(con, run_id, progress=progress, prestarted=True)
            if res.get("ok"):
                con.execute("COMMIT")
            else:
                con.execute("ROLLBACK")
        except BaseException:
            if con.in_transaction:
                con.execute("ROLLBACK")
            raise
    except BaseException as e:
        if isinstance(e, AppError):
            msg = e.message
        else:
            logger.exception("运行执行异常 run_id=%s", run_id)
            msg = "内部错误，请查看服务端日志"
        # 回滚后把运行状态明确置为失败，防止残留 status=1
        _mark_run_failed(con, run_id, f"运行异常：{msg}")
        snapshot_store.write_progress(con, run_id, _progress_payload(f"运行异常：{msg}"))
        if isinstance(e, AppError):
            raise
        raise AppError("E-RUN-FAILED", "运行执行失败，请查看服务端日志", 500,
                       {"run_id": run_id}) from e
    if not res.get("ok"):
        remark = _failure_remark(res)
        _mark_run_failed(con, run_id, remark)
        snapshot_store.write_progress(con, run_id,
                                      _progress_payload(remark, stage="precheck_failed"))
        return res
    return _finalize_success(con, res, run_id)


def start(con: sqlite3.Connection, *, year: int, ver: int, run_code: str,
          scope: int = 0, continue_from: int | None = None) -> dict:
    # 先校验数据版本存在，再创建运行占位与输入快照；避免不存在版本导致 500 或残留文件
    if con.execute("SELECT 1 FROM sys_version WHERE year=? AND ver=?",
                   (year, ver)).fetchone() is None:
        raise AppError("E-NOT-FOUND", f"数据版本 {year}-V{ver} 不存在", 404,
                       {"year": year, "ver": ver})
    try:
        with run_guard():
            if continue_from is not None:
                res = _start_continue(con, year=year, ver=ver, run_code=run_code,
                                      scope=scope, continue_from=continue_from)
            else:
                res = _start_fresh(con, year=year, ver=ver, run_code=run_code, scope=scope)
    except LookupError as e:
        raise AppError("E-NOT-FOUND", f"数据版本 {year}-V{ver} 不存在", 404,
                       {"year": year, "ver": ver}) from e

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


def _validate_input_snapshot(con: sqlite3.Connection, run_id: int,
                             year: int, ver: int, run: dict) -> pathlib.Path | None:
    """定位并严格校验原运行输入快照；无输入快照返回 None（由调用方走主库严格哈希校验）。"""
    p = snapshot_store.input_snapshot_db_path(con, run_id)
    if p is None or not p.exists():
        return None
    meta = snapshot_store.load_input_meta(con, run_id)
    if not meta:
        raise AppError("E-RUN-HASH", "原运行输入快照元数据缺失或损坏，拒绝重跑", 409,
                       {"run_id": run_id})
    if meta.get("run_id") != run_id:
        raise AppError("E-RUN-HASH", "输入快照绑定的运行号与原运行不一致，拒绝重跑", 409,
                       {"run_id": run_id, "snapshot_run_id": meta.get("run_id")})
    try:
        if int(meta.get("year")) != int(year) or int(meta.get("ver")) != int(ver):
            raise AppError("E-RUN-HASH", "输入快照版本与原运行不一致，拒绝重跑", 409,
                           {"run_id": run_id, "snapshot_version": [meta.get("year"), meta.get("ver")]})
    except (TypeError, ValueError) as e:
        raise AppError("E-RUN-HASH", "输入快照元数据版本字段非法，拒绝重跑", 409,
                       {"run_id": run_id}) from e
    meta_hash = meta.get("data_hash")
    if not meta_hash:
        raise AppError("E-RUN-HASH", "输入快照元数据缺少 data_hash，拒绝重跑", 409,
                       {"run_id": run_id})
    snap_hash = None
    calc_hash = None
    try:
        snap = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
        try:
            row = snap.execute(
                "SELECT data_hash FROM sys_version WHERE year=? AND ver=?",
                (year, ver)).fetchone()
            # 不只信任快照内的字段：对快照实际内容重算哈希，防止快照被损坏/篡改后参与重跑
            calc_hash = engine.data_hash(snap, year=year, ver=ver)
        finally:
            snap.close()
    except sqlite3.Error as e:
        logger.warning("读取原运行输入快照失败 run_id=%s: %s", run_id, e)
        raise AppError("E-RUN-SNAPSHOT", "读取原运行输入快照失败", 500,
                       {"run_id": run_id}) from e
    snap_hash = row[0] if row and row[0] else None
    if not snap_hash or snap_hash != meta_hash:
        raise AppError("E-RUN-HASH", "输入快照内的 data_hash 与快照元数据不一致，拒绝重跑", 409,
                       {"run_id": run_id, "meta_hash": meta_hash, "snapshot_hash": snap_hash})
    if calc_hash != meta_hash:
        raise AppError("E-RUN-HASH", "输入快照实际数据与 data_hash 不一致，拒绝重跑", 409,
                       {"run_id": run_id, "meta_hash": meta_hash, "actual_hash": calc_hash})
    frozen_meta = snapshot_store.load_meta(con, run_id)
    expected_hash = (frozen_meta or {}).get("data_hash") or run.get("data_hash")
    if expected_hash and meta_hash != expected_hash:
        raise AppError("E-RUN-HASH", "输入快照的 data_hash 与原运行记录不一致，拒绝重跑", 409,
                       {"run_id": run_id, "snapshot_hash": meta_hash,
                        "original_hash": expected_hash})
    return p


def _copy_input_snapshot_to_temp(src_path: pathlib.Path, main_id: int) -> pathlib.Path:
    fd, tmp_name = tempfile.mkstemp(prefix=f"rerun_{main_id}_", suffix=".db")
    tmp_path = pathlib.Path(tmp_name)
    os.close(fd)
    try:
        src = sqlite3.connect(f"file:{src_path.as_posix()}?mode=ro", uri=True)
        try:
            dst = sqlite3.connect(tmp_path)
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError as e:
            logger.warning("清理重跑临时库失败 %s: %s", tmp_path, e)
        raise
    return tmp_path


def rerun(con: sqlite3.Connection, run_id: int, run_code: str | None = None) -> dict:
    """重跑：强制优先使用原运行绑定的输入快照；没有快照时退回主库并由引擎严格校验 data_hash。"""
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

        res = None
        tmp_path = None
        tmp_con = None
        try:
            src_path = _validate_input_snapshot(con, run_id, year, ver, run)
            if src_path is not None:
                # 从原运行绑定的输入快照复制临时库执行，不触碰主库被修改后的基础数据
                try:
                    tmp_path = _copy_input_snapshot_to_temp(src_path, main_id)
                    tmp_con = sqlite3.connect(tmp_path)
                    tmp_con.row_factory = sqlite3.Row
                    tmp_con.execute("PRAGMA foreign_keys = ON")
                    # 输入快照是在原运行启动时保存的（status=1），重跑前恢复为完成态
                    cur = tmp_con.execute(
                        "UPDATE sim_run SET status=2,"
                        " finished_at=COALESCE(finished_at, datetime('now','localtime'))"
                        " WHERE run_id=?", (run_id,))
                    if cur.rowcount == 0:
                        raise AppError("E-RUN-HASH", "原运行输入快照缺少原运行记录，拒绝重跑", 409,
                                       {"run_id": run_id})
                    tmp_con.commit()
                    try:
                        tmp_res = engine.rerun(
                            tmp_con, run_id, run_code=f"TMP-{code}", progress=progress)
                    except (RuntimeError, ValueError, LookupError) as e:
                        if "哈希" in str(e) or "data_hash" in str(e):
                            raise AppError("E-RUN-HASH", str(e), 409,
                                           {"run_id": run_id}) from e
                        raise AppError("E-RUN-FAILED", f"重跑执行失败：{e}", 500,
                                       {"run_id": run_id}) from e
                    tmp_con.commit()
                    if not tmp_res.get("ok"):
                        raise AppError("E-RUN-PRECHECK", "重跑预检未通过", 409,
                                       {"run_id": main_id, "precheck": tmp_res.get("precheck")})
                    tmp_new_id = tmp_res["run_id"]
                    # 先生成新运行快照（只含最新 run_id 明细），再原子替换主库明细
                    snapshot_store.save_snapshot_from_conn(tmp_con, tmp_new_id, con, main_id)
                    adm = tmp_con.execute(
                        "SELECT student_id, plan_id, batch, grad_no, vol_no, seq_no,"
                        " total_score, tie_no, admitted_at"
                        " FROM admission WHERE run_id=? ORDER BY plan_id, seq_no",
                        (tmp_new_id,)).fetchall()
                    logs = tmp_con.execute(
                        "SELECT batch, grad_no, vol_no, plan_id, student_id, action, reason_code,"
                        " quota_before, quota_after, seq_no, created_at"
                        " FROM bid_log WHERE run_id=? ORDER BY log_id", (tmp_new_id,)).fetchall()
                    trs = tmp_con.execute(
                        "SELECT from_plan_id, to_plan_id, school_id, from_remain, amount,"
                        " seq_no, created_at FROM transfer_log WHERE run_id=?"
                        " ORDER BY seq_no, from_plan_id", (tmp_new_id,)).fetchall()
                    remark_row = tmp_con.execute(
                        "SELECT remark FROM sim_run WHERE run_id=?", (tmp_new_id,)).fetchone()
                    remark = remark_row[0] if remark_row else None
                    con.execute("BEGIN IMMEDIATE")
                    try:
                        # 先清理主库旧运行明细，再复制新运行明细，保证视图不重复累加
                        repo.clear_run_details(con)
                        if adm:
                            con.executemany(
                                "INSERT INTO admission (run_id, student_id, plan_id, batch, grad_no,"
                                " vol_no, seq_no, total_score, tie_no, admitted_at)"
                                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                                [(main_id, *r) for r in adm])
                        if logs:
                            con.executemany(
                                "INSERT INTO bid_log (run_id, batch, grad_no, vol_no, plan_id,"
                                " student_id, action, reason_code, quota_before, quota_after,"
                                " seq_no, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                                [(main_id, *r) for r in logs])
                        if trs:
                            con.executemany(
                                "INSERT INTO transfer_log (run_id, from_plan_id, to_plan_id,"
                                " school_id, from_remain, amount, seq_no, created_at)"
                                " VALUES (?,?,?,?,?,?,?,?)",
                                [(main_id, *r) for r in trs])
                        con.execute(
                            "UPDATE sim_run SET status=2, finished_at=datetime('now','localtime'),"
                            " remark=? WHERE run_id=?", (remark, main_id))
                        con.execute("COMMIT")
                    except BaseException:
                        if con.in_transaction:
                            con.execute("ROLLBACK")
                        _remove_run_snapshot_files(con, main_id)
                        raise
                    res = dict(tmp_res)
                    res["run_id"] = main_id
                    res["orig_run_id"] = run_id
                    res["quota_summary"] = repo.quota_summary(con, main_id)
                except sqlite3.Error as e:
                    logger.exception("重跑处理输入快照异常 main_id=%s", main_id)
                    raise AppError("E-RUN-FAILED", "重跑处理输入快照失败", 500,
                                   {"run_id": main_id}) from e
            else:
                # 没有输入快照：只能在主库上重跑；引擎严格校验 data_hash，不一致直接拒绝。
                # 整个引擎调用包在显式事务中：失败回滚恢复旧明细，并保留/标记失败运行。
                inner_res = None
                try:
                    con.execute("BEGIN IMMEDIATE")
                    # 移除占位行，避免 P-09 把占位行判成并行运行；事务回滚时恢复
                    con.execute("DELETE FROM sim_run WHERE run_id=?", (main_id,))
                    inner_res = engine.rerun(con, run_id, run_code=code, progress=progress)
                    if inner_res.get("ok"):
                        con.execute("COMMIT")
                    else:
                        con.execute("ROLLBACK")
                except (RuntimeError, ValueError, LookupError) as e:
                    if con.in_transaction:
                        con.execute("ROLLBACK")
                    if "哈希" in str(e) or "data_hash" in str(e):
                        raise AppError("E-RUN-HASH", str(e), 409,
                                       {"run_id": run_id}) from e
                    raise AppError("E-RUN-FAILED", f"重跑执行失败：{e}", 500,
                                   {"run_id": run_id}) from e
                except BaseException:
                    if con.in_transaction:
                        con.execute("ROLLBACK")
                    raise
                if inner_res is not None and inner_res.get("ok"):
                    new_id = inner_res["run_id"]
                    res = dict(inner_res)
                    res["orig_run_id"] = run_id
                    # 占位行已删除，引擎新建运行为实际运行号；同步进度文件并保存快照
                    last_progress = snapshot_store.read_progress(con, main_id)
                    if last_progress:
                        snapshot_store.write_progress(con, new_id, last_progress)
                    res = _finalize_success(con, res, new_id)
                else:
                    precheck_list = (inner_res or {}).get("precheck", [])
                    blocking = [i for i in precheck_list if i.get("level") == "阻塞" and not i.get("ok")]
                    remark = "重跑预检未通过：" + json.dumps(
                        [i.get("code") for i in blocking], ensure_ascii=False)
                    _mark_run_failed(con, main_id, remark)
                    snapshot_store.write_progress(con, main_id, _progress_payload(remark))
                    raise AppError("E-RUN-PRECHECK", "重跑预检未通过", 409,
                                   {"run_id": main_id, "precheck": precheck_list})
        except BaseException as e:
            if res is None:
                if isinstance(e, AppError):
                    msg = e.message
                else:
                    logger.exception("重跑执行异常 main_id=%s", main_id)
                    msg = "内部错误，请查看服务端日志"
                _mark_run_failed(con, main_id, f"重跑失败：{msg}")
                snapshot_store.write_progress(con, main_id, _progress_payload(f"重跑失败：{msg}"))
            if isinstance(e, AppError):
                raise
            raise AppError("E-RUN-FAILED", "重跑失败，请查看服务端日志", 500,
                           {"run_id": main_id}) from e
        finally:
            if tmp_con is not None:
                tmp_con.close()
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError as e:
                    logger.warning("清理重跑临时库失败 %s: %s", tmp_path, e)
    if res is None or not res.get("ok"):
        raise AppError("E-RUN-PRECHECK", "重跑预检未通过", 409,
                       {"run_id": (res or {}).get("run_id"), "precheck": (res or {}).get("precheck")})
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
        return snapshot_store.verified_checks(rcon, run_id)


def _unadmitted_rows(con, run_id, *, limit=-1, offset=0):
    rows = repo.unadmitted(con, run_id, limit=limit, offset=offset)
    codes = stats_service.reason_codes(con, run_id, [row["student_id"] for row in rows])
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
            rows = repo.details(rcon, run_id, limit=size, offset=offset) if offset < total else []
        else:
            students = rcon.execute("SELECT COUNT(*) FROM student NOT INDEXED WHERE year=? AND ver=? AND status=1",
                                    (run["year"], run["ver"])).fetchone()[0]
            total = students - total
            rows = _unadmitted_rows(rcon, run_id, limit=size, offset=offset) if offset < total else []
    return page_result(rows, total, page, size)


def result(con, run_id: int, *, include_lists=True) -> dict:
    run = snapshot_store.ensure_queryable(con, run_id)
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        details = repo.details(rcon, run_id) if include_lists else []
        unadm = _unadmitted_rows(rcon, run_id) if include_lists else []
        summary = repo.summary(rcon, run_id)
        qsum = repo.quota_summary(rcon, run_id)
        totals = repo.totals_from_summary(qsum)
        chk = snapshot_store.verified_checks(rcon, run_id)
    run["admitted"] = totals["admitted"]
    run["has_snapshot"] = snapshot_store.has_snapshot(con, run_id)
    run["data_hash"] = run.get("data_hash") or qsum.get("data_hash")
    return {"run": run, "totals": totals, "quota_summary": qsum, "summary": summary,
            "details": details, "unadmitted": unadm, "checks": chk}