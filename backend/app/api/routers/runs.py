# -*- coding: utf-8 -*-
from __future__ import annotations

from fastapi import APIRouter, Depends

from ...repositories import runs as repo
from ...schemas.requests import PrecheckIn, RunIn
from ...services import query_service, run_service
from ..deps import get_conn

router = APIRouter(tags=["runs"])


@router.post("/precheck")
def precheck(body: PrecheckIn, con=Depends(get_conn)):
    return run_service.precheck(con, year=body.year, ver=body.ver)


@router.post("/runs", status_code=201)
def start_run(body: RunIn, con=Depends(get_conn)):
    return run_service.start(con, year=body.year, ver=body.ver,
                             run_code=body.run_code, scope=body.scope,
                             continue_from=body.continue_from)


@router.get("/runs")
def list_runs(page: int = 1, size: int = 20, con=Depends(get_conn)):
    return query_service.list_runs(con, page=page, size=size)


@router.post("/runs/reset")
def reset(con=Depends(get_conn)):
    return run_service.reset(con)


@router.get("/runs/{run_id}")
def get_run(run_id: int, con=Depends(get_conn)):
    return query_service.get_run(con, run_id)


@router.get("/runs/{run_id}/progress")
def progress(run_id: int, con=Depends(get_conn)):
    return repo.progress(con, run_id)


@router.post("/runs/{run_id}/rerun", status_code=201)
def rerun(run_id: int, con=Depends(get_conn)):
    return run_service.rerun(con, run_id)