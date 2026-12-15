# -*- coding: utf-8 -*-
from __future__ import annotations

from fastapi import APIRouter, Depends

from ...schemas.requests import ExperimentIn
from ...services import experiment_service
from ..deps import get_conn

router = APIRouter(prefix="/experiments", tags=["experiments"])


@router.get("/presets")
def presets():
    return {"items": experiment_service.list_presets()}


@router.post("/presets/{preset_id}", status_code=201)
def run_preset(preset_id: str):
    return experiment_service.run_preset(preset_id)


@router.post("", status_code=201)
def create(body: ExperimentIn, con=Depends(get_conn)):
    return experiment_service.run_experiment(
        con, base_run_id=body.base_run_id, student_id=body.student_id,
        volunteers=body.volunteers)


@router.get("/{exp_id}")
def get(exp_id: str):
    return experiment_service.get_experiment(exp_id)