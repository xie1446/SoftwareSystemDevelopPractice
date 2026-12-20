# -*- coding: utf-8 -*-
"""说明书 4.2 预检、4.7 原因码、4.8 重跑 的落地测试。

三条都是“说明书里写了、代码里必须有”的东西，靠本文件证明它们真的在跑：
- 预检 12 项全过 → 正常投档；控制线低于 L → 直接中止、一条录取都不生成；
- 原因码能从 N-01 走到 N-09，而不是只会写 N-01/N-10；
- 重跑必须是新运行（mode=2、rerun_of=原运行号），且结果与原运行逐项相同。
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine import precheck, reason            # noqa: E402
from engine.batch import continue_run, new_run, rerun, run_engine  # noqa: E402


def _con(db) -> sqlite3.Connection:
    con = sqlite3.connect(db)
    con.execute("PRAGMA foreign_keys = ON")
    return con


# ---------------------------------------------------------------- 4.2 预检
def test_precheck_baseline_all_pass(small_db):
    """干净的小数据集：12 项预检全部命中 0 行，没有阻塞项。"""
    con = _con(small_db)
    try:
        run_id = new_run(con, year=2027, ver=1, run_code="PRE-OK")
        items = precheck.run(con, year=2027, ver=1, run_id=run_id)
        con.rollback()
    finally:
        con.close()
    assert len(items) == 12, f"应为 12 项，实际 {len(items)}"
    assert [i.code for i in items] == [f"P-{n:02d}" for n in range(1, 13)]
    assert precheck.blocking(items) == [], \
        "基线不应有阻塞项：" + str([(i.code, i.rows) for i in items if not i.ok])


def test_precheck_blocks_when_ctrl_below_L(small_db):
    """二批控制线压到 L 以下：P-03 阻塞，运行中止，库里一条录取都没有。"""
    con = _con(small_db)
    try:
        con.execute("UPDATE sys_version SET ctrl_b2 = 590 WHERE year=2027 AND ver=1")
        res = run_engine(con, year=2027, ver=1, run_code="PRE-BAD")
        con.commit()
        status, remark = con.execute(
            "SELECT status, remark FROM sim_run WHERE run_id=?", (res["run_id"],)).fetchone()
        n_adm = con.execute("SELECT COUNT(*) FROM admission WHERE run_id=?",
                            (res["run_id"],)).fetchone()[0]
    finally:
        con.close()
    assert res["ok"] is False
    assert status == 3, f"预检不通过应置 status=3，实际 {status}"
    assert "P-03" in remark, f"remark 应写明 P-03，实际 {remark}"
    assert n_adm == 0, "预检失败不得产生录取记录"


def test_precheck_p08_sees_existing_admissions(small_db):
    """库里已经有上一次运行的明细：P-08 必须拦住，不能静默跑出 0 人录取。"""
    con = _con(small_db)
    try:
        first = run_engine(con, year=2027, ver=1, run_code="PRE-DUP")
        con.commit()
        # 不清理历史明细直接再跑一次：应当被预检挡下（视图是全表聚合口径）
        again = run_engine(con, year=2027, ver=1, run_code="PRE-DUP2")
        con.commit()
        items = precheck.run(con, year=2027, ver=1, run_id=first["run_id"])
    finally:
        con.close()
    p08 = next(i for i in items if i.code == "P-08")
    assert not p08.ok, "已有录取记录的库，P-08 应当不通过"
    assert again["ok"] is False and again["admitted"] == 0, "脏库上再跑应被挡住，而不是跑出 0 人录取"
    hit = [i["code"] for i in again["precheck"] if not i["ok"]]
    assert "P-08" in hit, f"阻塞项里应出现 P-08，实际 {hit}"


# ---------------------------------------------------------------- 4.7 原因码
def test_reason_codes_cover_the_table(small_db):
    """N-09 / N-01 / N-08 / N-04 / N-02 五个分支各走一遍。"""
    con = _con(small_db)
    try:
        res = run_engine(con, year=2027, ver=1, run_code="RSN")
        rid = res["run_id"]
        assert reason.judge(con, rid, "K01") == "N-09"      # 一批已录 → 前批已录取
        assert reason.judge(con, rid, "K16") == "N-01"      # 598 < L

        # 分数抬到 L 以上：志愿都在三批、计划没满 → 落到 N-08
        con.execute("UPDATE student SET total_score=700 WHERE student_id='K16'")
        assert reason.judge(con, rid, "K16") == "N-08"

        # 清掉全部志愿 → 只能是 N-04
        con.execute("DELETE FROM volunteer WHERE student_id='K16'")
        assert reason.judge(con, rid, "K16") == "N-04"

        # 加一条二批志愿，分数 605 低于该校子计划控制线 620 → N-02
        con.execute("UPDATE student SET total_score=605 WHERE student_id='K16'")
        con.execute("INSERT INTO volunteer (student_id, batch, vol_no, school_id)"
                    " VALUES ('K16', 2, 1, 'H1')")
        assert reason.judge(con, rid, "K16") == "N-02"
    finally:
        con.close()


# ---------------------------------------------------------------- 4.8 重跑
def test_rerun_creates_mode2_run_with_same_result(small_db):
    """重跑：新运行 mode=2、rerun_of 指向原运行，轮次/录取/账本与原运行一致。"""
    con = _con(small_db)
    try:
        first = run_engine(con, year=2027, ver=1, run_code="RR-A")
        con.commit()
        orig_id = first["run_id"]

        second = rerun(con, orig_id)
        con.commit()

        mode, rerun_of, param_json, status = con.execute(
            "SELECT mode, rerun_of, param_json, status FROM sim_run WHERE run_id=?",
            (second["run_id"],)).fetchone()
        orig_param = con.execute("SELECT param_json FROM sim_run WHERE run_id=?",
                                 (orig_id,)).fetchone()[0]
        n_runs = con.execute("SELECT COUNT(*) FROM sim_run").fetchone()[0]
    finally:
        con.close()

    assert mode == 2, "重跑出来的运行 mode 应为 2"
    assert rerun_of == orig_id, "rerun_of 应指向原运行号"
    assert param_json == orig_param, "参数快照应照抄原运行（4.8）"
    assert status == 2, "重跑应正常完成"
    assert n_runs == 2, "sim_run 里应保留原运行与重跑两条记录"
    assert second["rounds"] == first["rounds"] == 14
    assert second["admitted"] == first["admitted"] == 15
    assert second["totals"] == first["totals"]


def test_rerun_rejects_unfinished_run(small_db):
    """没跑完的运行不给重跑（4.8 的断言）。"""
    con = _con(small_db)
    try:
        run_id = new_run(con, year=2027, ver=1, run_code="RR-PENDING")
        con.commit()
        with pytest.raises(RuntimeError, match="只能重跑已完成的运行"):
            rerun(con, run_id)
    finally:
        con.close()


def test_zz_plan_ctrl_line_blocks_under_threshold(small_db):
    """自主招生计划级 ctrl_line 高于考生分数时，即使高于全市 ctrl_b1 与 L，也不得在第一批录取。"""
    con = _con(small_db)
    try:
        con.execute("UPDATE plan SET ctrl_line=760 WHERE school_id='H1' AND batch=1")
        res = run_engine(con, year=2027, ver=1, run_code="ZZ-LINE", scope=1)
        con.commit()
    finally:
        con.close()
    assert res["ok"] is True
    assert res["admitted"] == 0
    assert all(c["ok"] for c in res["checks"])


def test_continue_run_four_steps_equals_full_run(small_db):
    """引擎级分批连续衔接（1 -> 2+结转 -> 3 -> 4）最终录取与完整运行一致。"""
    con = _con(small_db)
    try:
        r1 = run_engine(con, year=2027, ver=1, run_code="C-B1", scope=1)
        r2 = continue_run(con, year=2027, ver=1, run_code="C-B2", scope=2, prev_run_id=r1["run_id"])
        r3 = continue_run(con, year=2027, ver=1, run_code="C-B3", scope=3, prev_run_id=r2["run_id"])
        r4 = continue_run(con, year=2027, ver=1, run_code="C-B4", scope=4, prev_run_id=r3["run_id"])
        con.commit()
    finally:
        con.close()
    assert r1["ok"] and r1["admitted"] == 1
    assert r2["ok"] and r2["admitted"] == 8 and r2["totals"]["tin"] == 7
    assert r3["ok"] and r3["admitted"] == 14 and r3["totals"]["tin"] == 7
    assert r4["ok"] and r4["admitted"] == 15 and r4["totals"]["remain"] == 19
    assert all(c["ok"] for c in r4["checks"])