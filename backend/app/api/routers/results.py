# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query

from ...services import query_service, run_service
from ..deps import get_conn

router = APIRouter(tags=["results"])


@router.get("/runs/{run_id}/result")
def result(run_id: int, include_lists: bool = True, con=Depends(get_conn)):
    return run_service.result(con, run_id, include_lists=include_lists)


@router.get("/runs/{run_id}/result/{kind}")
def result_page(run_id: int, kind: Literal["details", "unadmitted"],
                page: int = Query(1, ge=1), size: int = Query(50, ge=1), con=Depends(get_conn)):
    return run_service.result_page(con, run_id, kind, page, size)


@router.get("/students/{student_id}/track")
def track(student_id: str, run_id: int, con=Depends(get_conn)):
    return query_service.student_track(con, run_id, student_id)


@router.get("/plans/{plan_id}/admissions")
def plan_admissions(plan_id: int, run_id: int, con=Depends(get_conn)):
    return query_service.plan_admissions(con, run_id, plan_id)


@router.get("/schools/{school_id}/result")
def school_result(school_id: str, run_id: int, batch: int | None = Query(None, ge=1, le=4),
                  con=Depends(get_conn)):
    return query_service.school_result(con, run_id, school_id, batch)


@router.get("/juniors/{junior_id}/result")
def junior_result(junior_id: str, run_id: int, batch: int | None = Query(None, ge=1, le=4),
                  con=Depends(get_conn)):
    return query_service.junior_result(con, run_id, junior_id, batch)