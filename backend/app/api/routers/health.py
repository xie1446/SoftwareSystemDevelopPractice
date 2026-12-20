# -*- coding: utf-8 -*-
from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, Depends

from ...core.config import DB_PATH
from ...core.errors import AppError
from ..deps import get_conn

router = APIRouter()
logger = logging.getLogger(__name__)


def _current_db_name(con) -> str:
    for row in con.execute("PRAGMA database_list").fetchall():
        if row[1] == "main" and row[2]:
            return Path(row[2]).name
    return DB_PATH.name

TABLES = {"sys_version", "school", "student", "volunteer", "plan", "zz_qualification",
          "sim_run", "admission", "bid_log", "transfer_log"}
VIEWS = {"v_plan_quota", "v_bid_detail", "v_result_summary"}


@router.get("/health")
def health(con=Depends(get_conn)):
    try:
        names = {r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
        missing_t = sorted(TABLES - names)
        missing_v = sorted(VIEWS - names)
        return {
            "status": "ok" if not missing_t and not missing_v else "degraded",
            "db": _current_db_name(con),  # 仅返回逻辑文件名，不暴露服务器绝对路径
            "tables": len(TABLES - set(missing_t)),
            "views": len(VIEWS - set(missing_v)),
            "schema_ok": not missing_t and not missing_v,
            "missing": missing_t + missing_v,
        }
    except Exception as e:  # noqa: BLE001
        logger.exception("数据库健康检查失败：%s", e)
        raise AppError("E-INTERNAL", "数据库不可用，请查看服务端日志", 500)