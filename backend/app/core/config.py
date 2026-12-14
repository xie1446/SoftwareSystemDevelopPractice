# -*- coding: utf-8 -*-
"""运行期配置：路径、分页、CORS。

环境变量：
  ZK_DB_PATH   运行库路径，默认 <repo>/data/zk_sim.db
  ZK_CORS      允许的前端源，逗号分隔，默认 http://localhost:5173
"""
from __future__ import annotations

import os
import pathlib

# backend/app/core/config.py -> parents[3] = 仓库根
ROOT = pathlib.Path(__file__).resolve().parents[3]
DB_PATH = pathlib.Path(os.getenv("ZK_DB_PATH", ROOT / "data" / "zk_sim.db"))
BACKUP_DIR = DB_PATH.parent / "backup"
IMPORT_DIR = DB_PATH.parent / "imports"
EXPERIMENT_DIR = DB_PATH.parent / "experiments"
DIAGRAM_DIR = ROOT / "docs" / "diagrams"

PAGE_DEFAULT = 20
PAGE_MAX = 200

CORS_ORIGINS = [s.strip() for s in os.getenv(
    "ZK_CORS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if s.strip()]

API_TITLE = "简化广州中考公办高中录取模拟系统 API"
API_VERSION = "1.0.0"