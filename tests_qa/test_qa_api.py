# -*- coding: utf-8 -*-
"""tests_qa/ 接口层回归测试（独立 QA 测试沉淀，2026-12-19；2026-12-20 复测修复转正）。

覆盖复测报告 S1—S11 的接口级回归，以及导出全量校验、重复 run_code 归档、
reset 备份与清理、未知版本预检等边界。夹具见同目录 conftest.py，自建临时
样例库，互不污染。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi.testclient import TestClient

from app.api.routers import data as data_router
from app.main import app


def run_once(client, run_code="2027-V1-R01", year=2027, ver=1, scope=0):
    return client.post("/api/runs",
                       json={"year": year, "ver": ver, "run_code": run_code, "scope": scope})


# ------------------------------------------------------------------ S1—S11 回归
def test_run_unknown_version_returns_404_without_snapshot(client, db_path):
    """S2：不存在的数据版本返回 404 业务错误，不产生 500 与输入快照残留。"""
    snap_dir = db_path.parent / "run_snapshots"
    before = set(snap_dir.iterdir()) if snap_dir.exists() else set()
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.post("/api/runs", json={"year": 2027, "ver": 99, "run_code": "QA-BAD-VER"})
    assert r.status_code == 404, r.text
    body = r.json()
    assert body["code"] == "E-NOT-FOUND", body
    assert "2027-V99" in body["message"]
    after = set(snap_dir.iterdir()) if snap_dir.exists() else set()
    assert after == before, "不存在版本不应留下输入快照"
    assert client.get("/api/runs").json()["total"] == 0


def test_referenced_school_delete_rejected_and_unused_school_soft_deleted(client):
    """S3：有引用的学校删除返回 409，不得静默软删；无引用学校软删后列表默认隐藏。"""
    r = client.delete("/api/schools/H4")
    assert r.status_code == 409, r.text
    body = r.json()
    assert body["code"] == "E-CONFLICT"
    assert "H4" in body["message"] and "引用" in body["message"]
    listed = client.get("/api/schools", params={"keyword": "H4"}).json()
    assert listed["total"] == 1 and listed["items"][0]["status"] == 1

    created = client.post("/api/schools", json={
        "school_id": "H9", "school_name": "未引用高中", "school_type": "H",
        "recv_batch": 3, "zz_flag": 0, "total_quota": 0})
    assert created.status_code == 201, created.text
    assert client.delete("/api/schools/H9").status_code == 200
    assert client.get("/api/schools", params={"keyword": "H9"}).json()["total"] == 0
    hidden = client.get("/api/schools", params={"keyword": "H9", "include_disabled": True}).json()
    assert hidden["total"] == 1 and hidden["items"][0]["status"] == 0


def test_generate_rejects_invalid_seed_year_ver(client):
    """S4/S5：seed 负数、year/ver 非 2027-V1 均 422，且不产生任何生成库文件。"""
    data_dir = Path(__file__).resolve().parents[1] / "data"
    before = {p.name for p in data_dir.glob("zk_gen_*.db")}

    r = client.post("/api/data/generate", json={"seed": -7, "students": 50})
    assert r.status_code == 422 and r.json()["code"] == "E-VAL-001", r.text

    r = client.post("/api/data/generate", json={
        "seed": 8301, "students": 50, "year": 2031, "ver": 2})
    assert r.status_code == 422 and r.json()["code"] == "E-VAL-001", r.text
    assert "2027-V1" in r.json()["message"]

    after = {p.name for p in data_dir.glob("zk_gen_*.db")}
    assert after == before, "非法生成请求不应落盘生成库文件"


def test_score_distribution_bucket_validation_and_consistency(client):
    """S6：非法 bucket 返回 400 E-VAL-001；合法桶宽回显与实际分桶一致。"""
    rid = run_once(client, run_code="QA-BUCKET").json()["run_id"]
    bad = client.get(f"/api/stats/score-distribution?run_id={rid}&bucket=7")
    assert bad.status_code == 400, bad.text
    assert bad.json()["code"] == "E-VAL-001"
    for bucket in (5, 10, 20):
        resp = client.get(f"/api/stats/score-distribution?run_id={rid}&bucket={bucket}")
        assert resp.status_code == 200, resp.text
        d = resp.json()
        assert d["bucket"] == bucket
        assert d["items"], "应有分数分布数据"
        assert all(i["bucket"] % bucket == 0 for i in d["items"]), (bucket, d["items"])
        assert d["gradient"] == d["gradient_items"]


def test_export_filename_encodes_slash(client):
    """S7：导出 Content-Disposition filename* 不含路径分隔符。"""
    r = run_once(client, run_code="qa/../../evil")
    assert r.status_code == 201, r.text
    rid = r.json()["run_id"]
    resp = client.get("/api/exports/summary", params={"run_id": rid})
    assert resp.status_code == 200
    cd = resp.headers["content-disposition"]
    encoded = cd.split("filename*=UTF-8''", 1)[1]
    assert "/" not in encoded and "%2F" not in encoded, cd


def test_unknown_api_routes_unified_error_body(client):
    """S8：未匹配的 /api 路由（GET/POST 等）统一返回 code/message/detail 错误体。"""
    for method in ("get", "post"):
        for path in ("/api/qa-no-such-endpoint", "/api/"):
            r = getattr(client, method)(path)
            assert r.status_code == 404, (path, r.text)
            body = r.json()
            assert set(body) == {"code", "message", "detail"}
            assert body["code"] == "E-NOT-FOUND"
        r = getattr(client, method)("/api", follow_redirects=False)
        assert r.status_code == 404, (method, r.text)
        assert r.json() == {"code": "E-NOT-FOUND", "message": "接口不存在", "detail": None}


def test_generate_api_exposes_logical_db_filename_only(client, monkeypatch):
    """S10 同类信息暴露：生成接口只返回逻辑文件名，不回传服务器绝对路径。"""
    abs_path = "/app/data/zk_gen_321_50.db"
    fake = type("P", (), {
        "returncode": 0,
        "stdout": json.dumps({"ok": True, "students": 50, "db": abs_path}) + "\n",
        "stderr": "",
    })()
    monkeypatch.setattr(data_router.subprocess, "run", lambda *a, **k: fake)
    r = client.post("/api/data/generate", json={
        "seed": 321, "students": 50, "high_schools": 3, "juniors": 3})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["db"] == "zk_gen_321_50.db"
    assert not os.path.isabs(body["db"])


def test_create_school_validation_and_duplicate_do_not_leak_sqlite(client):
    """S9：非法入参 400/422 E-VAL-001；编号冲突 409 可读文案，均不泄漏 SQLite 细节。"""
    r = client.post("/api/schools", json={
        "school_id": "HX", "school_name": "缺批次高中", "school_type": "H"})
    assert r.status_code in (400, 422), r.text
    assert r.json()["code"] == "E-VAL-001"
    text = r.text.lower()
    assert "check constraint" not in text and "sqlite" not in text

    dup = client.post("/api/schools", json={
        "school_id": "H1", "school_name": "重复编号高中", "school_type": "H",
        "recv_batch": 3, "zz_flag": 0, "total_quota": 0})
    assert dup.status_code == 409, dup.text
    body = dup.json()
    assert body["code"] == "E-CONFLICT"
    assert body["message"] == "学校编号 H1 已存在"
    low = dup.text.lower()
    assert "unique constraint" not in low and "constraint failed" not in low


def test_experiment_report_hides_server_absolute_path(client):
    """S10：对照实验报告只返回逻辑文件名，不暴露绝对路径。"""
    rid = run_once(client, run_code="QA-EXP-BASE").json()["run_id"]
    r = client.post("/api/experiments", json={
        "base_run_id": rid, "student_id": "K16",
        "volunteers": [
            {"batch": 3, "vol_no": 1, "school_id": "H2"},
            {"batch": 3, "vol_no": 2, "school_id": "H3"},
            {"batch": 3, "vol_no": 3, "school_id": "H1"},
            {"batch": 4, "vol_no": 1, "school_id": "H4"},
        ]})
    assert r.status_code == 201, r.text
    d = r.json()
    assert not os.path.isabs(d["db"]), d["db"]
    assert d["db"] == f"exp_{d['experiment_id']}.db"


def test_resource_consistency_for_cross_type_unknown_student_and_pagination(client):
    """S11：跨类型结果 404、未知考生志愿 404、非法分页 422。"""
    rid = run_once(client, run_code="QA-CONSIST").json()["run_id"]

    r = client.get("/api/schools/C1/result?run_id=" + str(rid))
    assert r.status_code == 404 and r.json()["code"] == "E-NOT-FOUND", r.text
    r = client.get("/api/juniors/H1/result?run_id=" + str(rid))
    assert r.status_code == 404 and r.json()["code"] == "E-NOT-FOUND", r.text

    r = client.get("/api/volunteers", params={"student_id": "NOPE"})
    assert r.status_code == 404 and r.json()["code"] == "E-NOT-FOUND", r.text
    assert client.get("/api/volunteers", params={"student_id": "K01"}).status_code == 200

    for url, params in (
        ("/api/schools", {"page": 0, "size": 20}),
        ("/api/schools", {"page": 1, "size": 0}),
        ("/api/students", {"year": 2027, "ver": 1, "page": 0}),
        ("/api/students", {"year": 2027, "ver": 1, "size": 0}),
        ("/api/runs", {"page": 0}),
        ("/api/runs", {"size": 0}),
        ("/api/stats/reasons/N-08/students", {"run_id": rid, "page": 0}),
        ("/api/stats/reasons/N-08/students", {"run_id": rid, "size": 0}),
    ):
        resp = client.get(url, params=params)
        assert resp.status_code == 422, (url, params, resp.text)
        assert resp.json()["code"] == "E-VAL-001"


# ------------------------------------------------------------------ 通过用例（补齐覆盖）
def test_exports_all_kinds_bom_and_row_counts(client):
    """五种导出：UTF-8-SIG BOM、首行运行号元信息、表头 + 正确数据行数。"""
    rid = run_once(client, run_code="QA-EXPORT").json()["run_id"]
    expected_rows = {"summary": 8, "details": 15, "plans": 11, "students": 16, "reasons": 1}
    for kind, n in expected_rows.items():
        r = client.get(f"/api/exports/{kind}", params={"run_id": rid})
        assert r.status_code == 200, (kind, r.text)
        assert r.content.startswith(b"\xef\xbb\xbf"), kind
        lines = r.content.decode("utf-8-sig").splitlines()
        assert lines[0].startswith("# run_code=QA-EXPORT"), (kind, lines[0])
        assert len(lines) == n + 2, (kind, len(lines), n + 2)


def test_duplicate_run_code_archives_previous_and_keeps_snapshot(client):
    """同一 run_code 再次运行时，旧运行被归档重命名，但历史快照仍可回看。"""
    first = run_once(client, run_code="QA-DUP").json()
    second = run_once(client, run_code="QA-DUP").json()
    assert second["run_id"] > first["run_id"]
    runs = client.get("/api/runs", params={"size": 20}).json()["items"]
    codes = {r["run_id"]: r["run_code"] for r in runs}
    assert codes[first["run_id"]] == f"QA-DUP#R{first['run_id']}"
    assert codes[second["run_id"]] == "QA-DUP"
    old = client.get(f"/api/runs/{first['run_id']}/result")
    assert old.status_code == 200 and len(old.json()["details"]) == 15


def test_reset_clears_runs_backs_up_and_keeps_master_data(client, db_path):
    """POST /api/runs/reset：先备份再清空四张运行表与快照，主数据（考生/计划）保留。"""
    rid = run_once(client, run_code="QA-RESET").json()["run_id"]
    r = client.post("/api/runs/reset")
    assert r.status_code == 200
    body = r.json()
    assert body["cleared"] == ["transfer_log", "bid_log", "admission", "sim_run"]
    backup = db_path.parent / "backup" / body["backup"]
    assert backup.is_file() and backup.stat().st_size > 0
    assert client.get("/api/runs").json()["total"] == 0
    assert client.get(f"/api/runs/{rid}/result").status_code == 404
    snap_dir = db_path.parent / "run_snapshots"
    assert not snap_dir.exists() or not list(snap_dir.glob("run_*"))
    assert client.get("/api/students", params={"year": 2027, "ver": 1}).json()["total"] == 16


def test_precheck_unknown_version_reports_p01(client):
    """不存在的版本：预检应拦截（P-01 阻塞），而不是抛 500。"""
    d = client.post("/api/precheck", json={"year": 2027, "ver": 99}).json()
    assert d["passed"] is False
    assert "P-01" in [b["code"] for b in d["blocking"]]
    assert client.get("/api/runs").json()["total"] == 0