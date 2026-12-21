# -*- coding: utf-8 -*-
"""第四轮独立审计修复回归：
计划唯一键（R-PL-06）、完成运行 data_hash 冻结、续跑/重跑快照哈希、作废考生批量判码一致性、
初中视图 other_batches 口径、实验汇总末位考生姓名与同一计划志愿变化识别。"""
from __future__ import annotations

import sqlite3

import pytest

from conftest import run_once
from app.core import db
from app.services import experiment_service, snapshot_store
from engine import reason as reason_engine


def test_plan_unique_key_non_mb(client):
    r = client.post("/api/schools", json={
        "school_id": "H98", "school_name": "唯一键测试校", "school_type": "H",
        "district": "测试区", "recv_batch": 3, "zz_flag": 0, "total_quota": 4})
    assert r.status_code == 201, r.text
    r = client.post("/api/plans", json={
        "year": 2027, "ver": 1, "school_id": "H98", "batch": 3, "category": "TK",
        "init_quota": 4, "ctrl_line": 600})
    assert r.status_code == 201, r.text
    dup = client.post("/api/plans", json={
        "year": 2027, "ver": 1, "school_id": "H98", "batch": 3, "category": "TK",
        "init_quota": 0, "ctrl_line": 600})
    assert dup.status_code == 409 and dup.json()["code"] == "E-CONFLICT", dup.text
    assert "计划已存在" in dup.json()["message"]
    # 一/三/四批计划 junior_id 为 NULL，应用层必须按同一唯一键给出可读冲突
    dup1 = client.post("/api/plans", json={
        "year": 2027, "ver": 1, "school_id": "H1", "batch": 1, "category": "ZZ",
        "init_quota": 0, "ctrl_line": 600})
    assert dup1.status_code == 409 and dup1.json()["code"] == "E-CONFLICT", dup1.text
    assert "计划已存在" in dup1.json()["message"]


def test_active_run_data_hash_frozen_after_plan_disable(client, db_path):
    rid = run_once(client, run_code="HASH-FREEZE-1").json()["run_id"]
    before = client.get(f"/api/runs/{rid}").json()["run"]["data_hash"]
    assert before
    plans = client.get("/api/stats/plans", params={"run_id": rid}).json()["items"]
    pid = next(p["plan_id"] for p in plans if p["admitted"] > 0)
    r = client.put(f"/api/plans/{pid}", json={"status": 0})
    assert r.status_code == 200, r.text

    con = sqlite3.connect(db_path)
    try:
        main_hash = con.execute(
            "SELECT data_hash FROM sys_version WHERE year=2027 AND ver=1").fetchone()[0]
    finally:
        con.close()
    assert main_hash and main_hash != before

    after = client.get(f"/api/runs/{rid}").json()["run"]["data_hash"]
    assert after == before
    listed = client.get("/api/runs", params={"size": 20}).json()["items"]
    item = next(x for x in listed if x["run_id"] == rid)
    assert item["data_hash"] == before


def test_judge_many_matches_judge_for_disabled_student(client, db_path):
    rid = run_once(client, run_code="REASON-DISABLED-1").json()["run_id"]
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        row = con.execute(
            "SELECT s.student_id FROM student s WHERE s.status=1 AND NOT EXISTS"
            " (SELECT 1 FROM admission a WHERE a.run_id=? AND a.student_id=s.student_id)"
            " LIMIT 1", (rid,)).fetchone()
        assert row is not None
        sid = row["student_id"]
        con.execute("UPDATE student SET status=0 WHERE student_id=?", (sid,))
        con.commit()
        with pytest.raises(LookupError):
            reason_engine.judge(con, rid, sid)
        with pytest.raises(LookupError):
            reason_engine.judge_many(con, rid, [sid])
    finally:
        con.close()


def test_rerun_rejects_tampered_input_snapshot(client, db_path):
    rid = run_once(client, run_code="SNAP-TAMPER-1").json()["run_id"]
    con = db.connect(db_path)
    try:
        snap_path = snapshot_store.input_snapshot_db_path(con, rid)
    finally:
        con.close()
    assert snap_path is not None and snap_path.exists()
    snap = sqlite3.connect(snap_path)
    try:
        snap.execute("UPDATE student SET total_score = total_score + 1 WHERE student_id='K01'")
        snap.commit()
    finally:
        snap.close()
    r = client.post(f"/api/runs/{rid}/rerun")
    assert r.status_code == 409 and r.json()["code"] == "E-RUN-HASH", r.text
    # 原运行及其结果不受失败重跑影响
    assert client.get(f"/api/runs/{rid}/result").status_code == 200


def test_junior_other_batches_independent_of_batch_filter(client):
    rid = run_once(client, run_code="JUNIOR-OTHER-1").json()["run_id"]
    full = client.get("/api/juniors/C1/result", params={"run_id": rid}).json()
    only2 = client.get("/api/juniors/C1/result",
                       params={"run_id": rid, "batch": 2}).json()
    assert full["other_batches"]
    assert only2["other_batches"] == full["other_batches"]
    assert all(x["batch"] == 2 for x in only2["admissions"])


def test_experiment_summary_uses_student_name(client, db_path):
    run_once(client, run_code="EXP-SUMMARY-1")
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        base = con.execute("SELECT year, ver FROM sim_run WHERE run_code=?", ("EXP-SUMMARY-1",)).fetchone()
        summary = experiment_service._summary_map(con, base)
        names = {r[0] for r in con.execute("SELECT name FROM student")}
        ids = {r[0] for r in con.execute("SELECT student_id FROM student")}
        assert summary
        for row in summary.values():
            if row["admitted"]:
                assert row["last_student"] in names
                assert row["last_student_id"] in ids
            else:
                assert row["last_student"] == "无"
                assert row["last_student_id"] == "无"
    finally:
        con.close()


def test_experiment_batch2_requires_subplan_for_student_junior(client):
    r = client.post("/api/schools", json={
        "school_id": "H93", "school_name": "仅C2子计划高中", "school_type": "H",
        "district": "测试区", "recv_batch": 3, "zz_flag": 0, "total_quota": 4})
    assert r.status_code == 201, r.text
    r = client.post("/api/plans", json={
        "year": 2027, "ver": 1, "school_id": "H93", "batch": 2, "category": "MB",
        "junior_id": "C2", "init_quota": 4, "ctrl_line": 600})
    assert r.status_code == 201, r.text
    rid = run_once(client, run_code="EXP-SUBPLAN-1").json()["run_id"]
    # K01 属于 C1；H93 只有 C2 子计划，对照实验不得把无子计划志愿当作合法调整
    exp = client.post("/api/experiments", json={
        "base_run_id": rid, "student_id": "K01",
        "volunteers": [{"batch": 2, "vol_no": 1, "school_id": "H93"}]})
    assert exp.status_code in (400, 422) and exp.json()["code"] == "E-VAL-001", exp.text