# -*- coding: utf-8 -*-
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from ... import engine_adapter as engine
from ...repositories import catalog as repo
from ...schemas.requests import (PlanGenerateIn, PlanIn, PlanPatch, PlanPreviewIn,
                                 QualificationIn, QualificationPatch, SchoolIn, SchoolPatch,
                                 StudentIn, StudentPatch, VolunteerPatch, VolunteerRowIn)
from ...services import catalog_service
from ..deps import get_conn

router = APIRouter(tags=["catalog"])


@router.get("/schools")
def schools(school_type: str | None = None, keyword: str | None = None,
            status: str | None = None, include_disabled: bool = False,
            page: int = Query(1, ge=1), size: int = Query(20, ge=1),
            con=Depends(get_conn)):
    return repo.list_schools(con, school_type=school_type, keyword=keyword,
                             status=status if status is not None else 1,
                             include_disabled=include_disabled, page=page, size=size)


@router.get("/schools/{school_id}")
def school_detail(school_id: str, con=Depends(get_conn)):
    return repo.get_school(con, school_id)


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
        ctrl_line_b1=body.ctrl_line_b1, ctrl_line_b2=body.ctrl_line_b2,
        replace=body.replace)


@router.post("/plans", status_code=201)
def create_plan(body: PlanIn, con=Depends(get_conn)):
    return catalog_service.create_plan(con, body.model_dump())


@router.get("/plans/{plan_id}")
def plan(plan_id: int, con=Depends(get_conn)):
    return repo.get_plan(con, plan_id)


@router.put("/plans/{plan_id}")
def update_plan(plan_id: int, body: PlanPatch, con=Depends(get_conn)):
    return catalog_service.update_plan(con, plan_id, body.model_dump(exclude_none=True))


@router.delete("/plans/{plan_id}")
def delete_plan(plan_id: int, con=Depends(get_conn)):
    return catalog_service.delete_plan(con, plan_id)


@router.get("/students")
def students(year: int, ver: int, junior_id: str | None = None, keyword: str | None = None,
             page: int = Query(1, ge=1), size: int = Query(20, ge=1),
             con=Depends(get_conn)):
    return repo.list_students(con, year=year, ver=ver, junior_id=junior_id,
                              keyword=keyword, page=page, size=size)


@router.post("/students", status_code=201)
def create_student(body: StudentIn, con=Depends(get_conn)):
    return catalog_service.create_student(con, body.model_dump())


@router.put("/students/{student_id}")
def update_student(student_id: str, body: StudentPatch, con=Depends(get_conn)):
    return catalog_service.update_student(con, student_id, body.model_dump(exclude_none=True))


@router.delete("/students/{student_id}")
def delete_student(student_id: str, con=Depends(get_conn)):
    return catalog_service.delete_student(con, student_id)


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


@router.post("/qualifications", status_code=201)
def create_qualification(body: QualificationIn, con=Depends(get_conn)):
    return catalog_service.create_qualification(con, body.model_dump())


@router.put("/qualifications/{student_id}/{school_id}")
def update_qualification(student_id: str, school_id: str, body: QualificationPatch,
                         con=Depends(get_conn)):
    return catalog_service.update_qualification(
        con, student_id, school_id, body.model_dump(exclude_none=True))


@router.delete("/qualifications/{student_id}/{school_id}")
def delete_qualification(student_id: str, school_id: str, con=Depends(get_conn)):
    return catalog_service.delete_qualification(con, student_id, school_id)


@router.get("/volunteers")
def volunteers(student_id: str, con=Depends(get_conn)):
    return {"items": catalog_service.list_volunteers(con, student_id)}


@router.post("/volunteers", status_code=201)
def create_volunteer(body: VolunteerRowIn, con=Depends(get_conn)):
    return catalog_service.create_volunteer(con, body.model_dump())


@router.put("/volunteers/{student_id}/{batch}/{vol_no}")
def update_volunteer(student_id: str, batch: int, vol_no: int, body: VolunteerPatch,
                     con=Depends(get_conn)):
    return catalog_service.update_volunteer(
        con, student_id, batch, vol_no, body.model_dump(exclude_none=True))


@router.delete("/volunteers/{student_id}/{batch}/{vol_no}")
def delete_volunteer(student_id: str, batch: int, vol_no: int, con=Depends(get_conn)):
    return catalog_service.delete_volunteer(con, student_id, batch, vol_no)