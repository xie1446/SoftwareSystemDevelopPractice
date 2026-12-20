# -*- coding: utf-8 -*-
"""第三轮审计修复回归：作废考生详情/实验、志愿无效原因刷新、结果批次校验、
原因分页上限、健康检查与错误信息脱敏、同分序号重复可读冲突。"""
from __future__ import annotations

import os
import sqlite3

from conftest import run_once
from app.api.routers import data as data_router


def _db(db_path):
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


def test_disabled_student_track_and_experiment_safe(client, db_path):
    con = _db(db_path)
    try:
        con.execute("UPDATE student SET status=0 WHERE student_id='K16'")
        con.commit()
    finally:
        con.close()
    rid = run_once(client, run_code="DISABLED-TRACK-1").json()["run_id"]

    # 作废考生仍可查看轨迹，但不得因 judge 无有效记录而 500
    track = client.get(f"/api/students/K16/track?run_id={rid}")
    assert track.status_code == 200, track.text
    body = track.json()
    assert body["final"] == "UNADMITTED" and body["final_reason"] is None

    # 作废考生不能作为实验对象
    bad = client.post("/api/experiments", json={
        "base_run_id": rid, "student_id": "K16", "volunteers": []})
    assert bad.status_code in (400, 422) and bad.json()["code"] == "E-VAL-001", bad.text

    # 实验库内存在作废考生时，其他有效考生的对照实验必须正常完成
    k01_vols = client.get("/api/volunteers", params={"student_id": "K01"}).json()["items"]
    payload = [{"batch": v["batch"], "vol_no": v["vol_no"], "school_id": v["school_id"]}
               for v in k01_vols]
    exp = client.post("/api/experiments", json={
        "base_run_id": rid, "student_id": "K01", "volunteers": payload})
    assert exp.status_code == 201, exp.text
    report = exp.json()
    assert report["after"]["total_admitted"] >= 0
    assert "new_run_id" in report and report["db"].endswith(".db")


def test_update_volunteer_clears_stale_n05_and_plan_ctrl_null_defaults(client):
    # H9 只建一个面向 C2 的二批子计划；K01 属于 C1，填报 H9 应仅记 N-05 而非无效
    school = client.post("/api/schools", json={
        "school_id": "H9", "school_name": "新增三批高中", "school_type": "H",
        "recv_batch": 3, "zz_flag": 0, "total_quota": 4})
    assert school.status_code == 201, school.text
    plan2 = client.post("/api/plans", json={
        "year": 2027, "ver": 1, "school_id": "H9", "batch": 2, "category": "MB",
        "junior_id": "C2", "init_quota": 4, "ctrl_line": None})
    assert plan2.status_code == 201, plan2.text
    assert plan2.json()["ctrl_line"] == 600  # 显式 null 回退当前 L
    plan3 = client.post("/api/plans", json={
        "year": 2027, "ver": 1, "school_id": "H9", "batch": 3, "category": "TK",
        "init_quota": 0, "ctrl_line": None})
    assert plan3.status_code == 201, plan3.text
    assert plan3.json()["ctrl_line"] == 600

    created = client.post("/api/volunteers", json={
        "student_id": "K01", "batch": 2, "vol_no": 1, "school_id": "H9"})
    assert created.status_code == 201, created.text
    assert created.json()["invalid_reason"] == "N-05"

    updated = client.put("/api/volunteers/K01/2/1", json={"school_id": "H1"})
    assert updated.status_code == 200, updated.text
    assert updated.json()["invalid_reason"] is None
    assert updated.json()["valid_flag"] == 1
    listed = client.get("/api/volunteers", params={"student_id": "K01"}).json()["items"]
    row = next(x for x in listed if x["batch"] == 2 and x["vol_no"] == 1)
    assert row["school_id"] == "H1" and row["invalid_reason"] is None


def test_invalid_result_batch_and_reason_pagination_contract(client):
    rid = run_once(client, run_code="BATCH-PAGE-1").json()["run_id"]
    for url in (f"/api/schools/H1/result?run_id={rid}&batch=0",
                f"/api/schools/H1/result?run_id={rid}&batch=5",
                f"/api/juniors/C1/result?run_id={rid}&batch=0",
                f"/api/juniors/C1/result?run_id={rid}&batch=5"):
        r = client.get(url)
        assert r.status_code == 422 and r.json()["code"] == "E-VAL-001", (url, r.text)

    default_page = client.get(f"/api/stats/reasons/N-08/students?run_id={rid}")
    assert default_page.status_code == 200, default_page.text
    assert default_page.json()["page"] == 1 and default_page.json()["size"] == 20
    capped = client.get(f"/api/stats/reasons/N-08/students?run_id={rid}&size=999")
    assert capped.status_code == 200, capped.text
    assert capped.json()["size"] == 200


def test_health_and_generation_error_do_not_leak_server_paths(client, db_path, monkeypatch):
    h = client.get("/api/health")
    assert h.status_code == 200, h.text
    health = h.json()
    assert health["db"] == db_path.name
    assert not os.path.isabs(health["db"])

    class FailProc:
        returncode = 1
        stdout = ""
        stderr = "sqlite3.OperationalError: /srv/secret/zk_sim.db disk I/O error"

    monkeypatch.setattr(data_router.subprocess, "run", lambda *a, **k: FailProc())
    r = client.post("/api/data/generate", json={
        "seed": 987654, "students": 11, "high_schools": 3, "juniors": 3})
    assert r.status_code == 500, r.text
    body = r.json()
    assert body["code"] == "E-INTERNAL"
    assert "/srv/secret" not in body["message"] and "sqlite" not in r.text.lower()


def test_duplicate_tie_no_returns_readable_conflict(client):
    r = client.post("/api/students", json={
        "student_id": "K99", "name": "重复同分测试", "junior_id": "C1",
        "total_score": 735, "tie_no": 3, "year": 2027, "ver": 1})
    assert r.status_code == 409, r.text
    body = r.json()
    assert body["code"] == "E-CONFLICT"
    assert "同分序号" in body["message"] and "K01" in body["message"]
    assert "constraint" not in r.text.lower() and "sqlite" not in r.text.lower()