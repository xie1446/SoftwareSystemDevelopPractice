# -*- coding: utf-8 -*-
"""仓储层公共工具：分页、LIKE 转义、行转换。"""
from __future__ import annotations

from ..core.config import PAGE_DEFAULT, PAGE_MAX


def page_args(page: int | None, size: int | None) -> tuple[int, int]:
    """页码与页大小兜底：page<1 按 1，size 超过上限按上限，避免前端传大数拖垮库。"""
    p = page or 1
    s = size or PAGE_DEFAULT
    p = max(1, p)
    s = min(max(1, s), PAGE_MAX)
    return p, s


def like(kw: str | None) -> str:
    if not kw:
        return "%"
    return "%" + kw.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def page_result(items: list[dict], total: int, page: int, size: int) -> dict:
    return {"items": items, "total": total, "page": page, "size": size}


def dicts(cursor) -> list[dict]:
    return [dict(r) for r in cursor.fetchall()]


def first(cursor):
    r = cursor.fetchone()
    return dict(r) if r is not None else None