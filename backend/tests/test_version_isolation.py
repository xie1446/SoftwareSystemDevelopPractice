"""同一库中保留两套计划，检查运行结果是否严格隔离。"""
import csv
import sqlite3
from contextlib import closing

import pytest

from conftest import run_once


@pytest.fixture(params=[(2027, 2), (2028, 1)])
def other_version(db_path, request):
    year, ver = request.param
    with closing(sqlite3.connect(db_path)) as con:
        con.execute("PRAGMA foreign_keys=ON")
        # 共用学校和初中，但另一版本只有一名考生。
        con.execute(
            "INSERT INTO sys_version (year, ver, base_l, base_g1, grad_step, grad_cnt,"
            " ctrl_b1, ctrl_b2, ctrl_b3, ctrl_b4, status)"
            " SELECT ?, ?, base_l, base_g1, grad_step, grad_cnt,"
            " ctrl_b1, ctrl_b2, ctrl_b3, ctrl_b4, status FROM sys_version", (year, ver))
        con.execute(
            "INSERT INTO plan (year, ver, school_id, batch, category, junior_id, init_quota, ctrl_line)"
            " SELECT ?, ?, school_id, batch, category, junior_id, init_quota, ctrl_line FROM plan",
            (year, ver))
        con.execute("INSERT INTO student (student_id, name, junior_id, total_score, tie_no, year, ver)"
                    " VALUES ('OTHER', '其他版本', 'C1', 750, 1, ?, ?)", (year, ver))
        con.execute("INSERT INTO volunteer (student_id, batch, vol_no, school_id)"
                    " VALUES ('OTHER', 3, 1, 'H1')")
        con.commit()
    return year, ver


def test_version_switch_and_history(client, other_version):
    first = run_once(client).json()
    rid = first["run_id"]
    assert first["quota_summary"]["init_quota"] == 34
    before = client.get(f"/api/stats/overview?run_id={rid}").json()
    assert (before["students"], before["admitted"], before["unadmitted"]) == (16, 15, 1)
    assert before["admit_rate"] == 0.9375
    assert sum(r["count"] for r in before["reasons"]) == 1

    # 切换后，当前结果与第一套数据的历史快照都要保持各自的统计口径。
    year, ver = other_version
    second = run_once(client, "OTHER-RUN", year, ver).json()
    rid2 = second["run_id"]
    current = client.get(f"/api/stats/overview?run_id={rid2}").json()
    assert (current["students"], current["admitted"], current["init_quota"]) == (1, 1, 34)
    assert client.get(f"/api/stats/overview?run_id={rid}").json() == before
    result = client.get(f"/api/runs/{rid}/result").json()
    assert [s["student_id"] for s in result["unadmitted"]] == ["K16"]
    assert len(result["summary"]) == 8
    assert result["totals"]["plans"] == 11
    assert all(c["ok"] for c in result["checks"])


def test_scoped_queries_and_exports(client, other_version):
    rid = run_once(client).json()["run_id"]
    params = {"run_id": rid}
    for url in ("students/OTHER/track", "plans/12/admissions"):
        assert client.get("/api/" + url, params=params).status_code == 404
    assert client.post("/api/experiments", json={
        "base_run_id": rid, "student_id": "OTHER",
        "volunteers": [{"batch": 3, "vol_no": 1, "school_id": "H1"}],
    }).status_code == 404

    for url in ("schools/H1/result", "juniors/C1/result"):
        plans = client.get("/api/" + url, params=params).json()["plans"]
        assert plans and all((p["year"], p["ver"]) == (2027, 1) for p in plans)
    scores = client.get("/api/stats/score-distribution", params=params).json()
    assert sum(r["admitted"] + r["unadmitted"] for r in scores["items"]) == 16
    assert sum(r["admitted"] + r["unadmitted"] for r in scores["gradient"]) == 15
    for kind, count in (("summary", 8), ("students", 16), ("reasons", 1), ("plans", 11)):
        response = client.get("/api/exports/" + kind, params=params)
        lines = response.content.decode("utf-8-sig").splitlines()
        rows = list(csv.DictReader(lines[1:]))
        assert len(rows) == count
        assert all(row.get("student_id") != "OTHER" for row in rows)


def test_bad_volunteer_only_blocks_own_version(client, db_path, other_version):
    with closing(sqlite3.connect(db_path)) as con:
        con.execute("UPDATE volunteer SET vol_no=2 WHERE student_id='OTHER'")
        con.commit()
    assert run_once(client).status_code == 201
    assert run_once(client, "BAD-OTHER", *other_version).status_code == 409
