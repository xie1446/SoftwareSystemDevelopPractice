# -*- coding: utf-8 -*-
"""小数据集主推演：数字对不对（14 轮 / 15 人 / 7 个结转名额）、守恒断言过不过、人工预期是否逐格一致。"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine.check as check
import scripts.compare_expect as compare
from engine.batch import run_engine

EXPECT = json.loads((ROOT / "tests" / "expect" / "manual_expect_v1.json").read_text(encoding="utf-8"))


def _connect(path) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.execute("PRAGMA foreign_keys = ON")
    return con


def test_smallset_engine(small_db):
    con = _connect(small_db)
    try:
        res = run_engine(con, year=2027, ver=1, run_code="2027-V1-R01")
        con.commit()
    finally:
        con.close()

    # 1. 三个总量
    assert res["rounds"] == 14, f"轮次应为 14，实际 {res['rounds']}"
    assert res["admitted"] == 15, f"录取应为 15，实际 {res['admitted']}"
    assert len(res["transfers"]) == 5, f"结转应为 5 笔，实际 {len(res['transfers'])}"
    assert sum(t["amount"] for t in res["transfers"]) == 7, "结转名额应为 7"

    # 2. 名额账本
    assert res["totals"] == dict(plans=11, init=34, tin=7, eff=41, admitted=15, remain=26), \
        f"总量不符：{res['totals']}"


def test_smallset_constraints(small_db, monkeypatch):
    con = _connect(small_db)
    try:
        run_engine(con, year=2027, ver=1, run_code="2027-V1-R01")
        con.commit()
    finally:
        con.close()

    monkeypatch.setattr(check, "DB_PATH", Path(small_db))
    assert check.main() == 0, "C1—C5 五条守恒断言未全部通过"


def test_smallset_matches_manual_expect(small_db, monkeypatch):
    con = _connect(small_db)
    try:
        run_engine(con, year=2027, ver=1, run_code="2027-V1-R01")
        con.commit()
    finally:
        con.close()

    monkeypatch.setattr(compare, "DB_PATH", Path(small_db))
    assert compare.main() == 0, "运行结果与 manual_expect_v1.json 不一致"


def test_manual_expect_self_check():
    """人工预期文件自身要自洽：计划录取数之和 = 录取明细条数 = 总录取人数。"""
    exp = EXPECT["expected"]
    by_plan = {}
    for a in exp["admissions"]:
        by_plan[a["plan"]] = by_plan.get(a["plan"], 0) + 1
    assert sum(p["admitted"] for p in exp["plans"]) == len(exp["admissions"]) == exp["admitted_count"]
    for p in exp["plans"]:
        assert p["admitted"] == by_plan.get(p["plan"], 0), f"{p['plan']} 计划人数与明细不一致"
        assert p["eff"] == p["init"] + p["in"], f"{p['plan']} 有效名额不等于初始 + 转入"
        assert p["remain"] == p["eff"] - p["admitted"], f"{p['plan']} 余额不等于有效 − 录取"
    assert sum(t["amount"] for t in exp["transfers"]) == 7, "结转名额合计应为 7"


def test_transfer_group_order_and_repeated_execution(small_db):
    from engine.batch import load_plans, new_run
    from engine.quota import QuotaBook
    from engine.transfer import run_transfer

    con = _connect(small_db)
    try:
        rid = new_run(con, year=2027, ver=1, run_code="transfer-order")
        plans = load_plans(con, 2027, 1)
        book = QuotaBook.from_db(con)
        # 倒序输入，核对每校仍按批次、计划号结转，序号从 1 开始。
        expected = []
        for target in sorted(plans, key=lambda p: p["school_id"]):
            if target["batch"] != 3:
                continue
            sources = [p for p in plans if p["school_id"] == target["school_id"]
                       and p["batch"] in (1, 2) and p["init_quota"] > 0]
            sources.sort(key=lambda p: (p["batch"], p["plan_id"]))
            for seq, src in enumerate(sources, 1):
                expected.append((src["plan_id"], target["plan_id"], src["init_quota"], seq))
        rows = run_transfer(con, rid, book, plans[::-1])
        assert [(r["src_plan"], r["tgt_plan"], r["amount"], r["seq_no"]) for r in rows] == expected
        totals = book.totals()
        assert run_transfer(con, rid, book, plans) == []
        assert book.totals() == totals
        assert con.execute("SELECT COUNT(*) FROM bid_log WHERE action='TRANS'").fetchone()[0] == len(rows)
    finally:
        con.close()
