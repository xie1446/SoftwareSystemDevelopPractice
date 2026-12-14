# -*- coding: utf-8 -*-
"""FastAPI 依赖：连接、分页。"""
from __future__ import annotations

from ..core.db import connect


def get_conn():
    con = connect()
    try:
        yield con
    finally:
        con.close()