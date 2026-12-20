# -*- coding: utf-8 -*-
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from ...repositories import runs as repo
from ...schemas.requests import PrecheckIn, RunIn
from ...services import query_service, run_service, snapshot_store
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
def list_runs(page: int = Query(1, ge=1), size: int = Query(20, ge=1),
              con=Depends(get_conn)):
    return query_service.list_runs(con, page=page, size=size)


@router.post("/runs/reset")
def reset(con=Depends(get_conn)):
    return run_service.reset(con)


@router.get("/runs/{run_id}")
def get_run(run_id: int, con=Depends(get_conn)):
    return query_service.get_run(con, run_id)


@router.get("/runs/{run_id}/progress")
def progress(run_id: int, con=Depends(get_conn)):
    data = repo.progress(con, run_id)
    live = snapshot_store.read_progress(con, run_id)
    if live:
        data.update({
            "current_batch": live.get("batch"),
            "current_grad": live.get("grad_no"),
            "current_vol": live.get("vol_no"),
            "current_plan_id": live.get("plan_id"),
            "current_action": live.get("action"),
            "current_student_id": live.get("student_id"),
            "current_quota_before": live.get("quota_before"),
            "current_quota_after": live.get("quota_after"),
            "current_remain": live.get("quota_after"),
            "admitted": max(int(data.get("admitted") or 0), int(live.get("admitted") or 0)),
            "rounds": live.get("rounds"),
            "stage": live.get("stage"),
            "updated_at": live.get("updated_at"),
            "last_round": {
                "batch": live.get("batch"), "grad_no": live.get("grad_no"),
                "vol_no": live.get("vol_no"), "plan_id": live.get("plan_id"),
                "student_id": live.get("student_id"), "action": live.get("action"),
                "quota_after": live.get("quota_after"),
            } if live.get("batch") else data.get("last_round"),
        })
        if data.get("status") == 1:
            data["note"] = f"运行中：第{live.get('batch') or '-'}批 第{live.get('grad_no') or '-'}梯度 " \
                           f"第{live.get('vol_no') or '-'}志愿 计划{live.get('plan_id') or '-'} " \
                           f"余额{live.get('quota_after') if live.get('quota_after') is not None else '-'}"
        elif live.get("stage") == "finished":
            data["note"] = "运行已完成"
    return data


@router.post("/runs/{run_id}/rerun", status_code=201)
def rerun(run_id: int, con=Depends(get_conn)):
    return run_service.rerun(con, run_id)