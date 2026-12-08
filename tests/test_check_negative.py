# -*- coding: utf-8 -*-
"""反向用例：给库注入一处故障，确认对应的断言真的会 FAIL。

存在的意义：C1—C5 里最容易糊弄的是「两边同源」的写法（自己减自己，永远平）。
这组用例逐条证明每个断言都有牙齿——把数据改坏一处，它必须报 FAIL。
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine.check as check
from engine.batch import run_engine


def _connect(path) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.execute("PRAGMA foreign_keys = ON")
    return con


@pytest.fixture
def run_once(small_db):
    con = _connect(small_db)
    res = run_engine(con, year=2027, ver=1, run_code="NEG-BASE")
    con.commit()
    yield con, res["run_id"]
    con.close()


def _failed(con, run_id) -> set[str]:
    return {r.code for r in check.verify(con, run_id) if not r.ok}


def test_baseline_all_pass(run_once):
    con, run_id = run_once
    assert _failed(con, run_id) == set(), "基线运行本应全部通过"


@pytest.mark.parametrize(
    "code, fault",
    [
        # C3：把一条录取对应的志愿作废，录取就成了「无有效志愿」的黑户
        ("C3", "UPDATE volunteer SET valid_flag = 0"
               " WHERE student_id = 'K01' AND batch = 1 AND vol_no = 1"),
        # C3：把考生的分数改到 L 以下，录取不再满足分数要求
        ("C3", "UPDATE student SET total_score = 500 WHERE student_id = 'K09'"),
        # C2：把某个计划的名额抽掉，录取数就超过有效名额
        ("C2", "UPDATE plan SET init_quota = 0 WHERE plan_id = 1"),
        # C4-计划：篡改结转快照，运行期账本与明细重算对不上
        ("C4-计划", "UPDATE transfer_log SET from_remain = from_remain + 1"
                    " WHERE from_plan_id = 2"),
        # C4-学校：把 H1 的名额转到 H3 的三批计划，跨校结转
        ("C4-学校", "INSERT INTO transfer_log (run_id, from_plan_id, to_plan_id, school_id,"
                    " from_remain, amount, seq_no)"
                    " SELECT run_id, 2, 10, 'H1', 0, 1, 99 FROM sim_run LIMIT 1"),
        # C5：再插一次运行，视图不按 run_id 过滤，汇总就会串号
        ("C5", "INSERT INTO sim_run (run_code, year, ver, oper) VALUES ('NEG-2', 2027, 1, 'neg')"),
    ],
)
def test_each_assertion_has_teeth(run_once, code, fault):
    con, run_id = run_once
    con.execute("SAVEPOINT fault")
    try:
        con.execute(fault)
        if code == "C5":
            # 让视图里出现第二次运行的录取，模拟多运行并存
            con.execute("INSERT INTO admission (run_id, student_id, plan_id, batch, grad_no,"
                        " vol_no, seq_no, total_score, tie_no)"
                        " SELECT (SELECT MAX(run_id) FROM sim_run), student_id, plan_id, batch,"
                        " grad_no, vol_no, 9, total_score, tie_no"
                        " FROM admission WHERE run_id = ? LIMIT 1", (run_id,))
        failed = _failed(con, run_id)
        assert code in failed, f"注入故障后 {code} 应当 FAIL，实际通过"
    finally:
        con.execute("ROLLBACK TO fault")
        con.execute("RELEASE fault")