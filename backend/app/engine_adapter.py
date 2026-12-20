# -*- coding: utf-8 -*-
"""引擎适配层：全项目唯一 import engine 的地方。

阶段二的引擎（engine/）已冻结，本层只做三件事：
  1. 把仓库根加入 sys.path，让 `engine` 可导入；
  2. 暴露 run_engine / precheck / verify / judge / grad_of 的薄封装；
  3. 不复制任何投档规则。
"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine import batch as _batch          # noqa: E402
from engine import check as _check          # noqa: E402
from engine import precheck as _precheck    # noqa: E402
from engine import reason as _reason        # noqa: E402
from engine.candidate import grad_of as _grad_of  # noqa: E402
from engine.candidate import validate_params as _validate_params  # noqa: E402


def run_engine(con, *, year: int, ver: int, run_code: str, oper: str = "接口运行",
               scope: int = 0, progress=None) -> dict:
    """建运行 + 执行；不提交事务，commit 由调用方负责。"""
    return _batch.run_engine(con, year=year, ver=ver, run_code=run_code,
                             oper=oper, scope=scope, progress=progress)


def new_run(con, *, year: int, ver: int, run_code: str, oper: str = "接口运行",
            mode: int = 1, rerun_of=None, param_json=None, scope: int = 0) -> int:
    return _batch.new_run(con, year=year, ver=ver, run_code=run_code, oper=oper,
                          mode=mode, rerun_of=rerun_of, param_json=param_json,
                          scope=scope)


def execute(con, run_id: int, progress=None, prestarted=False) -> dict:
    return _batch.execute(con, run_id, progress=progress, prestarted=prestarted)


def continue_param_snapshot(con, *, year: int, ver: int, prev_run_id: int, scope: int) -> str:
    return _batch.continue_param_snapshot(con, year=year, ver=ver,
                                           prev_run_id=prev_run_id, scope=scope)


def continue_run(con, *, year: int, ver: int, run_code: str, scope: int,
                 prev_run_id: int, prev_con=None, oper: str = "分批续跑",
                 progress=None, prestarted_run_id: int | None = None) -> dict:
    return _batch.continue_run(con, year=year, ver=ver, run_code=run_code, scope=scope,
                               prev_run_id=prev_run_id, prev_con=prev_con, oper=oper,
                               progress=progress, prestarted_run_id=prestarted_run_id)


def rerun(con, orig_run_id: int, run_code: str | None = None, progress=None) -> dict:
    return _batch.rerun(con, orig_run_id, run_code=run_code, progress=progress)


def compare_runs(con, a: int, b: int):
    return _batch.compare_runs(con, a, b)


def precheck(con, *, year: int, ver: int, run_id: int = -1) -> list[dict]:
    return [i.as_dict() for i in _precheck.run(con, year=year, ver=ver, run_id=run_id)]


def verify(con, run_id: int) -> list[dict]:
    return [dict(code=r.code, title=r.title, ok=r.ok, detail=r.detail)
            for r in _check.verify(con, run_id)]


def judge(con, run_id: int, student_id: str) -> str:
    return _reason.judge(con, run_id, student_id)


def judge_many(con, run_id: int, student_ids) -> dict:
    """批量原因码判定（与 judge 同一套规则；大库统计/导出用）。"""
    return _reason.judge_many(con, run_id, student_ids)


def grad_of(score: int, base_l: int, base_g1: int, step: int) -> int | None:
    return _grad_of(score, base_l, base_g1, step)


def data_hash(con, *, year: int, ver: int) -> str:
    """版本数据哈希（与 P-12 同一口径），供生成库切换后补写 sys_version.data_hash。"""
    return _precheck.data_hash(con, year, ver)


def validate_params(base_l: int, base_g1: int, step: int, grad_cnt: int | None = None) -> int:
    """校验 L/G1/Δ/K 是否满足 R-GR-01/02/08，非法时抛 ValueError。"""
    return _validate_params(base_l, base_g1, step, grad_cnt)


def plan_structure_errors(con, *, year: int, ver: int) -> list[tuple]:
    """计划结构关系与切分守恒校验（预检/导入/API 共用同一口径）。"""
    return _precheck.plan_structure_errors(con, year, ver)