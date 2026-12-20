# -*- coding: utf-8 -*-
"""基础接口：健康检查、元数据、分页边界、404、错误体结构。"""


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    d = r.json()
    assert d["schema_ok"] is True
    assert d["tables"] == 10 and d["views"] == 3
    assert d["missing"] == []


def test_meta_version_detail(client):
    r = client.get("/api/meta/versions/2027/1")
    assert r.status_code == 200
    for k in ("base_l", "base_g1", "grad_step", "grad_cnt", "ctrl_b1", "ctrl_b2", "ctrl_b3", "ctrl_b4"):
        assert k in r.json()
    assert r.json()["base_l"] < r.json()["base_g1"]


def test_pagination_default_and_max(client):
    d = client.get("/api/schools").json()
    assert set(d) == {"items", "total", "page", "size"}
    assert d["page"] == 1 and d["size"] == 20
    d2 = client.get("/api/schools?page=1&size=999").json()
    assert d2["page"] == 1 and d2["size"] == 200
    for q in ("page=0&size=20", "page=1&size=0"):
        r = client.get(f"/api/schools?{q}")
        assert r.status_code == 422 and r.json()["code"] == "E-VAL-001", (q, r.status_code, r.text)


def test_not_found_error_body(client):
    r = client.get("/api/runs/99999")
    assert r.status_code == 404
    body = r.json()
    assert set(body) == {"code", "message", "detail"}
    assert body["code"] == "E-NOT-FOUND"


def test_student_detail_has_gradient(client):
    d = client.get("/api/students/K01").json()
    assert d["student_id"] == "K01"
    assert d["gradient"] == 1
    assert d["params"] == {"L": 600, "G1": 720, "STEP": 40}