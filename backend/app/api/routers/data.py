# -*- coding: utf-8 -*-
"""模拟数据生成（F-07）：调用 scripts/gen_bigdata.py，生成到独立库，不碰运行库。"""
from __future__ import annotations

import json
import logging
import subprocess
import sys

from fastapi import APIRouter, Depends

from ...core.config import ROOT
from ...core.errors import AppError
from ...schemas.requests import GenerateIn, UseDbIn
from ...services import data_admin_service
from ..deps import get_conn

router = APIRouter(prefix="/data", tags=["data"])
logger = logging.getLogger(__name__)


@router.post("/generate")
def generate(body: GenerateIn, con=Depends(get_conn)):
    if body.year != 2027 or body.ver != 1:
        raise AppError("E-VAL-001",
                       "当前模拟数据生成器仅支持 2027-V1，year 必须为 2027 且 ver 必须为 1", 422)
    out = ROOT / "data" / data_admin_service.generated_name(body.seed, body.students)
    cmd = [sys.executable, str(ROOT / "scripts" / "gen_bigdata.py"),
           "--out", str(out), "--students", str(body.students),
           "--schools", str(body.high_schools), "--juniors", str(body.juniors),
           "--seed", str(body.seed), "--force"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, cwd=str(ROOT))
    except subprocess.TimeoutExpired:
        logger.error("模拟数据生成超时：out=%s seed=%s students=%s",
                     out.name, body.seed, body.students)
        raise AppError("E-INTERNAL", "模拟数据生成超时，请查看服务端日志", 504)
    line = (proc.stdout or "").strip().splitlines()[-1] if proc.stdout else ""
    if proc.returncode != 0 or not line:
        logger.error("模拟数据生成失败 rc=%s stderr=%s stdout=%s",
                     proc.returncode, (proc.stderr or "")[-2000:], (proc.stdout or "")[-2000:])
        raise AppError("E-INTERNAL", "模拟数据生成失败，请查看服务端日志", 500)
    try:
        data = json.loads(line)
    except ValueError:
        logger.error("模拟数据生成输出无法解析：out=%s line=%s", out.name, line[:500])
        raise AppError("E-INTERNAL", "模拟数据生成失败，请查看服务端日志", 500)
    if not data.get("ok"):
        raise AppError("E-CONFLICT", data.get("msg", "生成失败"), 409)
    data["db"] = out.name  # API 只暴露逻辑文件名，不返回服务器绝对路径
    return data


@router.get("/generated")
def generated(con=Depends(get_conn)):
    """列出 data/ 下可切换为运行库的生成库（zk_gen_<seed>_<students>.db、zk_big.db）。"""
    return {"items": data_admin_service.list_generated(con)}


@router.post("/use")
def use_generated(body: UseDbIn, con=Depends(get_conn)):
    """把指定生成库切换为当前运行库（先整库备份当前运行库，再原位覆盖并归档旧快照）。"""
    return data_admin_service.use_generated(con, body.file)


@router.delete("/generated")
def delete_generated(file: str, con=Depends(get_conn)):
    """删除 data/ 下的生成库文件（仅限白名单生成库名，绝不影响当前运行库）。"""
    return data_admin_service.delete_generated(con, file)