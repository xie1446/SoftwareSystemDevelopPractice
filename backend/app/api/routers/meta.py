# -*- coding: utf-8 -*-
from __future__ import annotations

from fastapi import APIRouter, Depends

from ...repositories import catalog as repo
from ...schemas.requests import VersionIn, VersionPatch
from ...services import catalog_service
from ..deps import get_conn

router = APIRouter(prefix="/meta", tags=["meta"])


@router.get("/versions")
def versions(con=Depends(get_conn)):
    return {"items": repo.list_versions(con)}


@router.post("/versions", status_code=201)
def create_version(body: VersionIn, con=Depends(get_conn)):
    return catalog_service.create_version(con, body.model_dump())


@router.get("/versions/{year}/{ver}")
def version(year: int, ver: int, con=Depends(get_conn)):
    return repo.get_version(con, year, ver)


@router.get("/versions/{year}/{ver}/first-gradient")
def first_gradient(year: int, ver: int, con=Depends(get_conn)):
    return catalog_service.first_gradient(con, year, ver)


@router.put("/versions/{year}/{ver}")
def update_version(year: int, ver: int, body: VersionPatch, con=Depends(get_conn)):
    return catalog_service.update_version(
        con, year, ver, body.model_dump(exclude_none=True))