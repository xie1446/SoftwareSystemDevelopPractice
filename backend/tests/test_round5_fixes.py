# -*- coding: utf-8 -*-
"""Round 5 回归：导出公式注入、CSV 格式错误、切换库哈希校验、预检互斥、运行中禁止停用计划等。"""
from __future__ import annotations

import io
import sqlite3
import zipfile


def _db(path):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    return con


def _run_once(client, code, year=2027, ver=1, scope=0, continue_from=None):
    body = {"year": year, "ver": ver, "run_code": code, "scope": scope}
    if continue_from is not None:
        body["continue_from"] = continue_from
    return client.post("/api/runs", json=body)


def test_version_list_returns_full_columns(client):
    items = client.get("/api/meta/versions").json()["items"]
    assert items, "样例库应有数据版本"
    row = items[0]
    detail = client.get(f"/api/meta/versions/{row['year']}/{row['ver']}").json()
    for key in ("scale_cfg", "data_hash"):
        assert key in row
        assert row[key] == detail[key]


def test_export_neutralizes_formula_cells_and_meta_newline(client):
    # 姓名以公式字符开头；运行号含换行，均不得破坏 CSV/XLSX 安全或元信息首行
    r = client.post("/api/students", json={
        "student_id": "X01", "name": "=1+1", "junior_id": "C1",
        "total_score": 1, "tie_no": 1, "year": 2027, "ver": 1})
    assert r.status_code == 201, r.text
    run = _run_once(client, "META\nEVIL")
    assert run.status_code == 201, run.text
    rid = run.json()["run_id"]

    csv_resp = client.get("/api/exports/students", params={"run_id": rid, "format": "csv"})
    assert csv_resp.status_code == 200
    lines = csv_resp.content.decode("utf-8-sig").splitlines()
    assert lines[0].startswith("# run_code=META EVIL "), lines[0]
    assert "'=1+1" in "\n".join(lines)

    xlsx = client.get("/api/exports/students", params={"run_id": rid, "format": "xlsx"})
    assert xlsx.status_code == 200
    with zipfile.ZipFile(io.BytesIO(xlsx.content)) as zf:
        sheet_xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
    assert "<f" not in sheet_xml
    assert "'=1+1" in sheet_xml


def test_import_malformed_csv_returns_block_report(client):
    content = ("school_id,school_name,school_type\n" + "H9," + "x" * 140000 + ",H\n").encode()
    r = client.post("/api/imports/school", files={"file": ("bad.csv", content, "text/csv")})
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["code"] == "E-IMP-BLOCK"
    report = body["detail"]["report"]
    assert report["blocking_count"] == 1
    assert report["blocking"][0]["field"] == "format"


def test_precheck_rejects_while_run_in_progress(client, db_path):
    con = _db(db_path)
    try:
        con.execute(
            "INSERT INTO sim_run (run_code, year, ver, scope_batch, mode, status, oper)"
            " VALUES ('BUSY-PC', 2027, 1, 0, 1, 1, 'test')")
        con.commit()
    finally:
        con.close()
    r = client.post("/api/precheck", json={"year": 2027, "ver": 1})
    assert r.status_code == 409, r.text
    assert r.json()["code"] == "E-RUN-BUSY"


def test_plan_disable_blocked_while_run_running(client, db_path):
    run = _run_once(client, "R5-PLAN-BASE")
    assert run.status_code == 201, run.text
    con = _db(db_path)
    try:
        pid = con.execute(
            "SELECT plan_id FROM plan WHERE school_id='H1' AND batch=1").fetchone()[0]
        con.execute(
            "INSERT INTO sim_run (run_code, year, ver, scope_batch, mode, status, oper)"
            " VALUES ('R5-ACTIVE', 2027, 1, 0, 1, 1, 'test')")
        con.commit()
    finally:
        con.close()
    r = client.put(f"/api/plans/{pid}", json={"status": 0})
    assert r.status_code == 409, r.text
    assert r.json()["code"] == "E-CONFLICT"
    con = _db(db_path)
    try:
        assert con.execute("SELECT status FROM plan WHERE plan_id=?", (pid,)).fetchone()[0] == 1
        con.execute("DELETE FROM sim_run WHERE run_code='R5-ACTIVE'")
        con.commit()
    finally:
        con.close()
    r = client.put(f"/api/plans/{pid}", json={"status": 0})
    assert r.status_code == 200 and r.json()["status"] == 0


def test_switch_rejects_candidate_with_stale_hash(client, db_path):
    gen = db_path.parent / "zk_gen_4242_16.db"
    src = sqlite3.connect(db_path)
    out = sqlite3.connect(gen)
    try:
        src.backup(out)
        out.execute("UPDATE sys_version SET data_hash=?", ("0" * 64,))
        out.commit()
    finally:
        out.close()
        src.close()
    r = client.post("/api/data/use", json={"file": gen.name})
    assert r.status_code == 422, r.text
    assert r.json()["code"] == "E-VAL-001"
    assert "data_hash" in r.json()["message"]
    # 原运行库未被替换
    assert client.get("/api/meta/versions").json()["items"][0]["base_l"] == 600


def test_plan_attached_to_junior_school_blocks_p02(db_path):
    from engine import precheck
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        pid = con.execute("SELECT plan_id FROM plan WHERE school_id='H1' LIMIT 1").fetchone()[0]
        con.execute("UPDATE plan SET school_id='C1' WHERE plan_id=?", (pid,))
        con.commit()
        items = precheck.run(con, year=2027, ver=1, run_id=-1)
        p02 = next(i for i in items if i.code == "P-02")
        assert any("所属学校不存在或不是普通高中" in str(r[1]) for r in p02.sample)
    finally:
        con.close()


def test_p08_detects_residual_bid_log(client, db_path):
    from engine import precheck
    run = _run_once(client, "R5-P08-BASE")
    assert run.status_code == 201, run.text
    rid = run.json()["run_id"]
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        pid = con.execute("SELECT plan_id FROM plan LIMIT 1").fetchone()[0]
        con.execute(
            "INSERT INTO bid_log (run_id, batch, grad_no, vol_no, plan_id, student_id,"
            " action, reason_code, quota_before, quota_after) VALUES (?,3,1,1,?,?,'REJECT','N-06',1,1)",
            (rid, pid, "K01"))
        con.commit()
        items = precheck.run(con, year=2027, ver=1, run_id=-1)
        p08 = next(i for i in items if i.code == "P-08")
        assert any(r[0] == "bid_log" for r in p08.sample)
    finally:
        con.close()


def test_continuation_run_can_be_rerun(client):
    r1 = _run_once(client, "R5-CONT-B1", scope=1)
    assert r1.status_code == 201, r1.text
    r2 = _run_once(client, "R5-CONT-B2", scope=2, continue_from=r1.json()["run_id"])
    assert r2.status_code == 201, r2.text
    second = r2.json()
    rr = client.post(f"/api/runs/{second['run_id']}/rerun")
    assert rr.status_code == 201, rr.text
    body = rr.json()
    assert body["orig_run_id"] == second["run_id"]
    assert body["admitted"] == second["admitted"]
    assert all(c["ok"] for c in body["checks"])
    res = client.get(f"/api/runs/{body['run_id']}/result")
    assert res.status_code == 200
    assert res.json()["totals"]["admitted"] == second["admitted"]