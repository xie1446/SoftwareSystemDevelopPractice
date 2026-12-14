# -*- coding: utf-8 -*-
from __future__ import annotations

from fastapi import APIRouter, Depends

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
    return {"bucket": bucket, "items": stats_service.score_distribution(con, run_id, bucket)}


@router.get("/reasons")
def reasons(run_id: int, con=Depends(get_conn)):
    return {"items": stats_service.reason_distribution(con, run_id)}


@router.get("/inversion")
def inversion(run_id: int, con=Depends(get_conn)):
    return stats_service.inversion(con, run_id)