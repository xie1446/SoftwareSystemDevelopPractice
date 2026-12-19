# -*- coding: utf-8 -*-
"""模拟数据生成（F-07）：调用 scripts/gen_bigdata.py，生成到独立库，不碰运行库。"""
from __future__ import annotations

import json
import subprocess
import sys

from fastapi import APIRouter, Depends

from ...core.config import ROOT
from ...core.errors import AppError
from ...schemas.requests import GenerateIn, UseDbIn
from ...services import data_admin_service
from ..deps import get_conn

router = APIRouter(prefix="/data", tags=["data"])


@router.post("/generate")
def generate(body: GenerateIn, con=Depends(get_conn)):
    out = ROOT / "data" / f"zk_gen_{body.seed}_{body.students}.db"
    cmd = [sys.executable, str(ROOT / "scripts" / "gen_bigdata.py"),
           "--out", str(out), "--students", str(body.students),
           "--schools", str(body.high_schools), "--juniors", str(body.juniors),
           "--seed", str(body.seed), "--force"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, cwd=str(ROOT))
    line = (proc.stdout or "").strip().splitlines()[-1] if proc.stdout else ""
    if proc.returncode != 0 or not line:
        raise AppError("E-INTERNAL", f"生成失败：{proc.stderr[-800:] or line}", 500)
    data = json.loads(line)
    if not data.get("ok"):
        raise AppError("E-CONFLICT", data.get("msg", "生成失败"), 409)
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