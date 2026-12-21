# -*- coding: utf-8 -*-
"""查询与导出：轨迹原因码、N-09 退出、导出列序、统计口径、计划名单。"""
from conftest import run_once

SUMMARY_COLS = ["year", "ver", "school_id", "batch", "plan_cnt", "eff_quota", "admitted",
                "remain", "min_score", "last_student", "last_score",
                "transfer_in", "transfer_out", "min_score_tie_no", "last_student_id",
                "last_total_score", "last_vol_no", "last_tie_no", "last_student_tie_no",
                "last_grad_no", "last_seq_no"]


def test_track_unadmitted_reason_is_derived(client):
    rid = run_once(client).json()["run_id"]
    t = client.get(f"/api/students/K16/track?run_id={rid}").json()
    assert t["final"] == "UNADMITTED" and t["final_reason"] == "N-01"
    vols = [v for b in t["batches"] for v in b["volunteers"]]
    assert vols and all(v["conclusion"] == "REJECTED" for v in vols)
    assert all(v["reason_code"] == "N-01" for v in vols)
    # 日志表没有逐志愿轨迹时不能编造余额
    assert all(v["evidence"] == "derived" and v["quota_before"] is None for v in vols)


def test_track_admitted_then_exited(client):
    rid = run_once(client).json()["run_id"]
    t = client.get(f"/api/students/K02/track?run_id={rid}").json()
    assert t["final"] == "ADMITTED"
    vols = [v for b in t["batches"] for v in b["volunteers"]]
    admitted = [v for v in vols if v["conclusion"] == "ADMITTED"]
    assert len(admitted) == 1
    later = [v for v in vols if (v["batch"], v["vol_no"]) >
             (admitted[0]["batch"], admitted[0]["vol_no"])]
    assert later and all(v["conclusion"] == "EXITED" and v["reason_code"] == "N-09" for v in later)


def test_export_summary_header_and_order(client):
    rid = run_once(client).json()["run_id"]
    r = client.get(f"/api/exports/summary?run_id={rid}")
    assert r.status_code == 200
    # UTF-8-SIG：浏览器/Excel 识别 BOM，测试按 utf-8-sig 解码后再比列序
    lines = r.content.decode("utf-8-sig").splitlines()
    assert r.content.startswith(b"\xef\xbb\xbf")
    assert lines[0].startswith(f"# run_code=2027-V1-R01 year=2027 ver=1 scope=0 params=")
    assert lines[1].split(",") == SUMMARY_COLS
    assert len(lines) == 2 + 8


def test_export_unknown_kind(client):
    rid = run_once(client).json()["run_id"]
    r = client.get(f"/api/exports/whatever?run_id={rid}")
    assert r.status_code in (400, 422)


def test_stats_overview_matches_views(client):
    rid = run_once(client).json()["run_id"]
    d = client.get(f"/api/stats/overview?run_id={rid}").json()
    assert (d["plans"], d["init_quota"], d["eff_quota"], d["admitted"], d["remain"]) == \
           (11, 34, 34, 15, 19)
    assert d["students"] == 16 and d["unadmitted"] == 1
    assert d["rate"] == round(15 / 34, 4)
    assert d["actual_rate"] == d["rate"]
    assert d["reasons"][0]["code"] == "N-01"


def test_plan_admissions_min_and_last(client):
    rid = run_once(client).json()["run_id"]
    d = client.get(f"/api/plans/1/admissions?run_id={rid}").json()
    assert d["count"] == 1
    assert d["min_score"] == d["rows"][0]["total_score"]
    assert d["last"]["seq_no"] == 1


def test_gradient_distribution_calculated_once(client, monkeypatch):
    from unittest.mock import Mock
    from app.services import stats_service

    rid = run_once(client).json()["run_id"]
    gradient = Mock(wraps=stats_service.gradient_distribution)
    monkeypatch.setattr(stats_service, "gradient_distribution", gradient)
    data = client.get(f"/api/stats/score-distribution?run_id={rid}").json()
    gradient.assert_called_once()
    assert data["gradient"] == data["gradient_items"]
    levels = client.get(f"/api/stats/levels?run_id={rid}").json()
    assert levels["plan"] == client.get(f"/api/stats/plans?run_id={rid}").json()["items"]
