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
import time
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


def progress_path(con: sqlite3.Connection, run_id: int) -> pathlib.Path | None:
    d = snapshot_dir(con)
    return (d / f"progress_{run_id}.json") if d is not None else None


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
    except OSError:
        # 进度写失败不应中断投档主流程
        pass


def read_progress(con: sqlite3.Connection, run_id: int) -> dict | None:
    p = progress_path(con, run_id)
    if p is None or not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def save_input_snapshot(con: sqlite3.Connection, year: int, ver: int) -> str | None:
    """运行开始前冻结输入快照，按 版本+数据哈希 命名，可重复使用、不删除。"""
    d = snapshot_dir(con)
    if d is None:
        return None
    d.mkdir(parents=True, exist_ok=True)
    try:
        row = con.execute("SELECT data_hash FROM sys_version WHERE year=? AND ver=?",
                          (year, ver)).fetchone()
        digest = (row[0] if row and row[0] else "nohash")[:16]
        p = d / f"input_{year}_V{ver}_{digest}.db"
        if p.exists():
            return str(p)
        tmp = p.with_suffix(".db.tmp")
        dst = sqlite3.connect(tmp)
        try:
            con.backup(dst)
        finally:
            dst.close()
        tmp.replace(p)
        return str(p)
    except Exception:
        return None


def find_input_snapshot(con: sqlite3.Connection, year: int, ver: int,
                        data_hash: str | None = None) -> pathlib.Path | None:
    d = snapshot_dir(con)
    if d is None or not d.exists():
        return None
    if data_hash:
        p = d / f"input_{year}_V{ver}_{data_hash[:16]}.db"
        if p.exists():
            return p
    cands = sorted(d.glob(f"input_{year}_V{ver}_*.db"), key=lambda x: x.stat().st_mtime, reverse=True)
    return cands[0] if cands else None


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
    try:
        data_hash = con.execute(
            "SELECT data_hash FROM sys_version WHERE year=(SELECT year FROM sim_run WHERE run_id=?)"
            " AND ver=(SELECT ver FROM sim_run WHERE run_id=?)", (run_id, run_id)).fetchone()
    except Exception:
        data_hash = None
    meta = {
        "run_id": run_id,
        "admitted": adm_cnt,
        "transfer_cnt": tr_cnt,
        "transfer_out": tr_amt,
        "init_quota": init_q,
        "actual_remain": init_q - adm_cnt,
        "data_hash": data_hash[0] if data_hash else None,
        "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return meta


def save_snapshot_from_conn(src_con: sqlite3.Connection, src_run_id: int,
                            target_con: sqlite3.Connection, target_run_id: int) -> dict | None:
    """把临时/快照连接中 src_run_id 的完整运行复制成主库 target_run_id 的快照。"""
    db_path = snapshot_db_path(target_con, target_run_id)
    meta_path = snapshot_meta_path(target_con, target_run_id)
    if db_path is None or meta_path is None:
        return None
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = db_path.with_suffix(".db.tmp")
    dst = sqlite3.connect(tmp_path)
    try:
        src_con.backup(dst)
    finally:
        dst.close()
    # 在快照副本内重编号到主库 run_id
    sc = sqlite3.connect(tmp_path)
    try:
        if src_run_id != target_run_id:
            sc.execute("UPDATE sim_run SET run_id=? WHERE run_id=?", (target_run_id, src_run_id))
            sc.execute("UPDATE admission SET run_id=? WHERE run_id=?", (target_run_id, src_run_id))
            sc.execute("UPDATE bid_log SET run_id=? WHERE run_id=?", (target_run_id, src_run_id))
            sc.execute("UPDATE transfer_log SET run_id=? WHERE run_id=?", (target_run_id, src_run_id))
        sc.commit()
        adm_cnt = sc.execute("SELECT COUNT(*) FROM admission WHERE run_id=?", (target_run_id,)).fetchone()[0]
        tr_cnt, tr_amt = sc.execute(
            "SELECT COUNT(*), IFNULL(SUM(amount), 0) FROM transfer_log WHERE run_id=?",
            (target_run_id,)).fetchone()
        init_q = sc.execute("SELECT IFNULL(SUM(init_quota), 0) FROM plan WHERE status=1").fetchone()[0]
        dh = sc.execute("SELECT data_hash FROM sys_version WHERE year=? AND ver=?",
                        tuple(target_con.execute("SELECT year, ver FROM sim_run WHERE run_id=?",
                                                 (target_run_id,)).fetchone())).fetchone()
    finally:
        sc.close()
    tmp_path.replace(db_path)
    meta = {"run_id": target_run_id, "admitted": adm_cnt, "transfer_cnt": tr_cnt,
            "transfer_out": tr_amt, "init_quota": init_q,
            "actual_remain": init_q - adm_cnt,
            "data_hash": dh[0] if dh else None,
            "saved_at": time.strftime("%Y-%m-%d %H:%M:%S")}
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
    for f in d.glob("progress_*"):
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
    """获取可查询指定 run_id 完整明细/视图的连接：有快照优先读快照，保证输入冻结口径。"""
    ensure_queryable(con, run_id)
    snap_path = snapshot_db_path(con, run_id)
    if snap_path is not None and snap_path.exists():
        snap_con = sqlite3.connect(f"file:{snap_path.as_posix()}?mode=ro", uri=True,
                                   check_same_thread=False)
        snap_con.row_factory = sqlite3.Row
        try:
            yield snap_con
        finally:
            snap_con.close()
        return
    yield con
