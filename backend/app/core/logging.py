# -*- coding: utf-8 -*-
"""日志：统一格式，uvicorn 接管 stdout。"""
from __future__ import annotations

import logging

_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"


def setup_logging(level: int = logging.INFO) -> None:
    logging.basicConfig(level=level, format=_FORMAT)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


def log(tag: str, message: str, level: int = logging.INFO) -> None:
    """一行式日志：给中间件与 service 共用，避免各处再拼格式。"""
    logging.getLogger(tag).log(level, message)