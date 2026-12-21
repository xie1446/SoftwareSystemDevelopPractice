# -*- coding: utf-8 -*-
"""历史运行快照存储：按 run_id 独立落盘每次已完成运行的完整 SQLite 快照与摘要。

设计目的：
  - 每次运行开始前保存与 run_id 绑定的输入快照 input_run_{run_id}.db（含元数据），禁止按旧哈希复用；
  - 每次运行成功提交后，将当下完整库通过 sqlite3.backup 冻结到 run_snapshots/run_{run_id}.db，
    同时写入轻量摘要 run_{run_id}.meta.json；
  - 查询任意历史 run_id 的结果、统计、轨迹或导出时，若存在快照则优先以只读方式打开，
    实现“保留历史且可独立完整回看”，并返回快照中的 data_hash / 输入口径。
"""
from __future__ import annotations

import json
import logging
import pathlib
import sqlite3
import time
from functools import lru_cache
from threading import Lock
from contextlib import contextmanager

from .. import engine_adapter as engine
from ..core.errors import AppError
from ..repositories import runs as run_repo

logger = logging.getLogger(__name__)


def _db_file(con: sqlite3.Connection) -> pathlib.Path | None:
    for row in con.execute("PRAGMA database_list").fetchall():
        if row[1] == "main" and row[2]:
            return pathlib.Path(row[2])
    return None


def snapshot_dir(con: sqlite3.Connection) -> pathlib.Path | None:
    db_file = _db_file(con)
    if db_file is None:
        return None
    return db_file.parent / "run_snapshots"


def snapshot_db_path(con: sqlite3.Connection, run_id: int) -> pathlib.Path | None:
    d = snapshot_dir(con)
    return (d / f"run_{run_id}.db") if d is not None else None


def snapshot_meta_path(con: sqlite3.Connection, run_id: int) -> pathlib.Path | None:
    d = snapshot_dir(con)
    return (d / f"run_{run_id}.meta.json") if d is not None else None


def input_snapshot_db_path(con: sqlite3.Connection, run_id: int) -> pathlib.Path | None:
    d = snapshot_dir(con)
    return (d / f"input_run_{run_id}.db") if d is not None else None


def input_snapshot_meta_path(con: sqlite3.Connection, run_id: int) -> pathlib.Path | None:
    d = snapshot_dir(con)
    return (d / f"input_run_{run_id}.meta.json") if d is not None else None


def progress_path(con: sqlite3.Connection, run_id: int) -> pathlib.Path | None:
    d = snapshot_dir(con)
    return (d / f"progress_{run_id}.json") if d is not None else None


def _atomic_write_json(path: pathlib.Path, payload: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _atomic_backup(src: sqlite3.Connection, dst_path: pathlib.Path) -> None:
    tmp = dst_path.with_suffix(dst_path.suffix + ".tmp")
    try:
        dst = sqlite3.connect(tmp)
        try:
            src.backup(dst)
        finally:
            dst.close()
        tmp.replace(dst_path)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError as e:
            logger.warning("清理快照临时文件失败 %s: %s", tmp, e)
        raise


def write_progress(con: sqlite3.Connection, run_id: int, payload: dict) -> None:
    """独立进度文件：运行事务尚未提交时，其他请求也能读取当前批次/梯度/志愿/余额。"""
    p = progress_path(con, run_id)
    if p is None:
        return
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        data = dict(payload)
        data["run_id"] = run_id
        data["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)
    except OSError as e:
        # 进度写失败不中断投档主流程，但必须留下明确日志，不得静默吞异常
        logger.warning("写进度文件失败 run_id=%s: %s", run_id, e)


def read_progress(con: sqlite3.Connection, run_id: int) -> dict | None:
    p = progress_path(con, run_id)
    if p is None or not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError) as e:
        logger.warning("读取进度文件失败 run_id=%s: %s", run_id, e)
        return None


def save_input_snapshot(con: sqlite3.Connection, year: int, ver: int, run_id: int) -> str:
    """每次运行开始前保存与该 run_id 绑定的输入快照及元数据，失败抛出 AppError 中止运行。

    绝不按旧哈希文件名复用已有文件；每次都是全新冻结副本。
    """
    d = snapshot_dir(con)
    if d is None:
        raise AppError("E-RUN-SNAPSHOT", "当前连接不是基于文件的数据库，无法保存输入快照", 500)
    db_path = input_snapshot_db_path(con, run_id)
    meta_path = input_snapshot_meta_path(con, run_id)
    if db_path is None or meta_path is None:
        raise AppError("E-RUN-SNAPSHOT", "无法确定输入快照路径", 500)
    try:
        row = con.execute(
            "SELECT data_hash FROM sys_version WHERE year=? AND ver=?", (year, ver)).fetchone()
        digest = row[0] if row and row[0] else None
        if not digest:
            raise AppError(
                "E-RUN-SNAPSHOT",
                f"数据版本 {year}-V{ver} 缺少 data_hash，不能保存输入快照",
                500, {"year": year, "ver": ver})
        d.mkdir(parents=True, exist_ok=True)
        _atomic_backup(con, db_path)
        meta = {
            "run_id": run_id,
            "year": year,
            "ver": ver,
            "data_hash": digest,
            "db_file": db_path.name,
            "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        _atomic_write_json(meta_path, meta)
        return str(db_path)
    except AppError:
        raise
    except (OSError, sqlite3.Error) as e:
        logger.warning("保存输入快照失败 run_id=%s year=%s ver=%s: %s", run_id, year, ver, e)
        raise AppError(
            "E-RUN-SNAPSHOT", "输入快照保存失败", 500,
            {"run_id": run_id, "year": year, "ver": ver}) from e


def has_input_snapshot(con: sqlite3.Connection, run_id: int) -> bool:
    p = input_snapshot_db_path(con, run_id)
    return bool(p is not None and p.exists())


def load_input_meta(con: sqlite3.Connection, run_id: int) -> dict | None:
    p = input_snapshot_meta_path(con, run_id)
    if p is None or not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError) as e:
        logger.warning("读取输入快照元数据失败 run_id=%s: %s", run_id, e)
        return None


def has_snapshot(con: sqlite3.Connection, run_id: int) -> bool:
    p = snapshot_db_path(con, run_id)
    return bool(p is not None and p.exists())


def is_active_run(con: sqlite3.Connection, run_id: int) -> bool:
    """判断主库当前明细表是否对应指定 run_id（即尚无更新的运行覆盖它）。"""
    latest = con.execute("SELECT MAX(run_id) FROM sim_run").fetchone()[0]
    if latest == run_id:
        return True
    adm_ids = [r[0] for r in con.execute("SELECT DISTINCT run_id FROM admission").fetchall()]
    tr_ids = [r[0] for r in con.execute("SELECT DISTINCT run_id FROM transfer_log").fetchall()]
    log_ids = [r[0] for r in con.execute("SELECT DISTINCT run_id FROM bid_log").fetchall()]
    active_ids = set(adm_ids) | set(tr_ids) | set(log_ids)
    return active_ids == {run_id}


def _snapshot_meta_values(con: sqlite3.Connection, run_id: int, data_hash: str | None) -> dict:
    run = con.execute("SELECT year, ver FROM sim_run WHERE run_id=?", (run_id,)).fetchone()
    if run is None:
        raise AppError("E-RUN-SNAPSHOT", f"快照缺少运行记录 R{run_id}", 500)
    adm_cnt = con.execute(
        "SELECT COUNT(*) FROM admission WHERE run_id=?", (run_id,)).fetchone()[0]
    tr_cnt, tr_amt = con.execute(
        "SELECT COUNT(*), IFNULL(SUM(amount), 0) FROM transfer_log WHERE run_id=?",
        (run_id,)).fetchone()
    init_q = con.execute(
        "SELECT IFNULL(SUM(init_quota), 0) FROM plan WHERE year=? AND ver=? AND status=1",
        (run[0], run[1])).fetchone()[0]
    all_init = con.execute(
        "SELECT IFNULL(SUM(init_quota), 0) FROM plan WHERE year=? AND ver=?",
        (run[0], run[1])).fetchone()[0]
    return {
        "run_id": run_id, "year": run[0], "ver": run[1],
        "admitted": adm_cnt, "transfer_cnt": tr_cnt,
        "transfer_in": tr_amt, "transfer_out": tr_amt,
        "init_quota": init_q, "total_init_quota": all_init,
        "actual_remain": init_q - adm_cnt,
        "data_hash": data_hash,
        "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def _version_hash(con: sqlite3.Connection, year: int, ver: int) -> str | None:
    row = con.execute(
        "SELECT data_hash FROM sys_version WHERE year=? AND ver=?", (year, ver)).fetchone()
    return row[0] if row and row[0] else None


def save_snapshot(con: sqlite3.Connection, run_id: int, *, checks=None) -> dict:
    """在事务提交后保存本次运行的完整 SQLite 快照与轻量元数据；失败抛出 AppError。"""
    db_path = snapshot_db_path(con, run_id)
    meta_path = snapshot_meta_path(con, run_id)
    if db_path is None or meta_path is None:
        raise AppError("E-RUN-SNAPSHOT", "无法确定运行快照路径", 500)
    try:
        run = con.execute("SELECT year, ver FROM sim_run WHERE run_id=?", (run_id,)).fetchone()
        if run is None:
            raise AppError("E-RUN-SNAPSHOT", f"运行 R{run_id} 不存在，无法保存快照", 500)
        data_hash = _version_hash(con, run[0], run[1])
        if not data_hash:
            raise AppError(
                "E-RUN-SNAPSHOT", f"数据版本 {run[0]}-V{run[1]} 缺少 data_hash，无法保存运行快照",
                500)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_backup(con, db_path)
        # 普通投档直接备份刚通过引擎校验的库，沿用本次校验结果。
        if checks:
            results = _results(_file_key(db_path), run_id)
            with results.check_lock:
                results.checks = [dict(row) for row in checks]
        meta = _snapshot_meta_values(con, run_id, data_hash)
        _atomic_write_json(meta_path, meta)
        return meta
    except AppError:
        raise
    except (OSError, sqlite3.Error) as e:
        logger.warning("保存运行快照失败 run_id=%s: %s", run_id, e)
        raise AppError("E-RUN-SNAPSHOT", "运行快照保存失败", 500,
                       {"run_id": run_id}) from e


def save_snapshot_from_conn(src_con: sqlite3.Connection, src_run_id: int,
                            target_con: sqlite3.Connection, target_run_id: int) -> dict:
    """把临时/快照连接中 src_run_id 的完整运行复制成主库 target_run_id 的快照。"""
    db_path = snapshot_db_path(target_con, target_run_id)
    meta_path = snapshot_meta_path(target_con, target_run_id)
    if db_path is None or meta_path is None:
        raise AppError("E-RUN-SNAPSHOT", "无法确定重跑快照路径", 500)
    try:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = db_path.with_suffix(".db.tmp")
        dst = sqlite3.connect(tmp_path)
        try:
            src_con.backup(dst)
        finally:
            dst.close()
        sc = sqlite3.connect(tmp_path)
        try:
            sc.row_factory = sqlite3.Row
            target = target_con.execute(
                "SELECT run_code, oper, mode, rerun_of, scope_batch, param_json, year, ver"
                " FROM sim_run WHERE run_id=?", (target_run_id,)).fetchone()
            if src_run_id != target_run_id:
                sc.execute("UPDATE sim_run SET run_id=? WHERE run_id=?", (target_run_id, src_run_id))
                for table in ("admission", "bid_log", "transfer_log"):
                    sc.execute(f"UPDATE {table} SET run_id=? WHERE run_id=?",
                               (target_run_id, src_run_id))
            if target is not None:
                # 临时库里的新运行使用 TMP- 前缀避免撞号；快照必须与主库最终运行记录一致。
                # 源快照中较老运行可能与最终 run_code 同名（主库此前已归档重命名），
                # 复制到快照前同样重命名，避免 uk_run_code 唯一约束冲突。
                code = target["run_code"]
                clashes = [r[0] for r in sc.execute(
                    "SELECT run_id FROM sim_run WHERE run_code=? AND run_id<>?",
                    (code, target_run_id)).fetchall()]
                for cid in clashes:
                    cand = f"{code}#R{cid}"
                    idx = 2
                    while sc.execute("SELECT 1 FROM sim_run WHERE run_code=?",
                                     (cand,)).fetchone():
                        cand = f"{code}#R{cid}-{idx}"
                        idx += 1
                    sc.execute("UPDATE sim_run SET run_code=? WHERE run_id=?", (cand, cid))
                sc.execute(
                    "UPDATE sim_run SET run_code=?, oper=?, mode=?, rerun_of=?, scope_batch=?,"
                    " param_json=?, year=?, ver=? WHERE run_id=?",
                    (target["run_code"], target["oper"], target["mode"], target["rerun_of"],
                     target["scope_batch"], target["param_json"], target["year"],
                     target["ver"], target_run_id))
            # 运行快照只保留对应 run_id 的明细，杜绝旧明细残留
            for table in ("admission", "bid_log", "transfer_log"):
                sc.execute(f"DELETE FROM {table} WHERE run_id<>?", (target_run_id,))
            sc.commit()
            run = sc.execute("SELECT year, ver FROM sim_run WHERE run_id=?",
                             (target_run_id,)).fetchone()
            if run is None:
                raise AppError("E-RUN-SNAPSHOT", f"重跑快照缺少运行记录 R{target_run_id}", 500)
            dh = _version_hash(sc, run[0], run[1])
            if not dh:
                raise AppError("E-RUN-SNAPSHOT", "重跑快照缺少 data_hash", 500)
            adm_ids = [r[0] for r in sc.execute(
                "SELECT DISTINCT run_id FROM admission").fetchall()]
            log_ids = [r[0] for r in sc.execute(
                "SELECT DISTINCT run_id FROM bid_log").fetchall()]
            tr_ids = [r[0] for r in sc.execute(
                "SELECT DISTINCT run_id FROM transfer_log").fetchall()]
            if any(x != target_run_id for x in adm_ids + log_ids + tr_ids):
                raise AppError("E-RUN-SNAPSHOT", "重跑快照仍含其他运行的明细", 500)
            meta = _snapshot_meta_values(sc, target_run_id, dh)
        finally:
            sc.close()
        tmp_path.replace(db_path)
        _atomic_write_json(meta_path, meta)
        return meta
    except AppError:
        try:
            if 'tmp_path' in locals():
                tmp_path.unlink(missing_ok=True)
        except OSError as e:
            logger.warning("清理重跑快照临时文件失败: %s", e)
        raise
    except (OSError, sqlite3.Error) as e:
        logger.warning("保存重跑快照失败 run_id=%s: %s", target_run_id, e)
        try:
            if 'tmp_path' in locals():
                tmp_path.unlink(missing_ok=True)
        except OSError as clean_err:
            logger.warning("清理重跑快照临时文件失败: %s", clean_err)
        raise AppError("E-RUN-SNAPSHOT", "重跑快照保存失败", 500,
                       {"run_id": target_run_id}) from e


def load_meta(con: sqlite3.Connection, run_id: int) -> dict | None:
    p = snapshot_meta_path(con, run_id)
    if p is None or not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError) as e:
        logger.warning("读取运行快照元数据失败 run_id=%s: %s", run_id, e)
        return None


def clear_snapshots(con: sqlite3.Connection) -> None:
    d = snapshot_dir(con)
    if d is None or not d.exists():
        return
    for pattern in ("run_*", "progress_*", "input_run_*"):
        for f in d.glob(pattern):
            try:
                f.unlink(missing_ok=True)
            except OSError as e:
                logger.warning("清理快照文件失败 %s: %s", f, e)


def ensure_queryable(con: sqlite3.Connection, run_id: int) -> dict:
    """校验运行存在、已完成且可查询；优先返回快照中的运行记录（含冻结 data_hash）。"""
    run = run_repo.get_run(con, run_id)
    if run["status"] != 2:
        raise AppError(
            "E-EXPIRED",
            f"运行 {run['run_id']} 未完成（当前状态：{run['status_text']}），结果不可查询",
            409,
        )
    if is_active_run(con, run_id) or has_snapshot(con, run_id):
        if has_snapshot(con, run_id):
            snap_path = snapshot_db_path(con, run_id)
            try:
                snap_con = sqlite3.connect(f"file:{snap_path.as_posix()}?mode=ro", uri=True,
                                           check_same_thread=False)
                snap_con.row_factory = sqlite3.Row
                try:
                    snap_run = run_repo.get_run(snap_con, run_id)
                    if snap_run.get("status") == 2:
                        run = snap_run
                finally:
                    snap_con.close()
            except (sqlite3.Error, AppError) as e:
                logger.warning("读取运行快照摘要失败 run_id=%s，回退主库摘要: %s", run_id, e)
        if not run.get("data_hash"):
            meta = load_meta(con, run_id) or {}
            if meta.get("data_hash"):
                run["data_hash"] = meta["data_hash"]
        return run
    latest = con.execute("SELECT MAX(run_id) FROM sim_run").fetchone()[0]
    raise AppError(
        "E-EXPIRED",
        f"运行 {run['run_id']} 的明细已被后续运行 R{latest} 替换且无可用快照",
        409,
        {"latest_run_id": latest},
    )


class SnapshotConnection(sqlite3.Connection):
    snapshot_key: tuple | None = None


class SnapshotResults:
    def __init__(self):
        self.check_lock = Lock()
        self.checks: list[dict] | None = None
        self.reason_lock = Lock()
        self.codes: dict[str, str] = {}


@lru_cache(maxsize=4)
def _results(key, run_id):
    # 只保留最近四个快照的计算结果，不持有连接。
    return SnapshotResults()


def snapshot_results(con, run_id):
    key = getattr(con, "snapshot_key", None)
    return _results(key, run_id) if key else SnapshotResults()


def verified_checks(con, run_id: int) -> list[dict]:
    results = snapshot_results(con, run_id)
    # 历史快照首次读取时校验，后续请求只复制结果。
    with results.check_lock:
        if results.checks is None:
            results.checks = engine.verify(con, run_id)
        return [dict(row) for row in results.checks]


def _file_key(path):
    stat = path.stat()
    return path, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


@contextmanager
def open_run_conn(con: sqlite3.Connection, run_id: int):
    """获取可查询指定 run_id 完整明细/视图的连接：有快照优先读快照，保证输入冻结口径。"""
    ensure_queryable(con, run_id)
    snap_path = snapshot_db_path(con, run_id)
    if snap_path is not None and snap_path.exists():
        key = _file_key(snap_path)
        snap_con = sqlite3.connect(f"file:{snap_path.as_posix()}?mode=ro", uri=True,
                                   check_same_thread=False, factory=SnapshotConnection)
        snap_con.row_factory = sqlite3.Row
        try:
            # 打开期间若文件被替换，本次读取不共享结果。
            if key == _file_key(snap_path):
                snap_con.snapshot_key = key
            yield snap_con
        finally:
            snap_con.close()
        return
    yield con