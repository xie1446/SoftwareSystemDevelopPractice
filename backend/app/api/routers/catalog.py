# -*- coding: utf-8 -*-
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from ... import engine_adapter as engine
from ...repositories import catalog as repo
from ...schemas.requests import (PlanGenerateIn, PlanPreviewIn, SchoolIn, SchoolPatch)
from ...services import catalog_service
from ..deps import get_conn

router = APIRouter(tags=["catalog"])


@router.get("/schools")
def schools(school_type: str | None = None, keyword: str | None = None,
            page: int = 1, size: int = 20, con=Depends(get_conn)):
    return repo.list_schools(con, school_type=school_type, keyword=keyword, page=page, size=size)


@router.post("/schools", status_code=201)
def create_school(body: SchoolIn, con=Depends(get_conn)):
    return catalog_service.create_school(con, body.model_dump())


@router.put("/schools/{school_id}")
def update_school(school_id: str, body: SchoolPatch, con=Depends(get_conn)):
    return catalog_service.update_school(con, school_id, body.model_dump(exclude_none=True))


@router.delete("/schools/{school_id}")
def delete_school(school_id: str, con=Depends(get_conn)):
    return catalog_service.delete_school(con, school_id)


@router.get("/plans")
def plans(year: int, ver: int, school_id: str | None = None, batch: int | None = None,
          con=Depends(get_conn)):
    return {"items": repo.list_plans(con, year=year, ver=ver, school_id=school_id, batch=batch)}


@router.post("/plans/preview")
def preview(body: PlanPreviewIn, con=Depends(get_conn)):
    return catalog_service.preview(con, school_id=body.school_id,
                                   total_quota=body.total_quota, zz_flag=body.zz_flag)


@router.post("/plans/generate", status_code=201)
def generate(body: PlanGenerateIn, con=Depends(get_conn)):
    return catalog_service.generate(
        con, year=body.year, ver=body.ver, school_id=body.school_id,
        total_quota=body.total_quota, zz_flag=body.zz_flag,
        junior_alloc=[x.model_dump() for x in body.junior_alloc] if body.junior_alloc else None,
        ctrl_line_b1=body.ctrl_line_b1, ctrl_line_b2=body.ctrl_line_b2)


@router.get("/students")
def students(year: int, ver: int, junior_id: str | None = None, keyword: str | None = None,
             page: int = 1, size: int = 20, con=Depends(get_conn)):
    return repo.list_students(con, year=year, ver=ver, junior_id=junior_id,
                              keyword=keyword, page=page, size=size)


@router.get("/students/{student_id}")
def student(student_id: str, con=Depends(get_conn)):
    data = repo.get_student(con, student_id)
    ver = repo.get_version(con, data["year"], data["ver"])
    data["gradient"] = engine.grad_of(data["total_score"], ver["base_l"],
                                      ver["base_g1"], ver["grad_step"])
    data["params"] = {"L": ver["base_l"], "G1": ver["base_g1"], "STEP": ver["grad_step"]}
    return data


@router.get("/qualifications")
def qualifications(year: int, ver: int, school_id: str | None = None, con=Depends(get_conn)):
    return {"items": repo.list_qualifications(con, year=year, ver=ver, school_id=school_id)}


@router.get("/volunteers")
def volunteers(student_id: str, con=Depends(get_conn)):
    return {"items": repo.list_volunteers(con, student_id)}