# -*- coding: utf-8 -*-
from __future__ import annotations

from fastapi import APIRouter, Depends, File, UploadFile

from ...services import import_service
from ..deps import get_conn

router = APIRouter(prefix="/imports", tags=["imports"])
KIND_TEXT = {"school": "学校", "student": "考生", "plan": "计划",
             "volunteer": "志愿", "zz": "自主招生资格"}


@router.post("/{kind}")
async def upload(kind: str, file: UploadFile = File(...), con=Depends(get_conn)):
    content = await file.read()
    return import_service.import_csv(con, kind, file.filename or "", content)


@router.get("/{job_id}")
def report(job_id: str):
    return import_service.get_report(job_id)