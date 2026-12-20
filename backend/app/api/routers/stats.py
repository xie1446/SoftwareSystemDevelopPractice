# -*- coding: utf-8 -*-
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from ...core.errors import AppError
from ...services import stats_service
from ..deps import get_conn

router = APIRouter(prefix="/stats", tags=["stats"])


@router.get("/overview")
def overview(run_id: int, con=Depends(get_conn)):
    return stats_service.overview(con, run_id)


@router.get("/plans")
def plans(run_id: int, con=Depends(get_conn)):
    return {"items": stats_service.plans(con, run_id)}


@router.get("/score-distribution")
def score_distribution(run_id: int, bucket: int = 10, con=Depends(get_conn)):
    if bucket not in (5, 10, 20):
        raise AppError("E-VAL-001", "bucket 仅支持 5、10、20", 400,
                       {"bucket": bucket, "allowed": [5, 10, 20]})
    items = stats_service.score_distribution(con, run_id, bucket)
    gradient = stats_service.gradient_distribution(con, run_id)
    return {"bucket": bucket, "items": items,
            "gradient": gradient, "gradient_items": gradient}


@router.get("/levels")
def levels(run_id: int, con=Depends(get_conn)):
    return stats_service.four_level_stats(con, run_id)


@router.get("/reasons")
def reasons(run_id: int, con=Depends(get_conn)):
    return {"items": stats_service.reason_distribution(con, run_id)}


@router.get("/reasons/{code}/students")
def reason_students(code: str, run_id: int, page: int = Query(1, ge=1),
                    size: int = Query(20, ge=1), con=Depends(get_conn)):
    return stats_service.reason_students(con, run_id, code, page=page, size=size)


@router.get("/inversion")
def inversion(run_id: int, con=Depends(get_conn)):
    return stats_service.inversion(con, run_id)