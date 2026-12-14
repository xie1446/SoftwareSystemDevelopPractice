# -*- coding: utf-8 -*-
"""运行主链路：预检 12 项、完整运行基准、重复运行清空、并发 409、重跑一致、C1—C5 透出。"""
import sqlite3

from conftest import run_once
from app.core.lock import run_guard

BASE_TOTALS = {"plans": 11, "init": 34, "tin": 7, "eff": 41, "admitted": 15, "remain": 26}


def test_precheck_returns_12_items(client):
    d = client.post("/api/precheck", json={"year": 2027, "ver": 1}).json()
    assert [i["code"] for i in d["items"]] == [f"P-{i:02d}" for i in range(1, 13)]
    assert d["passed"] is True and d["blocking"] == []


def test_full_run_contract(client):
    r = run_once(client)
    assert r.status_code == 201
    d = r.json()
    assert d["rounds"] == 14
    assert d["admitted"] == 15
    assert d["totals"] == BASE_TOTALS
    assert len(d["checks"]) == 7 and all(c["ok"] for c in d["checks"])
    assert len(d["precheck"]) == 12


def test_result_fields(client):
    rid = run_once(client).json()["run_id"]
    d = client.get(f"/api/runs/{rid}/result").json()
    assert len(d["details"]) == 15
    assert len(d["summary"]) == 8
    assert len(d["unadmitted"]) == 1
    u = d["unadmitted"][0]
    assert (u["student_id"], u["total_score"], u["reason_code"]) == ("K16", 598, "N-01")
    assert len(d["checks"]) == 7


def test_checks_c1_c5_exposed(client):
    rid = run_once(client).json()["run_id"]
    checks = client.get(f"/api/runs/{rid}/result").json()["checks"]
    assert [c["code"] for c in checks] == ["C1", "C2", "C3", "C4-计划", "C4-学校", "C4-批次", "C5"]


def test_repeat_run_clears_and_new_id(client):
    first = run_once(client).json()
    second = run_once(client).json()
    assert second["run_id"] > first["run_id"]
    assert second["totals"] == BASE_TOTALS
    # 新运行会清掉上一轮的 sim_run 行与全部明细：旧运行号查询应为 404
    old = client.get(f"/api/runs/{first['run_id']}/result")
    assert old.status_code == 404 and old.json()["code"] == "E-NOT-FOUND"


def test_concurrent_run_busy(client, db_path):
    con = sqlite3.connect(db_path)
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("INSERT INTO sim_run (run_code, year, ver, scope_batch, mode, status, oper)"
                " VALUES ('BUSY-1', 2027, 1, 0, 1, 1, '测试占位')")
    con.commit()
    con.close()
    r = run_once(client, run_code="2027-V1-R02")
    assert r.status_code == 409
    assert r.json()["code"] == "E-RUN-BUSY"


def test_run_mode_maps_to_scope(client, db_path):
    """01 文档接口字段是 mode；请求 mode=1 应只跑第一批，scope_batch 落 1。"""
    r = client.post("/api/runs", json={"year": 2027, "ver": 1, "run_code": "MODE-1", "mode": 1})
    assert r.status_code == 201
    assert r.json()["totals"]["admitted"] == 1
    con = sqlite3.connect(db_path)
    row = con.execute("SELECT scope_batch FROM sim_run WHERE run_code='MODE-1'").fetchone()
    con.close()
    assert row == (1,)


def test_run_mode_conflict_422(client):
    r = client.post("/api/runs", json={"year": 2027, "ver": 1, "run_code": "MODE-X", "mode": 1, "scope": 2})
    assert r.status_code == 422


def test_run_guard_busy_409(client):
    """进程内锁被占用时，请求在进入数据库前就应 409，不留下 status=1 残行。"""
    with run_guard():
        r = run_once(client, run_code="GUARD-1")
    assert r.status_code == 409 and r.json()["code"] == "E-RUN-BUSY"


def test_surviving_old_run_expired_409(client, db_path):
    """旧运行行若被归档保留但不是 MAX(run_id)，结果查询必须 409，不得回看已被清空的明细。"""
    run_once(client)
    con = sqlite3.connect(db_path)
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("INSERT INTO sim_run (run_id, run_code, year, ver, scope_batch, mode, status, oper)"
                " VALUES (100, 'ARCHIVE-OLD', 2027, 1, 0, 1, 2, '归档占位')")
    con.execute("INSERT INTO sim_run (run_id, run_code, year, ver, scope_batch, mode, status, oper)"
                " VALUES (101, 'ARCHIVE-NEW', 2027, 1, 0, 1, 2, '最新占位')")
    con.commit()
    con.close()
    r = client.get("/api/runs/100/result")
    assert r.status_code == 409 and r.json()["code"] == "E-EXPIRED"


def test_rerun_identity(client):
    first = run_once(client).json()
    r = client.post(f"/api/runs/{first['run_id']}/rerun")
    assert r.status_code == 201
    d = r.json()
    assert d["orig_run_id"] == first["run_id"] and d["run_id"] > first["run_id"]
    assert d["totals"] == BASE_TOTALS
    assert d["rounds"] == first["rounds"] and d["admitted"] == first["admitted"]


def test_precheck_blocking_409(client, db_path):
    """抽掉 H1 的三批计划，使 H1 计划合计 ≠ 总计划 → P-02 阻塞，不得写入任何录取。"""
    con = sqlite3.connect(db_path)
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("UPDATE plan SET init_quota=init_quota-1 WHERE plan_id=(SELECT MIN(plan_id) FROM plan"
                " WHERE school_id='H1' AND batch=3 AND init_quota>0)")
    con.commit()
    con.close()
    r = run_once(client, run_code="2027-V1-R03")
    assert r.status_code == 409
    body = r.json()
    assert body["code"] == "E-RUN-PRECHECK"
    assert "P-02" in [b["code"] for b in body["detail"]["blocking"]]
    con = sqlite3.connect(db_path)
    assert con.execute("SELECT COUNT(*) FROM admission").fetchone()[0] == 0
    assert con.execute("SELECT status FROM sim_run ORDER BY run_id DESC LIMIT 1").fetchone()[0] == 3
    con.close()


def test_transfer_rows_unique(client, db_path):
    rid = run_once(client).json()["run_id"]
    con = sqlite3.connect(db_path)
    rows = con.execute("SELECT from_plan_id, to_plan_id, amount FROM transfer_log WHERE run_id=?",
                       (rid,)).fetchall()
    pairs = [(a, b) for a, b, _ in rows]
    assert len(rows) == 5 and sum(x[2] for x in rows) == 7
    assert len(set(pairs)) == len(pairs)
    con.close()