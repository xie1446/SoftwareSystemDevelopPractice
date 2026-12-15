# -*- coding: utf-8 -*-
"""高分滑档对照实验接口测试：预置 S05/S03 对照实验与报告取回。"""
from __future__ import annotations

import shutil
from pathlib import Path

from app.services import experiment_service


def test_presets_list(client):
    r = client.get("/api/experiments/presets")
    assert r.status_code == 200
    ids = [x["preset_id"] for x in r.json()["items"]]
    assert ids == ["S05_ADJUST", "S03_RESCUE"]


def test_preset_s05_adjust_volunteer_improves_result(client, tmp_path, monkeypatch):
    """S05（715 分）将 B 校调为第三批第一志愿：从四批 C 校变为三批 B 校，C1—C5 全通过。"""
    src = Path(__file__).resolve().parents[2] / "data" / "case_slide.db"
    dst = tmp_path / "case_slide.db"
    if src.exists():
        shutil.copy2(src, dst)
    monkeypatch.setattr(experiment_service, "CASE_SLIDE_DB", dst)

    r = client.post("/api/experiments/presets/S05_ADJUST")
    assert r.status_code == 201
    d = r.json()
    assert d["before"]["admission"]["school_id"] == "C"
    assert d["before"]["admission"]["batch"] == 4
    assert d["after"]["admission"]["school_id"] == "B"
    assert d["after"]["admission"]["batch"] == 3
    assert d["after"]["admission"]["vol_no"] == 1
    assert d["after"]["admission"]["seq_no"] == 3
    assert len(d["changed_students"]) == 11
    assert all(c["ok"] for c in d["checks"])
    # 实验报告可按 experiment_id 再次取回
    r2 = client.get(f"/api/experiments/{d['experiment_id']}")
    assert r2.status_code == 200 and r2.json()["preset_id"] == "S05_ADJUST"


def test_preset_s03_rescue_unadmitted_student(client, tmp_path, monkeypatch):
    """S03（725 分）增加 B 校为第三批第二志愿：从全部未录取（N-08）变为三批 B 校录取。"""
    src = Path(__file__).resolve().parents[2] / "data" / "case_slide.db"
    dst = tmp_path / "case_slide.db"
    if src.exists():
        shutil.copy2(src, dst)
    monkeypatch.setattr(experiment_service, "CASE_SLIDE_DB", dst)

    r = client.post("/api/experiments/presets/S03_RESCUE")
    assert r.status_code == 201
    d = r.json()
    assert d["before"]["unadmitted"] is True
    assert d["before"]["reason_code"] == "N-08"
    assert d["after"]["unadmitted"] is False
    assert d["after"]["admission"]["school_id"] == "B"
    assert d["after"]["admission"]["batch"] == 3
    assert d["after"]["admission"]["vol_no"] == 2
    assert d["after"]["admission"]["seq_no"] == 3
    assert len(d["changed_students"]) == 5
    assert all(c["ok"] for c in d["checks"])
