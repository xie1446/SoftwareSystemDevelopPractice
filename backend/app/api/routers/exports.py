# -*- coding: utf-8 -*-
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from ...core.errors import AppError
from ...repositories import runs as run_repo
from ...services import exports_service
from ..deps import get_conn

router = APIRouter(prefix="/exports", tags=["exports"])


@router.get("/{kind}")
def export(kind: str, run_id: int, con=Depends(get_conn)):
    if kind not in exports_service.KINDS:
        raise AppError("E-VAL-001",
                       f"未知导出类型 {kind}，可选 {', '.join(exports_service.KINDS)}")
    run = run_repo.get_run(con, run_id)
    name = exports_service.filename(run, kind)
    return StreamingResponse(
        exports_service.stream(con, run_id, kind),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})