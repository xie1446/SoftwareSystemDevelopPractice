# -*- coding: utf-8 -*-
"""专项小例 S01 / S02 / S03 / S04 / S07：每个场景一套最小数据集 + 一份人工预期。

预期文件在 tests/expect/ 下，格式与 manual_expect_v1.json 完全一致（说明书 5.13），
对比直接复用 scripts/compare_expect.py 的 compare()，命令行与 CI 同一口径。
顺序遵循“先写预期、再跑系统”：JSON 的 written_at 早于运行时间。
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import scripts.compare_expect as compare
from engine.batch import run_engine

EXPECT_DIR = ROOT / "tests" / "expect"


def _connect(path) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.execute("PRAGMA foreign_keys = ON")
    return con


def _build(db, *, schools, students, volunteers, plans) -> Path:
    """按 6 所学校以内的最小配置建一套场景数据。"""
    con = _connect(db)
    try:
        con.execute(
            "INSERT INTO sys_version (year, ver, base_l, base_g1, grad_step, grad_cnt,"
            " ctrl_b1, ctrl_b2, ctrl_b3, ctrl_b4, status)"
            " VALUES (2027,1,600,720,40,3,650,620,600,600,1)")
        con.executemany(
            "INSERT INTO school (school_id, school_name, school_type, district, recv_batch,"
            " zz_flag, total_quota) VALUES (?,?,?,?,?,?,?)", schools)
        con.executemany(
            "INSERT INTO student (student_id, name, junior_id, total_score, tie_no, year, ver)"
            " VALUES (?,?,?,?,?,2027,1)", students)
        con.executemany(
            "INSERT INTO volunteer (student_id, batch, vol_no, school_id) VALUES (?,?,?,?)",
            volunteers)
        con.executemany(
            "INSERT INTO plan (year, ver, school_id, batch, category, junior_id,"
            " init_quota, ctrl_line) VALUES (2027,1,?,?,?,?,?,?)", plans)
        con.commit()
    finally:
        con.close()
    return db


def _run_and_compare(db, run_code: str, expect_name: str, expect_rounds: int | None = None):
    expect = json.loads((EXPECT_DIR / expect_name).read_text(encoding="utf-8"))
    con = _connect(db)
    try:
        res = run_engine(con, year=2027, ver=1, run_code=run_code)
        con.commit()
        failed = [c for c in res["checks"] if not c["ok"]]
        assert not failed, f"C1—C5 未通过：{failed}"
        diff = compare.compare(con, res["run_id"], expect)
    finally:
        con.close()
    assert diff == [], "与人工预期不一致：" + "；".join(diff)
    if expect_rounds is not None:
        assert res["rounds"] == expect_rounds, f"轮次应为 {expect_rounds}，实际 {res['rounds']}"
    return res


# ---------------------------------------------------------------- S01 梯度优先
def test_s01_grad_before_volunteer(empty_db):
    """730 分（梯度 1、志愿 2）先于 700 分（梯度 2、志愿 1）被录取。"""
    db = _build(
        empty_db,
        schools=[("A", "甲高中", "H", "越秀", 3, 0, 1),
                 ("B", "乙高中", "H", "海珠", 3, 0, 0),      # 志愿 1 的去处：无名额，必被挤掉
                 ("C1", "第一初中", "J", "越秀", None, 0, None)],
        students=[("G1S", "高梯度考生", "C1", 730, 1),
                  ("G2S", "低梯度考生", "C1", 700, 2)],
        volunteers=[("G2S", 3, 1, "A"), ("G1S", 3, 1, "B"), ("G1S", 3, 2, "A")],
        plans=[("A", 3, "TK", None, 1, 600), ("B", 3, "TK", None, 0, 600)],
    )
    res = _run_and_compare(db, "S01-RUN", "manual_expect_s01.json", expect_rounds=1)
    assert res["admitted"] == 1


# ---------------------------------------------------------------- S02 同梯度志愿优先
def test_s02_volunteer_before_score(empty_db):
    """同梯度内，690 分志愿 1 先于 700 分志愿 2 被录取。"""
    db = _build(
        empty_db,
        schools=[("A", "甲高中", "H", "越秀", 3, 0, 1),
                 ("B", "乙高中", "H", "海珠", 3, 0, 0),
                 ("C1", "第一初中", "J", "越秀", None, 0, None)],
        students=[("JIA", "甲", "C1", 700, 1), ("YI", "乙", "C1", 690, 2)],
        volunteers=[("YI", 3, 1, "A"), ("JIA", 3, 1, "B"), ("JIA", 3, 2, "A")],
        plans=[("A", 3, "TK", None, 1, 600), ("B", 3, "TK", None, 0, 600)],
    )
    res = _run_and_compare(db, "S02-RUN", "manual_expect_s02.json", expect_rounds=1)
    assert res["admitted"] == 1


# ---------------------------------------------------------------- S03 同分比拼
def test_s03_same_score_tie_breaker(empty_db):
    """同一子计划内两名考生同分（700 分）竞争最后 1 个名额：同分序号较小者录取，较大者记 N-08。

    特意令学号更小的 T1 持较大同分序号（tie_no=2），学号更大的 T2 持较小同分序号（tie_no=1），
    确保验证的是同分序号排序而非学号或插入顺序。
    """
    db = _build(
        empty_db,
        schools=[("H", "甲高中", "H", "越秀", 3, 0, 1),
                 ("C1", "第一初中", "J", "越秀", None, 0, None)],
        students=[("T1", "同分甲（序号2）", "C1", 700, 2),
                  ("T2", "同分乙（序号1）", "C1", 700, 1)],
        volunteers=[("T1", 2, 1, "H"), ("T2", 2, 1, "H")],
        plans=[("H", 2, "MB", "C1", 1, 620)],
    )
    res = _run_and_compare(db, "S03-RUN", "manual_expect_s03.json", expect_rounds=1)
    assert res["admitted"] == 1

    con = _connect(db)
    try:
        logs = con.execute(
            "SELECT student_id, action, reason_code FROM bid_log"
            " WHERE run_id=? ORDER BY log_id", (res["run_id"],)).fetchall()
    finally:
        con.close()
    assert logs == [("T2", "ADMIT", None), ("T1", "REJECT", "N-08")], f"投档日志不符：{logs}"


# ---------------------------------------------------------------- S04 边界分数
def test_s04_boundary_scores(empty_db):
    """G1、各梯度线、L 的线上线下一分：线上进对应档并被录取，599 低于 L 不进池。"""
    db = _build(
        empty_db,
        schools=[("A", "甲高中", "H", "越秀", 3, 0, 7),
                 ("C1", "第一初中", "J", "越秀", None, 0, None)],
        students=[("B720", "720", "C1", 720, 1), ("B719", "719", "C1", 719, 2),
                  ("B680", "680", "C1", 680, 3), ("B679", "679", "C1", 679, 4),
                  ("B640", "640", "C1", 640, 5), ("B639", "639", "C1", 639, 6),
                  ("B600", "600", "C1", 600, 7), ("B599", "599", "C1", 599, 8)],
        volunteers=[(s, 3, 1, "A") for s in
                    ("B720", "B719", "B680", "B679", "B640", "B639", "B600", "B599")],
        plans=[("A", 3, "TK", None, 7, 600)],
    )
    res = _run_and_compare(db, "S04-RUN", "manual_expect_s04.json", expect_rounds=4)
    assert res["admitted"] == 7

    con = _connect(db)
    try:
        grads = dict(con.execute(
            "SELECT student_id, grad_no FROM admission WHERE run_id=?", (res["run_id"],)))
    finally:
        con.close()
    assert grads == {"B720": 1, "B719": 2, "B680": 2, "B679": 3,
                     "B640": 3, "B639": 4, "B600": 4}, f"梯度档不符：{grads}"


# ---------------------------------------------------------------- S07 名额分配隔离
def test_s07_quota_isolation(empty_db):
    """C1 初中的 700 分挤不进 C2 的名额；C2 的 705 分单独在自己池子里录取。"""
    db = _build(
        empty_db,
        schools=[("H", "乙高中", "H", "海珠", 3, 0, 2),
                 ("C1", "第一初中", "J", "越秀", None, 0, None),
                 ("C2", "第二初中", "J", "海珠", None, 0, None)],
        students=[("a", "甲", "C1", 710, 1), ("b", "乙", "C1", 700, 2),
                  ("c", "丙", "C2", 705, 3)],
        volunteers=[("a", 2, 1, "H"), ("b", 2, 1, "H"), ("c", 2, 1, "H")],
        plans=[("H", 2, "MB", "C1", 1, 620), ("H", 2, "MB", "C2", 1, 620)],
    )
    res = _run_and_compare(db, "S07-RUN", "manual_expect_s07.json")
    assert res["admitted"] == 2


# ---------------------------------------------------------------- 预期文件体检
@pytest.mark.parametrize("name", ["manual_expect_s01.json", "manual_expect_s02.json",
                                  "manual_expect_s03.json", "manual_expect_s04.json",
                                  "manual_expect_s07.json"])
def test_scenario_expect_self_check(name):
    """预期文件自身自洽：计划录取数之和 = 明细条数 = 总人数，有效 = 初始 + 转入。"""
    exp = json.loads((EXPECT_DIR / name).read_text(encoding="utf-8"))["expected"]
    by_plan = {}
    for a in exp["admissions"]:
        by_plan[a["plan"]] = by_plan.get(a["plan"], 0) + 1
    assert sum(p["admitted"] for p in exp["plans"]) == len(exp["admissions"]) == exp["admitted_count"]
    for p in exp["plans"]:
        assert p["admitted"] == by_plan.get(p["plan"], 0), f"{jname(p)} 人数与明细不一致"
        assert p["eff"] == p["init"] + p["in"]
        assert p["remain"] == p["eff"] - p["admitted"]


def jname(p):
    return p["plan"]