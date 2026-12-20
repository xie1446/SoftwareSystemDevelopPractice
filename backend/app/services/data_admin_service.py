# -*- coding: utf-8 -*-
"""生成库管理：列出 data/ 下由模拟数据生成器产出的独立库，并切换为当前运行库。

安全约束：
  - 只接受 data/ 目录下、文件名匹配 zk_gen_<seed>_<students>.db 或 zk_big.db 的库，禁止路径穿越；
  - 切换前必须整库备份当前运行库（data/backup/zk_sim_switch_*.db，保留最近 5 份）；
  - 旧 run_snapshots 归档到备份目录，避免新库 run_id 与旧快照串号；
  - 运行中（持有运行锁或主库 sim_run.status=1）拒绝切换；
  - 用 sqlite3.backup 原位覆盖运行库内容，不做文件改名/删除（Windows 下连接占用也能完成），
    失败时用刚才的备份恢复原运行库，不留半替换状态。
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

from .. import engine_adapter as engine
from ..core.errors import AppError
from ..core.lock import run_guard
from ..repositories import data_admin as repo
from . import run_service

logger = logging.getLogger(__name__)

_GEN_PATTERNS = (
    re.compile(r"^zk_gen_\d+_\d+\.db$"),
    re.compile(r"^zk_big\.db$"),
)


def _main_db_path(con) -> Path:
    for row in con.execute("PRAGMA database_list").fetchall():
        if row[1] == "main" and row[2]:
            return Path(row[2])
    raise AppError("E-INTERNAL", "当前连接不是基于文件的运行库，无法切换", 500)


def generated_name(seed: int, students: int) -> str:
    """生成库文件名唯一入口，与 _GEN_PATTERNS 的 zk_gen_<seed>_<students>.db 规则保持一致。"""
    return f"zk_gen_{seed}_{students}.db"


def _is_generated_name(name: str) -> bool:
    return any(p.fullmatch(name) for p in _GEN_PATTERNS)


def _peek(path: Path) -> dict | None:
    con = None
    try:
        con = sqlite3.connect(str(path), timeout=1, isolation_level=None)
        con.execute("PRAGMA query_only = ON")
        con.row_factory = sqlite3.Row
        return repo.peek_summary(con)
    except sqlite3.Error as e:
        logger.warning("读取生成库摘要失败 %s: %s", path, e)
        return None
    finally:
        if con is not None:
            con.close()


def list_generated(con) -> list[dict]:
    """列出 data/ 下可切换的生成库（只读摘要，不修改文件）。"""
    main_db = _main_db_path(con)
    data_dir = main_db.parent
    if not data_dir.is_dir():
        return []
    items = []
    for p in data_dir.iterdir():
        if not (p.is_file() and _is_generated_name(p.name)):
            continue
        try:
            st = p.stat()
        except OSError as e:
            logger.warning("读取生成库文件信息失败 %s: %s", p, e)
            continue
        summary = _peek(p) or {}
        scale = None
        if summary.get("scale_cfg"):
            try:
                scale = json.loads(summary["scale_cfg"])
            except (TypeError, ValueError):
                scale = None
        items.append({
            "file": p.name,
            "size": st.st_size,
            "modified_at": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
            "mtime": st.st_mtime,
            "year": summary.get("year"),
            "ver": summary.get("ver"),
            "seed": summary.get("seed"),
            "students": (scale or {}).get("students") or summary.get("student_cnt"),
            "scale_cfg": scale,
            "base_l": summary.get("base_l"),
            "base_g1": summary.get("base_g1"),
            "grad_step": summary.get("grad_step"),
            "grad_cnt": summary.get("grad_cnt"),
        })
    items.sort(key=lambda x: x["mtime"], reverse=True)
    for x in items:
        x.pop("mtime", None)
    return items


def _resolve_generated(main_db: Path, file: str) -> Path:
    name = (file or "").strip()
    if not name or "/" in name or "\\" in name or ".." in name or Path(name).name != name:
        raise AppError("E-VAL-001", "文件名不合法", 422)
    if not _is_generated_name(name) or name == main_db.name:
        raise AppError("E-VAL-001", "只能将模拟数据生成器产出的独立库设为运行库", 422)
    path = (main_db.parent / name).resolve()
    if not path.is_relative_to(main_db.parent.resolve()) or not path.is_file():
        raise AppError("E-NOT-FOUND", f"生成库 {name} 不存在，请先生成数据", 404)
    return path


def _restore(con: sqlite3.Connection, backup_file: Path) -> bool:
    """失败兜底：把备份库内容原位写回运行库连接。"""
    bk = None
    try:
        bk = sqlite3.connect(str(backup_file), timeout=5, isolation_level=None)
        bk.backup(con)
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return True
    except sqlite3.Error as e:
        logger.error("从备份 %s 恢复运行库失败：%s", backup_file, e)
        return False
    finally:
        if bk is not None:
            bk.close()


def use_generated(con, file: str) -> dict:
    """把 data/ 下的生成库切换为当前运行库（先备份、归档旧快照、校验候选库）。"""
    main_db = _main_db_path(con)
    src_path = _resolve_generated(main_db, file)

    with run_guard():
        if repo.has_running_run(con):
            raise AppError("E-RUN-BUSY", "已有投档运行在执行，不能切换运行库", 409)

        # 1) 打开候选库并校验（只读；校验失败立即关闭连接，不留半开文件）
        src = None
        try:
            try:
                src = sqlite3.connect(str(src_path), timeout=5, isolation_level=None)
                src.execute("PRAGMA query_only = ON")
                src.row_factory = sqlite3.Row
                info = repo.validate_candidate(src)
            except sqlite3.Error as e:
                logger.warning("读取生成库失败 file=%s: %s", src_path.name, e)
                raise AppError("E-VAL-001", "生成库校验失败，文件损坏或不是有效的模拟数据版本库", 422)
            # 候选库必须通过同一套 P-01—P-12 预检（至少无阻塞项）才能切换，
            # 防止旧版生成器产物（如第四批高中带一二批计划）被设为运行库后才发现失败。
            try:
                items = engine.precheck(src, year=info["year"], ver=info["ver"])
            except Exception as e:  # 预检本身异常同样拒绝切换
                logger.exception("生成库预检执行异常 file=%s", src_path.name)
                raise AppError("E-VAL-001", "生成库预检执行失败，拒绝切换", 422)
            blocked = [i for i in items if i.get("level") == "阻塞" and not i.get("ok")]
            if blocked:
                codes = "、".join(str(i.get("code")) for i in blocked)
                raise AppError(
                    "E-VAL-001",
                    f"生成库预检未通过（阻塞项：{codes}），拒绝切换；请用新版 gen_bigdata.py 重新生成",
                    422,
                    {"blocking": [
                        {"code": i.get("code"), "name": i.get("name"),
                         "rows": i.get("rows"), "sample": (i.get("sample") or [])[:5]}
                        for i in blocked
                    ]},
                )
            # 已有 data_hash 必须与库内实际内容一致；空哈希允许切换后在锁内补写
            stored_row = src.execute(
                "SELECT data_hash FROM sys_version WHERE year=? AND ver=?",
                (info["year"], info["ver"])).fetchone()
            stored_hash = stored_row[0] if stored_row and stored_row[0] else None
            actual_hash = engine.data_hash(src, year=info["year"], ver=info["ver"])
            if stored_hash and stored_hash != actual_hash:
                raise AppError(
                    "E-VAL-001", "生成库 data_hash 与库内实际数据不一致，文件可能被篡改或损坏，拒绝切换",
                    422, {"file": src_path.name})
        except BaseException:
            if src is not None:
                src.close()
            raise

        backup_dir = Path(run_service.BACKUP_DIR)
        snap_dir = main_db.parent / "run_snapshots"
        archived_path = None
        try:
            # 2) 先整库备份当前运行库（保留最近 5 份 zk_sim_switch_*.db）
            try:
                backup_name = run_service.backup(con, prefix="zk_sim_switch")
            except (sqlite3.Error, OSError) as e:
                logger.warning("切换前备份当前运行库失败: %s", e)
                raise AppError("E-DB-LOCKED", "备份当前运行库失败，未切换", 409)
            backup_file = backup_dir / backup_name
            # 3) 旧快照归档，避免新库 run_id 与旧快照串号
            if snap_dir.is_dir() and any(snap_dir.iterdir()):
                archived_path = backup_dir / f"{backup_file.stem}_snapshots"
                idx = 2
                while archived_path.exists():
                    archived_path = backup_dir / f"{backup_file.stem}_snapshots_{idx}"
                    idx += 1
                shutil.move(str(snap_dir), str(archived_path))
            # 4) 原位覆盖运行库内容（连接仍指向同一文件，WAL 保留，随后 checkpoint）
            src.backup(con)
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except AppError:
            raise
        except (sqlite3.Error, OSError) as e:
            # 失败兜底：把刚才的备份原位写回运行库，并恢复归档的快照目录
            restored = _restore(con, backup_file) if backup_file.is_file() else False
            if archived_path is not None and archived_path.exists() and not snap_dir.exists():
                try:
                    shutil.move(str(archived_path), str(snap_dir))
                    archived_path = None
                except OSError as restore_err:
                    logger.error("恢复归档快照目录失败 %s: %s", archived_path, restore_err)
            logger.exception("切换运行库失败，尝试从备份恢复: %s", e)
            raise AppError(
                "E-DB-LOCKED",
                f"切换运行库失败（{'已从备份恢复原库' if restored else '请用备份 ' + backup_name + ' 恢复'}）",
                409,
            )
        finally:
            src.close()

        # 5) 按引擎口径补写空的 data_hash（与 P-12 同口径，已有哈希不覆盖）；仍持有运行锁
        hash_filled = False
        try:
            digest = engine.data_hash(con, year=info["year"], ver=info["ver"])
            hash_filled = repo.fill_data_hash(con, info["year"], info["ver"], digest) > 0
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.Error as e:
            logger.error("切换运行库后补写 data_hash 失败：%s", e)
            raise AppError(
                "E-INTERNAL",
                f"运行库已切换但补写 data_hash 失败，请重新切换或使用备份 {backup_name} 恢复",
                500, {"file": file, "backup": backup_name}) from e

    return {
        "ok": True,
        "file": file,
        "backup": backup_name,
        "snapshots_archived": archived_path.name if archived_path is not None else None,
        "hash_filled": hash_filled,
        "current": {
            "year": info["year"],
            "ver": info["ver"],
            "base_l": info["base_l"],
            "base_g1": info["base_g1"],
            "grad_step": info["grad_step"],
            "grad_cnt": info["grad_cnt"],
            "students": info["students"],
            "highs": info["highs"],
            "juniors": info["juniors"],
            "plans": info["plans"],
            "quota": info["quota"],
        },
        "tip": "运行库已切换，刷新页面即可看到新数据；如仍显示旧数据，请重启后端进程。",
    }


def delete_generated(con, file: str) -> dict:
    """删除 data/ 下的一份生成库（只删白名单生成库文件，运行库与保留库绝不可删）。"""
    main_db = _main_db_path(con)
    path = _resolve_generated(main_db, file)
    if path.resolve() == main_db.resolve():
        raise AppError("E-VAL-001", "不能删除当前运行库", 422)
    try:
        path.unlink()
    except FileNotFoundError:
        raise AppError("E-NOT-FOUND", f"生成库 {path.name} 不存在", 404)
    except PermissionError as e:
        logger.warning("删除生成库被占用 file=%s: %s", path.name, e)
        raise AppError("E-DB-LOCKED", f"生成库 {path.name} 正被占用，无法删除", 409)
    except OSError as e:
        logger.warning("删除生成库失败 file=%s: %s", path.name, e)
        raise AppError("E-DB-LOCKED", f"删除生成库 {path.name} 失败", 409)
    # SQLite 边车文件（正常生成库为 journal_mode=OFF，通常不存在；存在则一并清掉）
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(str(path) + suffix)
        try:
            if sidecar.is_file():
                sidecar.unlink()
        except OSError as e:
            logger.warning("清理生成库边车文件失败 %s: %s", sidecar, e)
    return {"ok": True, "file": path.name}