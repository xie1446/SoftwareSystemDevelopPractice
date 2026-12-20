# -*- coding: utf-8 -*-
"""第二轮审计修复回归：作废考生、停用计划统计口径、非法续跑、单库单版本、
数据哈希参数、学校冻结、CSV 严格编码/无效原因、结果对象与生成器现实性。"""
from __future__ import annotations

import sqlite3

import pytest

from conftest import run_once
from app import engine_adapter as engine
from app.core.errors import AppError
from app.services import import_service


def _db(db_path):
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


def test_disabled_student_not_admitted_and_excluded_from_stats(client, db_path):
    con = _db(db_path)
    try:
        con.execute("UPDATE student SET status=0 WHERE student_id='K01'")
        con.commit()
    finally:
        con.close()
    r = run_once(client, run_code="DISABLED-STU-1")
    assert r.status_code == 201, r.text
    data = r.json()
    assert all(c["ok"] for c in data["checks"])
    rid = data["run_id"]
    con = _db(db_path)
    try:
        assert con.execute(
            "SELECT COUNT(*) FROM admission WHERE run_id=? AND student_id='K01'", (rid,)
        ).fetchone()[0] == 0
    finally:
        con.close()
    res = client.get(f"/api/runs/{rid}/result").json()
    assert all(x["student_id"] != "K01" for x in res["details"])
    assert all(x["student_id"] != "K01" for x in res["unadmitted"])
    assert data["totals"]["admitted"] + len(res["unadmitted"]) == 15
    ov = client.get(f"/api/stats/overview?run_id={rid}").json()
    assert ov["students"] == 15
    assert ov["admitted"] + ov["unadmitted"] == 15


def test_disabled_plan_statistics_use_active_single_caliber(client, db_path):
    con = _db(db_path)
    try:
        pid = con.execute("SELECT plan_id FROM plan WHERE school_id='H1' AND batch=1").fetchone()[0]
    finally:
        con.close()
    r = client.put(f"/api/plans/{pid}", json={"status": 0})
    assert r.status_code == 200 and r.json()["status"] == 0
    run = run_once(client, run_code="DISABLED-PLAN-STAT-1")
    assert run.status_code == 201, run.text
    data = run.json()
    rid = data["run_id"]
    assert data["totals"]["plans"] == 10
    assert all(c["ok"] for c in data["checks"])
    ov = client.get(f"/api/stats/overview?run_id={rid}").json()
    assert ov["plans"] == 10 and ov["init_quota"] == 33
    assert ov["eff_quota"] == ov["admitted"] + ov["remain"]
    stats_plans = client.get(f"/api/stats/plans?run_id={rid}").json()["items"]
    assert len(stats_plans) == 10 and all(p["plan_id"] != pid for p in stats_plans)
    assert sum(p["eff_quota"] for p in stats_plans) == ov["eff_quota"]
    summary = client.get(f"/api/runs/{rid}/result").json()["summary"]
    assert sum(x["eff_quota"] for x in summary) == ov["eff_quota"]
    assert sum(x["admitted"] for x in summary) == ov["admitted"]
    export_lines = client.get(f"/api/exports/summary?run_id={rid}").content.decode(
        "utf-8-sig").splitlines()
    import csv as _csv
    export_rows = list(_csv.DictReader(export_lines[1:]))
    assert sum(int(x["eff_quota"]) for x in export_rows) == ov["eff_quota"]
    con = _db(db_path)
    try:
        assert con.execute("SELECT IFNULL(SUM(eff_quota),0) FROM v_result_summary").fetchone()[0] == ov["eff_quota"]
        for row in con.execute("SELECT booked_remain, remain FROM v_plan_quota"):
            assert row["booked_remain"] == row["remain"]
        # 停用计划仍保留在管理列表中，便于恢复/追溯
        listed = client.get("/api/plans", params={"year": 2027, "ver": 1}).json()["items"]
        assert any(p["plan_id"] == pid and p["status"] == 0 for p in listed)
    finally:
        con.close()


def test_invalid_continue_sequence_does_not_leave_running_row(client, db_path):
    r1 = client.post("/api/runs", json={
        "year": 2027, "ver": 1, "run_code": "SEQ-B1", "scope": 1})
    assert r1.status_code == 201, r1.text
    first_id = r1.json()["run_id"]
    rbad = client.post("/api/runs", json={
        "year": 2027, "ver": 1, "run_code": "SEQ-BAD", "scope": 3, "continue_from": first_id})
    assert rbad.status_code == 409 and rbad.json()["code"] == "E-RUN-SEQUENCE", rbad.text
    con = _db(db_path)
    try:
        assert con.execute("SELECT COUNT(*) FROM sim_run WHERE status=1").fetchone()[0] == 0
    finally:
        con.close()
    r2 = client.post("/api/runs", json={
        "year": 2027, "ver": 1, "run_code": "SEQ-B2", "scope": 2, "continue_from": first_id})
    assert r2.status_code == 201, r2.text
    assert r2.json()["admitted"] == 8


def test_single_version_per_database_enforced(client, db_path):
    r = client.post("/api/meta/versions", json={
        "year": 2028, "ver": 1, "base_l": 600, "base_g1": 720, "grad_step": 40})
    assert r.status_code == 409 and r.json()["code"] == "E-CONFLICT"
    con = _db(db_path)
    try:
        assert con.execute("SELECT COUNT(*) FROM sys_version").fetchone()[0] == 1
    finally:
        con.close()


def test_data_hash_covers_version_params_and_plan_parent_rejected(client, db_path):
    before = client.get("/api/meta/versions/2027/1").json()["data_hash"]
    r = client.put("/api/meta/versions/2027/1", json={
        "base_l": 601, "base_g1": 720, "grad_step": 40, "grad_cnt": 3,
        "ctrl_b1": 601, "ctrl_b2": 601, "ctrl_b3": 601, "ctrl_b4": 601})
    assert r.status_code == 200, r.text
    after = client.get("/api/meta/versions/2027/1").json()["data_hash"]
    con = _db(db_path)
    try:
        assert after and after != before
        assert after == engine.data_hash(con, year=2027, ver=1)
    finally:
        con.close()
    # 新增学校后尝试带 parent_id 建计划：扁平模型必须拒绝非空 parent_id
    r = client.post("/api/schools", json={
        "school_id": "H94", "school_name": "父计划测试校", "school_type": "H",
        "district": "测试区", "recv_batch": 4, "zz_flag": 0, "total_quota": 4})
    assert r.status_code == 201, r.text
    r = client.post("/api/plans", json={
        "year": 2027, "ver": 1, "school_id": "H94", "batch": 4, "category": "TK",
        "init_quota": 4, "ctrl_line": 601, "parent_id": 1})
    assert r.status_code in (400, 422) and r.json()["code"] == "E-VAL-001"


def test_school_result_returns_school_object_and_import_guards(client, db_path):
    rid = run_once(client, run_code="SCHOOL-OBJ-1").json()["run_id"]
    data = client.get("/api/schools/H1/result", params={"run_id": rid}).json()
    assert data["school"]["school_id"] == "H1" and data["school"]["school_name"] == "华越中学"

    # 运行完成后学校 CSV 导入同样受输入冻结约束
    csv_bytes = ("school_id,school_name,school_type,district,recv_batch,zz_flag,total_quota\n"
                 "H93,冻结测试校,H,测试区,4,0,4\n").encode("utf-8-sig")
    con = _db(db_path)
    try:
        with pytest.raises(AppError) as ei:
            import_service.import_csv(con, "school", "school.csv", csv_bytes)
        assert ei.value.code == "E-CONFLICT"
    finally:
        con.close()

    # 非法 UTF-8 字节不得被静默替换
    bad_bytes = b"student_id,name,junior_id,total_score,tie_no,year,ver\nT99,\xff\xfe,C1,650,9,2027,1\n"
    con = _db(db_path)
    try:
        with pytest.raises(AppError) as ei2:
            import_service.import_csv(con, "student", "bad.csv", bad_bytes)
        assert ei2.value.code == "E-IMP-BLOCK"
        err = ei2.value.detail["report"]["blocking"][0]
        assert err["field"] == "encoding"
    finally:
        con.close()


def test_batch2_import_without_subplan_records_n05(client, db_path):
    r = client.post("/api/schools", json={
        "school_id": "H92", "school_name": "无二批子计划高中", "school_type": "H",
        "district": "测试区", "recv_batch": 3, "zz_flag": 0, "total_quota": 0})
    assert r.status_code == 201, r.text
    csv_bytes = "student_id,batch,vol_no,school_id\nK01,2,1,H92\n".encode("utf-8-sig")
    con = _db(db_path)
    try:
        report = import_service.import_csv(con, "volunteer", "vol.csv", csv_bytes)
        assert report["imported"] == 1 and report["warnings"]
        row = con.execute(
            "SELECT invalid_reason FROM volunteer WHERE student_id='K01' AND batch=2").fetchone()
        assert row["invalid_reason"] == "N-05"
    finally:
        con.close()


def test_experiment_rejects_ineligible_school_volunteer(client):
    rid = run_once(client, run_code="EXP-VALIDATE-1").json()["run_id"]
    r = client.post("/api/experiments", json={
        "base_run_id": rid, "student_id": "K01",
        "volunteers": [{"batch": 3, "vol_no": 1, "school_id": "H4"}]})
    assert r.status_code in (400, 422) and r.json()["code"] == "E-VAL-001"
    r2 = client.post("/api/experiments", json={
        "base_run_id": rid, "student_id": "K01",
        "volunteers": [{"batch": 3, "vol_no": 1, "school_id": "NO_SUCH"}]})
    assert r2.status_code in (400, 422) and r2.json()["code"] == "E-VAL-001"


def test_generator_qualified_students_and_tie_randomization(tmp_path):
    from scripts import gen_bigdata
    out = tmp_path / "g_real.db"
    gen_bigdata.build(out, n_stu=1200, n_high=30, n_jun=20, seed=7)
    con = sqlite3.connect(out)
    con.row_factory = sqlite3.Row
    try:
        zz_total = con.execute("SELECT COUNT(*) FROM zz_qualification").fetchone()[0]
        zz_students = con.execute(
            "SELECT COUNT(DISTINCT student_id) FROM zz_qualification").fetchone()[0]
        assert zz_total > 0 and zz_total == zz_students
        assert con.execute(
            "SELECT COUNT(*) FROM (SELECT student_id FROM zz_qualification"
            " GROUP BY student_id HAVING COUNT(*) > 1)").fetchone()[0] == 0
        target_schools = con.execute(
            "SELECT COUNT(DISTINCT v.school_id) FROM volunteer v"
            " JOIN zz_qualification z ON z.student_id=v.student_id"
            " WHERE v.batch=1 AND v.school_id=z.school_id").fetchone()[0]
        zz_schools = con.execute(
            "SELECT COUNT(DISTINCT z.school_id) FROM zz_qualification z").fetchone()[0]
        assert target_schools == zz_schools and zz_schools >= 2
        # 同分内 tie_no 随机分配：同分考生按 student_id 排序后的 tie_no 不应完全递增
        same = con.execute(
            "SELECT total_score, COUNT(*) n FROM student GROUP BY total_score"
            " HAVING n >= 10 ORDER BY n DESC LIMIT 1").fetchone()
        assert same is not None
        ties = [r[0] for r in con.execute(
            "SELECT tie_no FROM student WHERE total_score=? ORDER BY student_id",
            (same["total_score"],))]
        assert len(set(ties)) == len(ties)
        assert ties != sorted(ties)
    finally:
        con.close()