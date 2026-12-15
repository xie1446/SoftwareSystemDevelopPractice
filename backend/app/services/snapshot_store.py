# -*- coding: utf-8 -*-
"""历史运行快照存储：按 run_id 独立落盘每次已完成运行的完整 SQLite 快照与摘要。

设计目的：
  - 阶段二数据库结构（10 表 3 视图）保持冻结不变，其中 v_plan_quota / v_result_summary
    按当前明细表全表聚合；
  - 每次运行成功提交后，将当下完整库通过 sqlite3.backup 冻结到 run_snapshots/run_{run_id}.db，
    同时写入轻量摘要 run_{run_id}.meta.json；
  - 查询任意历史 run_id 的结果、统计、轨迹或导出时，若不是主库当前活跃运行，则自动以只读
    方式打开对应快照连接，实现“保留历史且可独立完整回看”。
"""
from __future__ import annotations

import json
import pathlib
import sqlite3
from contextlib import contextmanager

from ..core.errors import AppError
from ..repositories import runs as run_repo


def _db_file(con: sqlite3.Connection) -> pathlib.Path | None:
    for row in con.execute("PRAGMA database_list").fetchall():
        # PRAGMA database_list -> (seq, name, file)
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


def has_snapshot(con: sqlite3.Connection, run_id: int) -> bool:
    p = snapshot_db_path(con, run_id)
    return bool(p is not None and p.exists())


def is_active_run(con: sqlite3.Connection, run_id: int) -> bool:
    """判断主库当前明细表是否对应指定 run_id（即尚无更新的运行覆盖它）。"""
    latest = con.execute("SELECT MAX(run_id) FROM sim_run").fetchone()[0]
    if latest == run_id:
        return True
    # 若明细表里恰好就是该 run_id（例如后面有一条失败预检记录未覆写明细），也视为活跃
    adm_ids = [r[0] for r in con.execute("SELECT DISTINCT run_id FROM admission").fetchall()]
    tr_ids = [r[0] for r in con.execute("SELECT DISTINCT run_id FROM transfer_log").fetchall()]
    active_ids = set(adm_ids) | set(tr_ids)
    return active_ids == {run_id}


def save_snapshot(con: sqlite3.Connection, run_id: int) -> dict | None:
    """在事务提交后保存本次运行的完整 SQLite 快照与轻量元数据。"""
    db_path = snapshot_db_path(con, run_id)
    meta_path = snapshot_meta_path(con, run_id)
    if db_path is None or meta_path is None:
        return None
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = db_path.with_suffix(".db.tmp")
    dst = sqlite3.connect(tmp_path)
    try:
        con.backup(dst)
    finally:
        dst.close()
    tmp_path.replace(db_path)

    adm_cnt = con.execute("SELECT COUNT(*) FROM admission WHERE run_id=?", (run_id,)).fetchone()[0]
    tr_cnt, tr_amt = con.execute(
        "SELECT COUNT(*), IFNULL(SUM(amount), 0) FROM transfer_log WHERE run_id=?",
        (run_id,),
    ).fetchone()
    init_q = con.execute("SELECT IFNULL(SUM(init_quota), 0) FROM plan WHERE status=1").fetchone()[0]
    meta = {
        "run_id": run_id,
        "admitted": adm_cnt,
        "transfer_cnt": tr_cnt,
        "transfer_out": tr_amt,
        "init_quota": init_q,
        "actual_remain": init_q - adm_cnt,
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return meta


def load_meta(con: sqlite3.Connection, run_id: int) -> dict | None:
    p = snapshot_meta_path(con, run_id)
    if p is None or not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def clear_snapshots(con: sqlite3.Connection) -> None:
    d = snapshot_dir(con)
    if d is None or not d.exists():
        return
    for f in d.glob("run_*"):
        f.unlink(missing_ok=True)


def ensure_queryable(con: sqlite3.Connection, run_id: int) -> dict:
    """校验运行存在、已完成且可查询（在主库活跃或具备历史快照），返回 run 行。"""
    run = run_repo.get_run(con, run_id)
    if run["status"] != 2:
        raise AppError(
            "E-EXPIRED",
            f"运行 {run['run_id']} 未完成（当前状态：{run['status_text']}），结果不可查询",
            409,
        )
    if is_active_run(con, run_id) or has_snapshot(con, run_id):
        return run
    latest = con.execute("SELECT MAX(run_id) FROM sim_run").fetchone()[0]
    raise AppError(
        "E-EXPIRED",
        f"运行 {run['run_id']} 的明细已被后续运行 R{latest} 替换且无可用快照",
        409,
        {"latest_run_id": latest},
    )


@contextmanager
def open_run_conn(con: sqlite3.Connection, run_id: int):
    """获取可查询指定 run_id 完整明细/视图的连接（主库活跃直接复用，历史运行只读打开快照）。"""
    ensure_queryable(con, run_id)
    if is_active_run(con, run_id):
        yield con
        return
    snap_path = snapshot_db_path(con, run_id)
    snap_con = sqlite3.connect(f"file:{snap_path.as_posix()}?mode=ro", uri=True, check_same_thread=False)
    snap_con.row_factory = sqlite3.Row
    try:
        yield snap_con
    finally:
        snap_con.close()
