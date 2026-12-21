# -*- coding: utf-8 -*-
"""本轮引擎/生成器修复测试：梯度参数、可调档数、第四批计划、日志余额连续。"""
from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from engine import batch, check, precheck
from engine.batch import run_engine
from engine.candidate import fetch_candidates, grad_bounds, grad_of, validate_params
from scripts import gen_bigdata


def test_validate_params_and_grad_bounds_7_bands():
    assert validate_params(492, 712, 40) == 6
    assert validate_params(492, 712, 40, 6) == 6
    assert validate_params(500, 650, 40, 4) == 4
    for args in [(0, 720, 40), (600, 600, 40), (600, 720, 0)]:
        with pytest.raises(ValueError) as ei:
            validate_params(*args)
        assert "PARAM_INVALID" in str(ei.value)
    with pytest.raises(ValueError) as ei:
        validate_params(492, 712, 40, 4)
    assert "PARAM_INVALID" in str(ei.value)
    # 7 档：K=6 -> 1..7，最后档必须覆盖到 L
    assert grad_of(712, 492, 712, 40) == 1
    assert grad_of(711, 492, 712, 40) == 2
    assert grad_of(492, 492, 712, 40) == 7
    assert grad_of(491, 492, 712, 40) is None
    assert grad_bounds(7, 492, 712, 40) == (492, 511)
    with pytest.raises(ValueError):
        grad_bounds(8, 492, 712, 40)


def test_ck_adm_grad_accepts_any_positive_grade(empty_db):
    con = sqlite3.connect(empty_db)
    try:
        con.execute(
            "INSERT INTO admission (run_id, student_id, plan_id, batch, grad_no, vol_no,"
            " seq_no, total_score, tie_no) VALUES (1,'S1',1,1,5,1,1,700,1)")
        con.execute(
            "INSERT INTO admission (run_id, student_id, plan_id, batch, grad_no, vol_no,"
            " seq_no, total_score, tie_no) VALUES (1,'S2',1,1,6,1,2,690,2)")
        with pytest.raises(sqlite3.IntegrityError):
            con.execute(
                "INSERT INTO admission (run_id, student_id, plan_id, batch, grad_no, vol_no,"
                " seq_no, total_score, tie_no) VALUES (1,'S3',1,1,0,1,3,680,3)")
    finally:
        con.close()


def test_gen_bigdata_7_bands_and_plan_constraints(tmp_path):
    out = tmp_path / "big7.db"
    c = gen_bigdata.build(out, 240, 8, 16, 2027, base_l=492, base_g1=712,
                          grad_step=40)
    assert c["grad_cnt"] == 6 and c["bands"] == 7
    con = sqlite3.connect(out)
    con.row_factory = sqlite3.Row
    try:
        ver = con.execute("SELECT * FROM sys_version WHERE year=2027 AND ver=1").fetchone()
        assert (ver["base_l"], ver["base_g1"], ver["grad_step"], ver["grad_cnt"]) == (492, 712, 40, 6)
        assert ver["ctrl_b1"] == ver["ctrl_b2"] == ver["ctrl_b3"] == ver["ctrl_b4"] == 492
        assert ver["data_hash"]
        # 第四批高中：zz=0，只允许第四批计划
        p4 = con.execute("SELECT school_id FROM school WHERE school_type='H' AND recv_batch=4").fetchall()
        assert p4
        for r in p4:
            assert con.execute("SELECT zz_flag FROM school WHERE school_id=?", (r[0],)).fetchone()[0] == 0
            assert con.execute("SELECT COUNT(*) FROM plan WHERE school_id=? AND batch<4", (r[0],)).fetchone()[0] == 0
            assert con.execute("SELECT IFNULL(SUM(init_quota),0) FROM plan WHERE school_id=? AND batch=4",
                               (r[0],)).fetchone()[0] == con.execute(
                "SELECT total_quota FROM school WHERE school_id=?", (r[0],)).fetchone()[0]
        # 第三批高中切分：自招 floor(total*10%)、二批 floor(total*50%)、三批剩余，子计划合计=二批
        for s in con.execute("SELECT * FROM school WHERE school_type='H' AND recv_batch=3").fetchall():
            total = s["total_quota"]
            q1 = con.execute("SELECT IFNULL(SUM(init_quota),0) FROM plan WHERE school_id=? AND batch=1",
                             (s["school_id"],)).fetchone()[0]
            q2 = con.execute("SELECT IFNULL(SUM(init_quota),0) FROM plan WHERE school_id=? AND batch=2",
                             (s["school_id"],)).fetchone()[0]
            q3 = con.execute("SELECT IFNULL(SUM(init_quota),0) FROM plan WHERE school_id=? AND batch=3",
                             (s["school_id"],)).fetchone()[0]
            assert q1 == (total * 10 // 100 if s["zz_flag"] == 1 else 0)
            assert q2 == total * 50 // 100
            assert q3 == total - q1 - q2 and q3 > 0
            assert con.execute("SELECT COUNT(*) FROM plan WHERE school_id=? AND batch=4",
                               (s["school_id"],)).fetchone()[0] == 0
            assert con.execute("SELECT COUNT(*) FROM plan WHERE school_id=? AND batch=2 AND category='MB'",
                               (s["school_id"],)).fetchone()[0] >= 1
        items = precheck.run(con, year=2027, ver=1, run_id=-1)
        assert not precheck.blocking(items), [(i.code, i.rows) for i in items if not i.ok]
        # 7 档库可直接跑引擎，录取梯度可超过 4
        res = run_engine(con, year=2027, ver=1, run_code="BIG7-R01")
        con.commit()
        assert res["ok"]
        max_grad = con.execute("SELECT MAX(grad_no) FROM admission").fetchone()[0]
        assert max_grad is not None
    finally:
        con.close()


def test_gen_bigdata_5_bands_and_invalid_params(tmp_path):
    out = tmp_path / "big5.db"
    c = gen_bigdata.build(out, 120, 5, 10, 2027, base_l=500, base_g1=650, grad_step=40, grad_cnt=4)
    assert c["grad_cnt"] == 4 and c["bands"] == 5
    with pytest.raises(ValueError) as ei:
        gen_bigdata.build(tmp_path / "bad.db", 50, 3, 5, 2027, base_l=500, base_g1=620,
                          grad_step=40, grad_cnt=9)
    assert "PARAM_INVALID" in str(ei.value) or "K 必须" in str(ei.value)


def test_small_engine_quota_before_logs_continuous(small_db):
    con = sqlite3.connect(small_db)
    con.row_factory = sqlite3.Row
    try:
        res = run_engine(con, year=2027, ver=1, run_code="LOG-R01")
        con.commit()
        assert res["ok"]
        bad = con.execute(
            "SELECT COUNT(*) FROM bid_log WHERE action='ADMIT' AND quota_before <> quota_after+1"
        ).fetchone()[0]
        assert bad == 0
        logs = con.execute(
            "SELECT plan_id, quota_before, quota_after FROM bid_log ORDER BY plan_id, log_id"
        ).fetchall()
        prev = {}
        for row in logs:
            if row["plan_id"] in prev:
                assert row["quota_before"] == prev[row["plan_id"]], dict(row)
            prev[row["plan_id"]] = row["quota_after"]
        # 第四批高中不得在一二批计划/录取中出现
        assert con.execute(
            "SELECT COUNT(*) FROM plan p JOIN school s ON s.school_id=p.school_id"
            " WHERE s.recv_batch=4 AND p.batch IN (1,2)").fetchone()[0] == 0
        assert con.execute(
            "SELECT COUNT(*) FROM admission a JOIN plan p ON p.plan_id=a.plan_id"
            " JOIN school s ON s.school_id=p.school_id WHERE s.recv_batch=4 AND a.batch IN (1,2)"
        ).fetchone()[0] == 0
    finally:
        con.close()


def test_ctrl_b_fields_do_not_raise_plan_threshold(small_db):
    con = sqlite3.connect(small_db)
    try:
        r1 = run_engine(con, year=2027, ver=1, run_code="CTRL-R01")
        con.commit()
        adm1 = con.execute(
            "SELECT student_id, plan_id FROM admission ORDER BY student_id").fetchall()
        con.execute("DELETE FROM admission")
        con.execute("DELETE FROM bid_log")
        con.execute("DELETE FROM transfer_log")
        con.execute("DELETE FROM sim_run")
        con.execute("UPDATE sys_version SET ctrl_b1=800, ctrl_b2=800, ctrl_b3=800, ctrl_b4=800")
        con.commit()
        r2 = run_engine(con, year=2027, ver=1, run_code="CTRL-R02")
        con.commit()
        adm2 = con.execute(
            "SELECT student_id, plan_id FROM admission ORDER BY student_id").fetchall()
        assert r1["admitted"] == r2["admitted"]
        assert adm1 == adm2
    finally:
        con.close()


def test_round_candidates_match_per_plan_queries(small_db, monkeypatch):
    # 在实际投档的每一轮写入前，用原单计划查询逐项核对名单和先后顺序。
    fetch_round = batch.fetch_round_candidates

    def compare(con, *, plans_by_key, **params):
        grouped = fetch_round(con, plans_by_key=plans_by_key, **params)
        expected = {}
        for (school, junior), (plan_id, ctrl) in plans_by_key.items():
            rows = fetch_candidates(con, school_id=school, junior_id=junior,
                                    ctrl_line=ctrl, **params)
            if rows:
                expected[plan_id] = rows
        assert grouped == expected
        return grouped

    monkeypatch.setattr(batch, "fetch_round_candidates", compare)
    with closing(sqlite3.connect(small_db)) as con:
        assert run_engine(con, year=2027, ver=1, run_code="round-order")["ok"]


def test_one_candidate_query_per_round(small_db):
    # 样例有四个梯度，二至四批各有 3、6、6 个志愿，查询次数与计划数无关。
    queries = []

    def count_query(sql):
        if "NOT EXISTS" in sql and "admission a" in sql and "volunteer v" in sql:
            queries.append(sql)

    with closing(sqlite3.connect(small_db)) as con:
        con.set_trace_callback(count_query)
        assert run_engine(con, year=2027, ver=1, run_code="round-count")["ok"]
    assert len(queries) == 4 * (3 + 6 + 6)


@pytest.fixture
def mixed_versions(small_db):
    with closing(sqlite3.connect(small_db)) as con:
        con.execute("PRAGMA foreign_keys = ON")
        # 共用学校，分别建立同年度另一版本、另一年度同版本。
        con.executemany(
            "INSERT INTO sys_version (year, ver, base_l, base_g1, grad_step, grad_cnt,"
            " ctrl_b1, ctrl_b2, ctrl_b3, ctrl_b4, status)"
            " SELECT ?, ?, base_l, base_g1, grad_step, grad_cnt,"
            " ctrl_b1, ctrl_b2, ctrl_b3, ctrl_b4, status FROM sys_version WHERE year=2027 AND ver=1",
            [(2027, 2), (2028, 1)])
        yield con


@pytest.mark.parametrize("year, ver", [(2027, 2), (2028, 1)])
def test_only_current_students_bid(mixed_versions, year, ver):
    con = mixed_versions
    # 保留自招资格与志愿，分别移走自招第一名和二、三、四批的考生。
    con.execute("UPDATE student SET year=?, ver=? WHERE student_id IN ('K01','K03','K05','K15')",
                (year, ver))
    result = run_engine(con, year=2027, ver=1, run_code="only-current")
    assert result["ok"]
    assert con.execute("SELECT student_id FROM admission WHERE batch=1").fetchall() == [("K02",)]
    assert not con.execute(
        "SELECT student_id FROM bid_log WHERE student_id IN ('K01','K03','K05','K15')").fetchall()


def test_shared_schools_across_versions(mixed_versions):
    con = mixed_versions
    # 两版计划指向同一高中，运行 V2 时只核对 V2 的名额和录取。
    con.execute("INSERT INTO plan (year, ver, school_id, batch, category, junior_id, init_quota, ctrl_line)"
                " SELECT year, 2, school_id, batch, category, junior_id, init_quota, ctrl_line FROM plan")
    con.execute("UPDATE student SET ver=2 WHERE student_id='K01'")
    result = run_engine(con, year=2027, ver=2, run_code="version-two")
    assert result["ok"], result["checks"]
    assert con.execute("SELECT student_id FROM admission").fetchall() == [("K01",)]


@pytest.mark.parametrize("fault", [
    "UPDATE student SET ver=2 WHERE student_id='K01'",
    "UPDATE plan SET year=2028 WHERE batch=1",
])
def test_c3_rejects_wrong_version(mixed_versions, fault):
    con = mixed_versions
    result = run_engine(con, year=2027, ver=1, run_code="check-version")
    assert result["ok"]
    con.execute(fault)
    assert not check.check_c3(con, result["run_id"]).ok


def test_check_rejects_cross_version_transfer(mixed_versions):
    con = mixed_versions
    result = run_engine(con, year=2027, ver=1, run_code="transfer-version")
    assert result["ok"]
    con.execute("UPDATE plan SET ver=2 WHERE plan_id IN (SELECT from_plan_id FROM transfer_log)")
    failed = {item.code for item in check.verify(con, result["run_id"]) if not item.ok}
    assert {"C4-计划", "C4-学校"} <= failed
