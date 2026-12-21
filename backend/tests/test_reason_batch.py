# -*- coding: utf-8 -*-
"""批量原因码 judge_many 与逐人 judge 的一致性（15 万库统计/导出提速后的回归保护）。"""
import sqlite3

from conftest import run_once
from app import engine_adapter as engine


def test_judge_many_matches_judge_for_all_students(client, db_path):
    r = run_once(client)
    assert r.status_code == 201
    con = sqlite3.connect(db_path)
    try:
        con.row_factory = sqlite3.Row
        run_id = con.execute("SELECT MAX(run_id) FROM sim_run").fetchone()[0]
        ids = [x[0] for x in con.execute("SELECT student_id FROM student ORDER BY student_id")]
        many = engine.judge_many(con, run_id, ids)
        one = {sid: engine.judge(con, run_id, sid) for sid in ids}
        assert engine.judge_many(con, run_id, []) == {}
    finally:
        con.close()
    assert many == one
    assert many["K16"] == "N-01" and many["K01"] == "N-09"


def test_stats_reasons_use_batch_path_and_keep_values(client):
    rid = run_once(client).json()["run_id"]
    ov = client.get("/api/stats/overview", params={"run_id": rid}).json()
    rs = client.get("/api/stats/reasons", params={"run_id": rid}).json()["items"]
    assert ov["reasons"] == rs
    assert rs[0]["code"] == "N-01" and rs[0]["count"] == 1

def test_snapshot_reuses_codes_across_pages_and_stats(client, monkeypatch):
    rid = run_once(client).json()["run_id"]
    calls = []
    judge = engine.judge_many

    def record(con, run_id, ids):
        calls.extend(ids)
        return judge(con, run_id, ids)

    monkeypatch.setattr(engine, "judge_many", record)
    page = client.get(f"/api/runs/{rid}/result/unadmitted", params={"size": 1}).json()
    assert len(calls) == len(page["items"]) == 1
    params = {"run_id": rid}
    overview = client.get("/api/stats/overview", params=params).json()
    drill = client.get("/api/stats/reasons/N-01/students", params=params).json()
    assert drill["items"] == overview["reasons"][0]["samples"]
    assert len(calls) == len(set(calls)) == page["total"]


def test_mutable_connection_does_not_share_codes(monkeypatch):
    from app.services.stats_service import reason_codes

    codes = iter(["N-01", "N-02"])
    monkeypatch.setattr(engine, "judge_many", lambda *_: {"s": next(codes)})
    con = object()
    assert reason_codes(con, 1, ["s"]) == {"s": "N-01"}
    assert reason_codes(con, 1, ["s"]) == {"s": "N-02"}
