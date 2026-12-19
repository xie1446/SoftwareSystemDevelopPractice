# -*- coding: utf-8 -*-
"""tests_qa/ 接口层 QA 回归测试（独立 QA 测试沉淀，2026-12-19）。

本文件来自一次独立 QA 测试（Docker Compose 部署 + 黑盒接口探测）：

1. 标记 ``xfail(strict=False)`` 的用例对应「当前实现与预期不符、待修复」的问题
   （BUG-QA-01 — BUG-QA-07），保留预期断言；修复后会转为 XPASS，不阻塞回归。
2. 不带标记的用例为通过用例，补齐现有后端测试未覆盖的边界：
   导出全量校验、重复 run_code 归档、reset 备份与清理、未知版本预检。
3. 夹具（``client`` / ``db_path``）见同目录 ``conftest.py``，自建临时样例库，互不污染。
"""
from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from app.main import app


def run_once(client, run_code="2027-V1-R01", year=2027, ver=1, scope=0):
    return client.post("/api/runs",
                       json={"year": year, "ver": ver, "run_code": run_code, "scope": scope})


# ------------------------------------------------------------------ 待修复问题（xfail）
@pytest.mark.xfail(strict=False, reason=(
    "BUG-QA-01: POST /api/runs 对不存在的数据版本返回 500 E-INTERNAL（应为 4xx；"
    "run_service.start 非续跑分支未捕获 load_params 抛出的 LookupError）"))
def test_run_unknown_version_should_be_client_error(client):
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.post("/api/runs", json={"year": 2027, "ver": 99, "run_code": "QA-BAD-VER"})
    assert r.status_code in (400, 404, 409, 422), r.text
    assert r.json()["code"] != "E-INTERNAL"


@pytest.mark.xfail(strict=False, reason=(
    "BUG-QA-02: DELETE /api/schools 仅置 status=0：学校仍出现在列表，仍被引擎/预检/投档采用"))
def test_soft_deleted_school_hidden_and_excluded_from_admission(client):
    assert client.delete("/api/schools/H4").status_code == 200
    listed = client.get("/api/schools", params={"keyword": "H4"}).json()
    run = run_once(client, run_code="QA-DEL-SCHOOL")
    admitted_h4 = []
    if run.status_code == 201:
        res = client.get(f"/api/runs/{run.json()['run_id']}/result").json()
        admitted_h4 = [d for d in res["details"] if d["school_id"] == "H4"]
    assert listed["total"] == 0, "软删除后的学校仍出现在 GET /api/schools"
    assert admitted_h4 == [], "软删除后的学校仍被投档录取"


@pytest.mark.xfail(strict=False, reason=(
    "BUG-QA-03: /stats/score-distribution 对非法 bucket（如 7）内部改按 10 分桶，"
    "响应却回显请求值 7，与 items 实际桶宽不一致"))
def test_score_distribution_bucket_echo_matches_actual_buckets(client):
    rid = run_once(client, run_code="QA-BUCKET").json()["run_id"]
    d = client.get(f"/api/stats/score-distribution?run_id={rid}&bucket=7").json()
    assert d["items"], "应有分数分布数据"
    assert all(i["bucket"] % d["bucket"] == 0 for i in d["items"]), (d["bucket"], d["items"])


@pytest.mark.xfail(strict=False, reason=(
    "BUG-QA-04: 导出 Content-Disposition filename* 未对 '/' 做百分号编码（quote 默认 safe='/'），"
    "run_code 含路径分隔符时文件名带目录穿越形态"))
def test_export_filename_encodes_slash(client):
    r = run_once(client, run_code="qa/../../evil")
    assert r.status_code == 201, r.text
    rid = r.json()["run_id"]
    resp = client.get("/api/exports/summary", params={"run_id": rid})
    assert resp.status_code == 200
    cd = resp.headers["content-disposition"]
    encoded = cd.split("filename*=UTF-8''", 1)[1]
    assert "/" not in encoded, cd


@pytest.mark.xfail(strict=False, reason=(
    "BUG-QA-05: 未匹配的 /api 路由返回框架默认 {'detail': 'Not Found'}，缺少统一错误体 code/message"))
def test_unknown_api_route_unified_error_body(client):
    r = client.get("/api/qa-no-such-endpoint")
    assert r.status_code == 404
    body = r.json()
    assert set(body) == {"code", "message", "detail"}
    assert body["code"] == "E-NOT-FOUND"


@pytest.mark.xfail(strict=False, reason=(
    "BUG-QA-06: POST /api/schools 入参不满足业务约束时返回 409 E-CONFLICT，并在 message 中"
    "原样暴露 SQLite 约束名（应 422 E-VAL-001 且不泄漏内部错误文本）"))
def test_create_school_invalid_payload_is_422_without_sqlite_leak(client):
    r = client.post("/api/schools", json={
        "school_id": "HX", "school_name": "缺批次高中", "school_type": "H"})
    assert r.status_code == 422, r.text
    assert "CHECK constraint" not in r.json()["message"]


@pytest.mark.xfail(strict=False, reason=(
    "BUG-QA-07: 对照实验报告 db 字段返回服务器绝对路径（信息泄漏，前端也无法使用）"))
def test_experiment_report_hides_server_absolute_path(client):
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
    assert not os.path.isabs(r.json()["db"]), r.json()["db"]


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
