# -*- coding: utf-8 -*-
"""统一业务异常与错误码。

错误体固定为 {code, message, detail}；code 供前端分支，message 供人读，
detail 放可定位的证据（行号、字段、P 编号、run_id 等）。
"""
from __future__ import annotations


class AppError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, detail=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.detail = detail or {}


E = {
    "E-VAL-001": "参数非法",
    "E-NOT-FOUND": "对象不存在",
    "E-CONFLICT": "唯一键冲突",
    "E-RUN-BUSY": "同一数据版本已有运行在执行",
    "E-RUN-PRECHECK": "运行预检未通过",
    "E-RUN-STATE": "运行状态不允许该操作",
    "E-RUN-SCOPE": "运行范围非法",
    "E-RUN-SEQUENCE": "分批续跑批次衔接非法",
    "E-RUN-SNAPSHOT": "运行快照保存或校验失败",
    "E-RUN-HASH": "输入数据哈希不一致，拒绝重跑",
    "E-RUN-FAILED": "运行执行失败",
    "E-IMP-BLOCK": "导入存在阻塞级错误",
    "E-IMP-KIND": "未知的导入类型",
    "E-DB-LOCKED": "数据库忙，请稍后重试",
    "E-EXPIRED": "运行未完成，结果不可查询",
    "E-INTERNAL": "服务器内部错误",
}