# -*- coding: utf-8 -*-
"""请求模型：只约束入参，出参统一用 dict（字段来自数据库/视图，避免二次漂移）。"""
from __future__ import annotations

from pydantic import BaseModel, Field, model_validator


class SchoolIn(BaseModel):
    school_id: str = Field(..., min_length=1, max_length=20)
    school_name: str = Field(..., min_length=1, max_length=80)
    school_type: str = Field(..., pattern="^[HJ]$")
    district: str | None = None
    recv_batch: int | None = None
    zz_flag: int = 0
    total_quota: int | None = None


class SchoolPatch(BaseModel):
    school_name: str | None = None
    district: str | None = None
    recv_batch: int | None = None
    zz_flag: int | None = None
    total_quota: int | None = None
    status: int | None = None


class JuniorAlloc(BaseModel):
    junior_id: str
    quota: int = Field(..., ge=0)


class PlanPreviewIn(BaseModel):
    school_id: str
    total_quota: int = Field(..., ge=0)
    zz_flag: int = 0
    junior_ids: list[str] | None = None


class PlanGenerateIn(BaseModel):
    year: int
    ver: int
    school_id: str
    total_quota: int = Field(..., ge=0)
    zz_flag: int = 0
    junior_alloc: list[JuniorAlloc] | None = None
    ctrl_line_b1: int | None = None
    ctrl_line_b2: int | None = None


class RunIn(BaseModel):
    year: int
    ver: int
    run_code: str = Field(..., min_length=1, max_length=40)
    scope: int = Field(0, ge=0, le=4)
    # 01 文档接口写的是 mode（0 完整、1—4 单批）；内部 sim_run.mode 另有 1/2 含义，
    # 这里把请求的 mode 映射到 scope_batch，避免和运行类型混淆。
    mode: int | None = Field(None, ge=0, le=4)
    # 续跑前序运行编号：传入时基于该前序运行衔接执行下一批（仅支持 scope=2/3/4）
    continue_from: int | None = Field(None, ge=1)

    @model_validator(mode="after")
    def _merge_mode(self):
        if self.mode is not None:
            if self.scope not in (0, self.mode):
                raise ValueError("scope 与 mode 冲突，只能保留一个运行范围")
            self.scope = self.mode
        if self.continue_from is not None and self.scope not in (2, 3, 4):
            raise ValueError("分批续跑的目标批次只能是 2、3 或 4")
        return self


class PrecheckIn(BaseModel):
    year: int
    ver: int


class VolunteerIn(BaseModel):
    batch: int = Field(..., ge=1, le=4)
    vol_no: int = Field(..., ge=1, le=6)
    school_id: str


class ExperimentIn(BaseModel):
    base_run_id: int
    student_id: str
    volunteers: list[VolunteerIn]


class GenerateIn(BaseModel):
    seed: int = 20261214
    students: int = Field(2000, ge=10, le=20000)
    high_schools: int = Field(20, ge=1, le=150)
    juniors: int = Field(30, ge=1, le=500)
    year: int = 2027
    ver: int = 1


class UseDbIn(BaseModel):
    # 只允许 data/ 下的生成库文件名（service 再做白名单与路径校验）
    file: str = Field(..., min_length=1, max_length=120)