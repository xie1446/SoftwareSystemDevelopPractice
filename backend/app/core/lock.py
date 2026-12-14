# -*- coding: utf-8 -*-
"""运行互斥：同一时刻只允许一个投档运行。

进程内用 threading.Lock 快速失败；数据库层再用 BEGIN IMMEDIATE 兜底，
保证多进程（uvicorn --workers>1）下也不会并行写坏余额。
"""
from __future__ import annotations

import threading
from contextlib import contextmanager

from .errors import AppError

_RUN_LOCK = threading.Lock()


@contextmanager
def run_guard(wait: float = 0.2):
    if not _RUN_LOCK.acquire(timeout=wait):
        raise AppError("E-RUN-BUSY", "已有运行在执行，请等待结束后重试", 409)
    try:
        yield
    finally:
        _RUN_LOCK.release()