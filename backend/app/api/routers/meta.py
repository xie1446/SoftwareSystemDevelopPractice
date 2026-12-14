# -*- coding: utf-8 -*-
from __future__ import annotations

from fastapi import APIRouter, Depends

from ...repositories import catalog as repo
from ..deps import get_conn

router = APIRouter(prefix="/meta", tags=["meta"])


@router.get("/versions")
def versions(con=Depends(get_conn)):
    return {"items": repo.list_versions(con)}


@router.get("/versions/{year}/{ver}")
def version(year: int, ver: int, con=Depends(get_conn)):
    return repo.get_version(con, year, ver)