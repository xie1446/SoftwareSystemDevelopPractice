# -*- coding: utf-8 -*-
"""运行主链路：预检 12 项、完整运行基准、重复运行清空、并发 409、重跑一致、C1—C5 透出。"""
import sqlite3

from conftest import run_once
from app.core.lock import run_guard

BASE_TOTALS = {"plans": 11, "init": 34, "tin": 7, "eff": 34, "admitted": 15, "remain": 19}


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


def test_repeat_run_preserves_history_snapshot(client):
    first = run_once(client, run_code="2027-V1-R01").json()
    second = run_once(client, run_code="2027-V1-R02").json()
    assert second["run_id"] > first["run_id"]
    assert second["totals"] == BASE_TOTALS
    # 新运行保留历史 sim_run 与独立快照：旧运行的结果、统计、轨迹与导出均可完整回看
    old_res = client.get(f"/api/runs/{first['run_id']}/result")
    assert old_res.status_code == 200
    assert old_res.json()["totals"] == BASE_TOTALS
    assert len(old_res.json()["details"]) == 15

    old_ov = client.get(f"/api/stats/overview?run_id={first['run_id']}")
    assert old_ov.status_code == 200 and old_ov.json()["actual_remain"] == 19

    old_trk = client.get(f"/api/students/K01/track?run_id={first['run_id']}")
    assert old_trk.status_code == 200 and old_trk.json()["final"] == "ADMITTED"

    old_exp = client.get(f"/api/exports/summary?run_id={first['run_id']}")
    assert old_exp.status_code == 200


def test_sequential_batch_runs_match_full_run(client):
    """按批连续衔接（1 -> 2+结转 -> 3 -> 4）最终结果必须与一键完整投档零差异，且中间态快照可回看。"""
    full = run_once(client, run_code="FULL-REF", scope=0).json()
    full_res = client.get(f"/api/runs/{full['run_id']}/result").json()

    r1 = client.post("/api/runs", json={"year": 2027, "ver": 1, "run_code": "STEP-B1", "scope": 1})
    assert r1.status_code == 201 and r1.json()["admitted"] == 1
    id1 = r1.json()["run_id"]

    r2 = client.post("/api/runs", json={
        "year": 2027, "ver": 1, "run_code": "STEP-B2", "scope": 2, "continue_from": id1,
    })
    assert r2.status_code == 201
    assert r2.json()["admitted"] == 8 and r2.json()["batch_admitted"] == 7
    assert r2.json()["totals"]["tin"] == 7
    id2 = r2.json()["run_id"]

    r3 = client.post("/api/runs", json={
        "year": 2027, "ver": 1, "run_code": "STEP-B3", "scope": 3, "continue_from": id2,
    })
    assert r3.status_code == 201
    assert r3.json()["admitted"] == 14 and r3.json()["batch_admitted"] == 6
    assert r3.json()["totals"]["tin"] == 7
    id3 = r3.json()["run_id"]

    r4 = client.post("/api/runs", json={
        "year": 2027, "ver": 1, "run_code": "STEP-B4", "scope": 4, "continue_from": id3,
    })
    assert r4.status_code == 201
    assert r4.json()["admitted"] == 15 and r4.json()["batch_admitted"] == 1
    assert r4.json()["totals"] == BASE_TOTALS
    assert all(c["ok"] for c in r4.json()["checks"])
    id4 = r4.json()["run_id"]

    step_res = client.get(f"/api/runs/{id4}/result").json()
    full_pairs = [(d["student_id"], d["plan_id"], d["batch"], d["seq_no"]) for d in full_res["details"]]
    step_pairs = [(d["student_id"], d["plan_id"], d["batch"], d["seq_no"]) for d in step_res["details"]]
    assert step_pairs == full_pairs

    # 中间批次历史快照均可独立回看
    assert len(client.get(f"/api/runs/{id1}/result").json()["details"]) == 1
    assert len(client.get(f"/api/runs/{id2}/result").json()["details"]) == 8
    assert len(client.get(f"/api/runs/{id3}/result").json()["details"]) == 14


def test_continue_batch_invalid_sequence_409(client):
    r1 = client.post("/api/runs", json={"year": 2027, "ver": 1, "run_code": "SEQ-B1", "scope": 1})
    assert r1.status_code == 201
    id1 = r1.json()["run_id"]
    bad = client.post("/api/runs", json={
        "year": 2027, "ver": 1, "run_code": "SEQ-SKIP-B3", "scope": 3, "continue_from": id1,
    })
    assert bad.status_code == 409 and bad.json()["code"] == "E-RUN-SEQUENCE"


def test_zz_school_ctrl_line_enforced(client, db_path):
    """第一批自主招生必须同时满足单校 plan.ctrl_line：提高 H1 自招控制线至 760 后，750 分的 K01 不得在第一批被录。"""
    con = sqlite3.connect(db_path)
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("UPDATE plan SET ctrl_line=760 WHERE school_id='H1' AND batch=1")
    con.commit()
    con.close()

    r = client.post("/api/runs", json={"year": 2027, "ver": 1, "run_code": "ZZ-CTRL", "scope": 1})
    assert r.status_code == 201
    assert r.json()["admitted"] == 0
    assert all(c["ok"] for c in r.json()["checks"])


def test_dual_quota_stats_metrics(client):
    """名额统计使用净有效口径：eff=init+tin-tout，余额=eff-admitted，不再重复累加转入名额。"""
    rid = run_once(client, run_code="STATS-DUAL").json()["run_id"]
    ov = client.get(f"/api/stats/overview?run_id={rid}").json()
    assert ov["init_quota"] == 34
    assert ov["transfer_in"] == 7
    assert ov["transfer_out"] == 7
    assert ov["eff_quota"] == 34
    assert ov["admitted"] == 15
    assert ov["remain"] == 19
    assert ov["booked_remain"] == 19
    assert ov["actual_remain"] == 19
    assert ov["rate"] == round(15 / 34, 4)
    assert ov["actual_rate"] == ov["rate"]
    assert ov["admit_rate"] == round(15 / 16, 4)
    assert ov["admitted"] <= ov["eff_quota"]

    plans = client.get(f"/api/stats/plans?run_id={rid}").json()["items"]
    assert sum(p["transfer_out"] for p in plans) == 7
    assert sum(p["transfer_in"] for p in plans) == 7
    assert sum(p["eff_quota"] for p in plans) == 34
    assert sum(p["actual_remain"] for p in plans) == 19

    res = client.get(f"/api/runs/{rid}/result").json()
    assert res["quota_summary"]["actual_remain"] == 19
    assert res["quota_summary"]["booked_remain"] == 19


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

def test_detail_and_result_share_snapshot_checks(client, monkeypatch):
    from app import engine_adapter
    from app.services import snapshot_store

    run = run_once(client).json()
    rid = run["run_id"]
    calls = []
    verify = engine_adapter.verify

    def record(con, run_id):
        calls.append(run_id)
        return verify(con, run_id)

    monkeypatch.setattr(engine_adapter, "verify", record)
    url = f"/api/runs/{rid}"
    assert client.get(url).json()["checks"] == run["checks"]
    assert client.get(url + "/result").json()["checks"] == run["checks"]
    assert calls == []

    # 模拟进程重启，首次查看旧快照只补做一次校验。
    snapshot_store._results.cache_clear()
    assert client.get(url + "/result?include_lists=false").json()["checks"] == run["checks"]
    assert client.get(url).json()["checks"] == run["checks"]
    assert calls == [rid]
