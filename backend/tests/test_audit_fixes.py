# -*- coding: utf-8 -*-
"""审计修复回归测试：重跑清理、统一口径、导出、停用/软删除、哈希刷新与快照、生成器。"""
from __future__ import annotations

import csv
import io
import json
import sqlite3
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from conftest import run_once
from app import engine_adapter as engine
from app.core.errors import AppError
from app.services import import_service, run_service, snapshot_store

KINDS = ("summary", "details", "plans", "students", "reasons",
         "score_distribution", "inversion")


def _run(client, code="2027-V1-R01"):
    r = run_once(client, run_code=code)
    assert r.status_code == 201, r.text
    return r.json()


def _db(db_path):
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


def _detail_run_ids(db_path):
    con = _db(db_path)
    try:
        ids = set()
        for table in ("admission", "bid_log", "transfer_log"):
            ids |= {r[0] for r in con.execute(f"SELECT DISTINCT run_id FROM {table}")}
        return ids
    finally:
        con.close()


def _snapshot_path(db_path, run_id):
    return Path(db_path).parent / "run_snapshots" / f"run_{run_id}.db"


def _drop_input_snapshot(db_path, run_id):
    d = Path(db_path).parent / "run_snapshots"
    for name in (f"input_run_{run_id}.db", f"input_run_{run_id}.meta.json"):
        (d / name).unlink(missing_ok=True)


def _xlsx_first_row(content: bytes) -> str:
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        root = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
    row = root.find(".//m:sheetData/m:row", ns)
    return "".join(row.itertext())


def _xlsx_rows(content: bytes) -> list[list[str]]:
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        root = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
    out = []
    for row in root.findall(".//m:sheetData/m:row", ns):
        out.append(["".join(c.itertext()) for c in row.findall("m:c", ns)])
    return out


# ---------------------------------------------------------------- 一、重跑清理与回滚
def test_rerun_with_input_snapshot_cleans_main_and_keeps_history(client, db_path):
    first = _run(client, "RERUN-SNAP-1")
    old_id = first["run_id"]
    snap_dir = Path(db_path).parent / "run_snapshots"
    assert (snap_dir / f"input_run_{old_id}.db").exists()
    meta = json.loads((snap_dir / f"input_run_{old_id}.meta.json").read_text(encoding="utf-8"))
    assert meta["run_id"] == old_id and meta["data_hash"] == first["quota_summary"].get("data_hash", meta["data_hash"])

    r = client.post(f"/api/runs/{old_id}/rerun")
    assert r.status_code == 201, r.text
    new_id = r.json()["run_id"]
    assert new_id > old_id
    assert _detail_run_ids(db_path) == {new_id}
    con = _db(db_path)
    try:
        for table in ("admission", "bid_log", "transfer_log"):
            assert con.execute(f"SELECT COUNT(*) FROM {table} WHERE run_id<>?", (new_id,)).fetchone()[0] == 0
        total_views = con.execute("SELECT IFNULL(SUM(admitted),0) FROM v_result_summary").fetchone()[0]
        assert total_views == 15
        run_ids = [x[0] for x in con.execute("SELECT run_id FROM sim_run ORDER BY run_id")]
        assert old_id in run_ids and new_id in run_ids
        new_meta = json.loads((snap_dir / f"run_{new_id}.meta.json").read_text(encoding="utf-8"))
        assert new_meta["run_id"] == new_id and new_meta["admitted"] == 15
    finally:
        con.close()
    # 重跑快照中的运行摘要必须与主库最终运行号/运行编码一致，不得残留临时 TMP- 前缀
    listed = client.get(f"/api/runs/{new_id}").json()["run"]
    result_run = client.get(f"/api/runs/{new_id}/result").json()["run"]
    assert listed["run_code"] == result_run["run_code"]
    assert result_run["run_code"].endswith("-RE") and not result_run["run_code"].startswith("TMP-")
    head = client.get("/api/exports/details", params={"run_id": new_id}).content.decode(
        "utf-8-sig").splitlines()[0]
    assert f"run_code={listed['run_code']} " in head and "TMP-" not in head
    # 旧运行快照仍独立可查，且不包含新运行明细
    assert _snapshot_path(db_path, old_id).exists()
    old = client.get(f"/api/runs/{old_id}/result")
    assert old.status_code == 200 and len(old.json()["details"]) == 15
    snap = sqlite3.connect(_snapshot_path(db_path, old_id))
    try:
        old_snap_ids = {x[0] for x in snap.execute("SELECT DISTINCT run_id FROM admission")}
        assert old_snap_ids == {old_id}
    finally:
        snap.close()


def test_rerun_without_input_snapshot_falls_back_and_cleans(client, db_path):
    first = _run(client, "RERUN-NOSNAP-1")
    old_id = first["run_id"]
    _drop_input_snapshot(db_path, old_id)
    r = client.post(f"/api/runs/{old_id}/rerun")
    assert r.status_code == 201, r.text
    new_id = r.json()["run_id"]
    assert _detail_run_ids(db_path) == {new_id}
    con = _db(db_path)
    try:
        assert con.execute("SELECT IFNULL(SUM(admitted),0) FROM v_result_summary").fetchone()[0] == 15
    finally:
        con.close()
    assert client.get(f"/api/runs/{old_id}/result").status_code == 200
    assert client.get(f"/api/runs/{new_id}/result").json()["totals"]["admitted"] == 15


def test_rerun_failure_rolls_back_and_preserves_old(client, db_path, monkeypatch):
    first = _run(client, "RERUN-FAIL-1")
    old_id = first["run_id"]
    con = _db(db_path)
    try:
        old_adm = con.execute("SELECT COUNT(*) FROM admission WHERE run_id=?", (old_id,)).fetchone()[0]
        old_logs = con.execute("SELECT COUNT(*) FROM bid_log WHERE run_id=?", (old_id,)).fetchone()[0]
    finally:
        con.close()
    old_snap = _snapshot_path(db_path, old_id).read_bytes()

    def boom(*args, **kwargs):
        raise RuntimeError("注入重跑失败")

    monkeypatch.setattr(run_service.engine, "rerun", boom)
    r = client.post(f"/api/runs/{old_id}/rerun")
    assert r.status_code == 500
    assert r.json()["code"] == "E-RUN-FAILED"
    assert _detail_run_ids(db_path) == {old_id}
    con = _db(db_path)
    try:
        assert con.execute("SELECT COUNT(*) FROM admission WHERE run_id=?", (old_id,)).fetchone()[0] == old_adm
        assert con.execute("SELECT COUNT(*) FROM bid_log WHERE run_id=?", (old_id,)).fetchone()[0] == old_logs
        failed = con.execute(
            "SELECT status, remark FROM sim_run WHERE run_id<>? ORDER BY run_id DESC LIMIT 1",
            (old_id,)).fetchone()
        assert failed["status"] == 3 and "重跑失败" in (failed["remark"] or "")
        assert con.execute("SELECT IFNULL(SUM(admitted),0) FROM v_result_summary").fetchone()[0] == 15
    finally:
        con.close()
    assert _snapshot_path(db_path, old_id).read_bytes() == old_snap
    assert client.get(f"/api/runs/{old_id}/result").status_code == 200


def test_rerun_rejects_hash_mismatch(client, db_path):
    first = _run(client, "RERUN-HASH-1")
    old_id = first["run_id"]
    _drop_input_snapshot(db_path, old_id)
    con = _db(db_path)
    try:
        con.execute("UPDATE student SET total_score=599 WHERE student_id='K16'")
        con.commit()
    finally:
        con.close()
    r = client.post(f"/api/runs/{old_id}/rerun")
    assert r.status_code == 409 and r.json()["code"] == "E-RUN-HASH"
    assert _detail_run_ids(db_path) == {old_id}
    con = _db(db_path)
    try:
        assert con.execute("SELECT IFNULL(SUM(admitted),0) FROM v_result_summary").fetchone()[0] == 15
    finally:
        con.close()
    assert client.get(f"/api/runs/{old_id}/result").status_code == 200


# ---------------------------------------------------------------- 二、最低分/同分序号/末位考生统一口径
def test_min_score_tie_and_last_student_consistency(client, db_path):
    data = _run(client, "STATS-TIE-1")
    rid = data["run_id"]
    snap_path = _snapshot_path(db_path, rid)
    con = sqlite3.connect(snap_path)
    con.row_factory = sqlite3.Row
    try:
        chosen = con.execute(
            "SELECT a.plan_id, p.school_id, p.batch, COUNT(*) AS n"
            " FROM admission a JOIN plan p ON p.plan_id=a.plan_id"
            " WHERE a.run_id=? GROUP BY a.plan_id ORDER BY n DESC, a.plan_id LIMIT 1",
            (rid,)).fetchone()
        assert chosen is not None and chosen["n"] >= 2
        pid, sid, batch = chosen["plan_id"], chosen["school_id"], chosen["batch"]
        rows = con.execute(
            "SELECT student_id, seq_no FROM admission WHERE run_id=? AND plan_id=?"
            " ORDER BY seq_no, student_id", (rid, pid)).fetchall()
        assert len(rows) >= 2
        # 两名最低分同分考生：顺序靠后的 tie_no 更大，用于验证取最大 seq_no 的 tie_no
        con.execute("UPDATE admission SET total_score=111, tie_no=950 WHERE run_id=? AND plan_id=? AND student_id=?",
                    (rid, pid, rows[0]["student_id"]))
        con.execute("UPDATE admission SET total_score=111, tie_no=907 WHERE run_id=? AND plan_id=? AND student_id=?",
                    (rid, pid, rows[1]["student_id"]))
        if len(rows) >= 3:
            con.execute(
                "UPDATE admission SET total_score=250, tie_no=777 WHERE run_id=? AND plan_id=? AND student_id=?",
                (rid, pid, rows[-1]["student_id"]))
            expected_last_id = rows[-1]["student_id"]
            expected_last_score = 250
            expected_last_tie = 777
        else:
            expected_last_id = rows[1]["student_id"]
            expected_last_score = 111
            expected_last_tie = 907
        con.commit()
        last_log = con.execute(
            "SELECT a.student_id, a.seq_no, a.total_score, a.tie_no"
            " FROM admission a JOIN bid_log b ON b.run_id=a.run_id AND b.plan_id=a.plan_id"
            " AND b.student_id=a.student_id AND b.action='ADMIT'"
            " WHERE a.run_id=? AND a.plan_id=?"
            " ORDER BY b.log_id DESC LIMIT 1", (rid, pid)).fetchone()
        assert last_log is not None
        assert last_log["student_id"] == expected_last_id
        assert last_log["total_score"] == expected_last_score
        assert last_log["tie_no"] == expected_last_tie
    finally:
        con.close()

    expected_min_tie = 907
    plan_stat = next(p for p in client.get("/api/stats/plans", params={"run_id": rid}).json()["items"]
                     if p["plan_id"] == pid)
    assert plan_stat["min_score"] == 111
    assert plan_stat["min_score_tie_no"] == expected_min_tie
    assert plan_stat["last_student_id"] == last_log["student_id"]
    assert plan_stat["last_score"] == last_log["total_score"]
    assert plan_stat["last_tie_no"] == last_log["tie_no"]
    assert plan_stat["last_seq_no"] == last_log["seq_no"]

    adm = client.get(f"/api/plans/{pid}/admissions", params={"run_id": rid}).json()
    assert adm["min_score"] == 111 and adm["min_score_tie_no"] == expected_min_tie
    assert adm["last_student_id"] == plan_stat["last_student_id"]
    assert adm["last_score"] == plan_stat["last_score"]
    assert adm["last_tie_no"] == plan_stat["last_tie_no"]
    assert adm["last"] is not None and adm["last"]["student_id"] == plan_stat["last_student_id"]

    school = client.get(f"/api/schools/{sid}/result", params={"run_id": rid, "batch": batch}).json()
    srow = school["summary"][0]
    assert srow["min_score"] == 111 and srow["min_score_tie_no"] == expected_min_tie
    assert srow["last_student_id"] == plan_stat["last_student_id"]
    assert srow["last_score"] == plan_stat["last_score"]

    levels = client.get("/api/stats/levels", params={"run_id": rid}).json()
    g_batch = next(r for r in levels["school_batch"]
                   if r["school_id"] == sid and r["batch"] == batch)
    g_cat = next(r for r in levels["school_batch_category"]
                 if r["school_id"] == sid and r["batch"] == batch
                 and r["category"] == plan_stat["category"])
    assert g_batch["min_score"] == 111 and g_batch["min_score_tie_no"] == expected_min_tie
    assert g_cat["min_score"] == 111 and g_cat["min_score_tie_no"] == expected_min_tie
    lp = next(r for r in levels["plan"] if r["plan_id"] == pid)
    assert lp["min_score_tie_no"] == plan_stat["min_score_tie_no"]
    assert lp["last_student_id"] == plan_stat["last_student_id"]

    # 导出 CSV 与 XLSX 字段一致
    resp = client.get("/api/exports/plans", params={"run_id": rid})
    lines = resp.content.decode("utf-8-sig").splitlines()
    parsed = list(csv.DictReader(lines[1:]))
    exp = next(r for r in parsed if int(r["plan_id"]) == pid)
    assert int(exp["min_score"]) == 111 and int(exp["min_score_tie_no"]) == expected_min_tie
    assert exp["last_student_id"] == plan_stat["last_student_id"]
    xrows = _xlsx_rows(client.get("/api/exports/plans", params={"run_id": rid, "format": "xlsx"}).content)
    xh = xrows[1]
    xp = next(dict(zip(xh, row)) for row in xrows[2:] if int(row[xh.index("plan_id")]) == pid)
    assert xp["min_score_tie_no"] == exp["min_score_tie_no"]
    assert xp["last_student_id"] == exp["last_student_id"]


def test_four_level_empty_groups_all_show_no(client, db_path):
    rid = _run(client, "EMPTY-GROUP-1")["run_id"]
    snap = sqlite3.connect(_snapshot_path(db_path, rid))
    try:
        for t in ("transfer_log", "bid_log", "admission"):
            snap.execute(f"DELETE FROM {t} WHERE run_id=?", (rid,))
        snap.commit()
    finally:
        snap.close()
    levels = client.get("/api/stats/levels", params={"run_id": rid}).json()
    no_fields = ("min_score", "min_score_tie_no", "last_student", "last_student_id",
                 "last_score", "last_total_score", "last_vol_no", "last_tie_no",
                 "last_student_tie_no", "last_grad_no", "last_seq_no")
    assert levels["plan"]
    for level in ("school", "school_batch", "school_batch_category", "plan"):
        for row in levels[level]:
            assert row["admitted"] == 0
            for k in no_fields:
                assert row[k] == "无", (level, row.get("plan_id"), k, row[k])
    # 概览与导出空态统一输出“无”
    ov = client.get("/api/stats/overview", params={"run_id": rid}).json()
    assert ov["admitted"] == 0 and ov["remain"] == ov["eff_quota"]
    for kind in ("summary", "plans"):
        lines = client.get(f"/api/exports/{kind}", params={"run_id": rid}).content.decode("utf-8-sig").splitlines()
        rows = list(csv.DictReader(lines[1:]))
        assert rows
        fields = ("min_score", "last_student", "last_score") if kind == "summary" else (
            "min_score", "min_score_tie_no", "last_student", "last_student_id",
            "last_score", "last_vol_no", "last_tie_no")
        for row in rows:
            for k in fields:
                assert row[k] == "无", (kind, k, row[k])
            assert all(v not in ("", None) for v in row.values())


# ---------------------------------------------------------------- 三、导出首行
def test_all_exports_meta_line_has_real_hash_and_matches_xlsx(client):
    rid = _run(client, "EXPORT-META-1")["run_id"]
    run = client.get(f"/api/runs/{rid}").json()["run"]
    digest = run["data_hash"]
    assert digest and len(digest) == 64
    for kind in KINDS:
        r = client.get(f"/api/exports/{kind}", params={"run_id": rid})
        assert r.status_code == 200, (kind, r.text)
        lines = r.content.decode("utf-8-sig").splitlines()
        first = lines[0]
        assert first.startswith("# run_code=") and f"run_id={rid}" in first
        assert f"data_hash={digest}" in first and "params=" in first and "caliber=" in first
        assert "data_hash=n/a" not in first
        rx = client.get(f"/api/exports/{kind}", params={"run_id": rid, "format": "xlsx"})
        assert rx.status_code == 200, (kind, rx.text)
        assert _xlsx_first_row(rx.content) == first


# ---------------------------------------------------------------- 四、停用计划与学校软删除
def test_disable_plan_draft_precheck_and_engine_exclusion(client, db_path):
    con = _db(db_path)
    try:
        pid = con.execute(
            "SELECT plan_id FROM plan WHERE school_id='H2' AND batch=3 LIMIT 1").fetchone()[0]
    finally:
        con.close()
    r = client.put(f"/api/plans/{pid}", json={"status": 0})
    assert r.status_code == 200 and r.json()["status"] == 0
    pre = client.post("/api/precheck", json={"year": 2027, "ver": 1}).json()
    assert pre["blocking"] == [], pre["blocking"]
    assert pre["passed"] is True
    run = _run(client, "DISABLED-PLAN-1")
    assert run["admitted"] > 0
    assert run["totals"]["plans"] == 10
    con = _db(db_path)
    try:
        assert con.execute("SELECT COUNT(*) FROM admission WHERE run_id=? AND plan_id=?",
                           (run["run_id"], pid)).fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM bid_log WHERE run_id=? AND plan_id=?",
                           (run["run_id"], pid)).fetchone()[0] == 0
        assert con.execute("SELECT status FROM plan WHERE plan_id=?", (pid,)).fetchone()[0] == 0
    finally:
        con.close()


def test_referenced_plan_can_only_be_disabled(client):
    rid = _run(client, "PLAN-REF-1")["run_id"]
    plans = client.get("/api/stats/plans", params={"run_id": rid}).json()["items"]
    pid = next(p["plan_id"] for p in plans if p["admitted"] > 0)
    r = client.put(f"/api/plans/{pid}", json={"init_quota": 99})
    assert r.status_code == 409 and r.json()["code"] == "E-CONFLICT"
    r = client.put(f"/api/plans/{pid}", json={"status": 0})
    assert r.status_code == 200 and r.json()["status"] == 0
    r = client.delete(f"/api/plans/{pid}")
    assert r.status_code == 200 and r.json()["deleted"] is False and r.json()["action"] == "disabled"
    listed = client.get("/api/plans", params={"year": 2027, "ver": 1}).json()["items"]
    assert any(p["plan_id"] == pid and p["status"] == 0 for p in listed)
    assert client.get(f"/api/runs/{rid}/result").status_code == 200


def test_school_soft_delete_filters_conflicts_and_disabled_references(client, db_path):
    # 新建无引用学校 → 可软删除；默认列表隐藏，显式筛选可见
    r = client.post("/api/schools", json={
        "school_id": "H95", "school_name": "临时高中", "school_type": "H",
        "district": "测试区", "recv_batch": 3, "zz_flag": 0, "total_quota": 0})
    assert r.status_code == 201, r.text
    r = client.delete("/api/schools/H95")
    assert r.status_code == 200 and r.json()["status"] == 0
    rows = client.get("/api/schools", params={"school_type": "H", "size": 100}).json()["items"]
    assert all(x["school_id"] != "H95" for x in rows)
    rows = client.get("/api/schools", params={"include_disabled": True, "size": 100}).json()["items"]
    assert any(x["school_id"] == "H95" and x["status"] == 0 for x in rows)
    rows = client.get("/api/schools", params={"status": "disabled", "size": 100}).json()["items"]
    assert [x["school_id"] for x in rows if x["school_id"] == "H95"]
    detail = client.get("/api/schools/H95").json()
    assert detail["status"] == 0
    # 停用学校不能再建计划、志愿、自招资格
    assert client.post("/api/plans", json={
        "year": 2027, "ver": 1, "school_id": "H95", "batch": 4, "category": "TK",
        "init_quota": 0, "ctrl_line": 600}).status_code in (400, 422)
    assert client.post("/api/volunteers", json={
        "student_id": "K01", "batch": 3, "vol_no": 1, "school_id": "H95"}).status_code in (400, 422)
    assert client.post("/api/qualifications", json={
        "student_id": "K01", "school_id": "H95", "rank_no": 9, "qual_status": 1}).status_code in (400, 422)
    # 停用初中不能关联考生
    r = client.post("/api/schools", json={
        "school_id": "J95", "school_name": "临时初中", "school_type": "J", "district": "测试区"})
    assert r.status_code == 201, r.text
    assert client.delete("/api/schools/J95").status_code == 200
    assert client.post("/api/students", json={
        "student_id": "T95", "name": "临时生", "junior_id": "J95",
        "total_score": 650, "tie_no": 1, "year": 2027, "ver": 1}).status_code in (400, 422)
    # 有引用/启用计划的学校禁止删除
    r = client.delete("/api/schools/H1")
    assert r.status_code == 409 and r.json()["code"] == "E-CONFLICT"
    r = client.delete("/api/schools/C1")
    assert r.status_code == 409 and r.json()["code"] == "E-CONFLICT"


def test_disabled_school_excluded_from_precheck_engine(client, db_path):
    con = _db(db_path)
    try:
        con.execute("UPDATE school SET status=0 WHERE school_id='H2'")
        con.execute("UPDATE plan SET status=0 WHERE school_id='H2'")
        con.commit()
    finally:
        con.close()
    from app.services.input_hash import refresh_data_hash
    with _db(db_path) as con:
        refresh_data_hash(con, 2027, 1)
        con.commit()
    pre = client.post("/api/precheck", json={"year": 2027, "ver": 1}).json()
    assert pre["blocking"] == [], pre["blocking"]
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from engine import batch as batch_engine
    con = _db(db_path)
    try:
        loaded = batch_engine.load_plans(con, 2027, 1)
        assert loaded and all(p["school_id"] != "H2" for p in loaded)
    finally:
        con.close()
    run = _run(client, "DISABLED-SCHOOL-1")
    con = _db(db_path)
    try:
        assert con.execute(
            "SELECT COUNT(*) FROM admission a JOIN plan p ON p.plan_id=a.plan_id"
            " WHERE a.run_id=? AND p.school_id='H2'", (run["run_id"],)).fetchone()[0] == 0
        assert con.execute(
            "SELECT COUNT(*) FROM bid_log b JOIN plan p ON p.plan_id=b.plan_id"
            " WHERE b.run_id=? AND p.school_id='H2'", (run["run_id"],)).fetchone()[0] == 0
    finally:
        con.close()


# ---------------------------------------------------------------- 五、data_hash 刷新与快照绑定
def _assert_hash_synced(db_path):
    con = _db(db_path)
    try:
        stored = con.execute("SELECT data_hash FROM sys_version WHERE year=2027 AND ver=1").fetchone()[0]
        calc = engine.data_hash(con, year=2027, ver=1)
        assert stored and stored == calc
        return stored
    finally:
        con.close()


def test_data_hash_refresh_after_every_kind_of_write(client, db_path):
    _assert_hash_synced(db_path)
    # 学校 CRUD（全局表刷新所有版本）
    r = client.post("/api/schools", json={
        "school_id": "H96", "school_name": "哈希测试校", "school_type": "H",
        "district": "测试区", "recv_batch": 4, "zz_flag": 0, "total_quota": 4})
    assert r.status_code == 201, r.text
    _assert_hash_synced(db_path)
    assert client.put("/api/schools/H96", json={"school_name": "哈希测试校改"}).status_code == 200
    _assert_hash_synced(db_path)
    # 计划 CRUD
    r = client.post("/api/plans", json={
        "year": 2027, "ver": 1, "school_id": "H96", "batch": 4, "category": "TK",
        "init_quota": 4, "ctrl_line": 600})
    assert r.status_code == 201, r.text
    pid = r.json()["plan_id"]
    _assert_hash_synced(db_path)
    assert client.put(f"/api/plans/{pid}", json={"ctrl_line": 610}).status_code == 200
    _assert_hash_synced(db_path)
    assert client.delete(f"/api/plans/{pid}").status_code == 200
    _assert_hash_synced(db_path)
    # 考生 CRUD
    r = client.post("/api/students", json={
        "student_id": "T91", "name": "哈希测试生", "junior_id": "C1",
        "total_score": 660, "tie_no": 7, "year": 2027, "ver": 1})
    assert r.status_code == 201, r.text
    _assert_hash_synced(db_path)
    assert client.put("/api/students/T91", json={"total_score": 661}).status_code == 200
    _assert_hash_synced(db_path)
    # 志愿 CRUD
    r = client.post("/api/volunteers", json={
        "student_id": "T91", "batch": 3, "vol_no": 1, "school_id": "H2"})
    assert r.status_code == 201, r.text
    _assert_hash_synced(db_path)
    assert client.put("/api/volunteers/T91/3/1", json={"school_id": "H3"}).status_code == 200
    _assert_hash_synced(db_path)
    assert client.delete("/api/volunteers/T91/3/1").status_code == 200
    _assert_hash_synced(db_path)
    # 自招资格 CRUD
    r = client.post("/api/qualifications", json={
        "student_id": "T91", "school_id": "H1", "rank_no": 8, "qual_status": 1})
    assert r.status_code == 201, r.text
    _assert_hash_synced(db_path)
    assert client.put("/api/qualifications/T91/H1", json={"rank_no": 9}).status_code == 200
    _assert_hash_synced(db_path)
    assert client.delete("/api/qualifications/T91/H1").status_code == 200
    _assert_hash_synced(db_path)
    assert client.delete("/api/students/T91").status_code == 200
    _assert_hash_synced(db_path)
    # CSV 导入
    csv_bytes = ("student_id,name,junior_id,total_score,tie_no,year,ver\n"
                 "T92,导入测试生,C1,602,3,2027,1\n").encode("utf-8-sig")
    report = import_service.import_csv(_db(db_path), "student", "students.csv", csv_bytes)
    assert report["imported"] == 1
    _assert_hash_synced(db_path)
    # 参数版本修改
    r = client.put("/api/meta/versions/2027/1", json={
        "base_l": 600, "base_g1": 720, "grad_step": 40, "grad_cnt": 3,
        "ctrl_b1": 600, "ctrl_b2": 600, "ctrl_b3": 600, "ctrl_b4": 600,
        "remark": "hash-refresh-test"})
    assert r.status_code == 200, r.text
    _assert_hash_synced(db_path)
    # 软删除学校
    assert client.delete("/api/schools/H96").status_code == 200
    _assert_hash_synced(db_path)


def test_input_snapshot_bound_to_run_and_failure_aborts(client, db_path):
    rid = _run(client, "SNAP-BIND-1")["run_id"]
    d = Path(db_path).parent / "run_snapshots"
    in_db, in_meta = d / f"input_run_{rid}.db", d / f"input_run_{rid}.meta.json"
    out_db, out_meta = d / f"run_{rid}.db", d / f"run_{rid}.meta.json"
    assert in_db.exists() and in_meta.exists() and out_db.exists() and out_meta.exists()
    meta = json.loads(in_meta.read_text(encoding="utf-8"))
    om = json.loads(out_meta.read_text(encoding="utf-8"))
    con = _db(db_path)
    try:
        h = con.execute("SELECT data_hash FROM sys_version WHERE year=2027 AND ver=1").fetchone()[0]
    finally:
        con.close()
    assert meta["run_id"] == rid and meta["data_hash"] == h
    ic = sqlite3.connect(in_db)
    try:
        assert ic.execute("SELECT data_hash FROM sys_version WHERE year=2027 AND ver=1").fetchone()[0] == h
    finally:
        ic.close()
    assert om["run_id"] == rid and om["data_hash"] == h and om["admitted"] == 15
    # 即使输入快照与原运行哈希文件名冲突，新运行也必须绑定自己的 run_id
    rid2 = _run(client, "SNAP-BIND-2")["run_id"]
    assert rid2 != rid and (d / f"input_run_{rid2}.db").exists()
    assert json.loads((d / f"input_run_{rid2}.meta.json").read_text(encoding="utf-8"))["run_id"] == rid2

    # 快照保存失败必须中止运行并明确置失败
    def fail_snapshot(*args, **kwargs):
        raise AppError("E-RUN-SNAPSHOT", "模拟输入快照失败", 500)

    orig = snapshot_store.save_input_snapshot
    snapshot_store.save_input_snapshot = fail_snapshot
    try:
        r = run_once(client, run_code="SNAP-FAIL-1")
        assert r.status_code == 500 and r.json()["code"] == "E-RUN-SNAPSHOT"
    finally:
        snapshot_store.save_input_snapshot = orig
    con = _db(db_path)
    try:
        row = con.execute("SELECT run_id, status, remark FROM sim_run ORDER BY run_id DESC LIMIT 1").fetchone()
        assert row["status"] == 3 and "输入快照保存失败" in (row["remark"] or "")
        assert con.execute("SELECT COUNT(*) FROM admission WHERE run_id=?", (row["run_id"],)).fetchone()[0] == 0
    finally:
        con.close()


def test_overview_transfer_net_quota_conserved(client):
    rid = _run(client, "OVERVIEW-NET-1")["run_id"]
    ov = client.get("/api/stats/overview", params={"run_id": rid}).json()
    assert ov["transfer_in"] == ov["transfer_out"] > 0
    assert ov["eff_quota"] == ov["init_quota"] - ov["transfer_out"] + ov["transfer_in"]
    assert ov["eff_quota"] == 34 and ov["remain"] == ov["eff_quota"] - ov["admitted"]
    assert ov["rate"] == ov["plan_rate"] == ov["actual_rate"] == round(15 / 34, 4)
    assert ov["booked_remain"] == ov["actual_remain"] == ov["remain"] == 19
    plans = client.get("/api/stats/plans", params={"run_id": rid}).json()["items"]
    assert sum(p["eff_quota"] for p in plans) == ov["eff_quota"]
    assert sum(p["admitted"] for p in plans) == ov["admitted"]
    assert sum(p["remain"] for p in plans) == ov["remain"]
    levels = client.get("/api/stats/levels", params={"run_id": rid}).json()
    assert sum(r["admitted"] for r in levels["school_batch"]) == ov["admitted"]


# ---------------------------------------------------------------- 六、生成器配额与现实性
def test_generator_quota_ratio_and_realistic_structure(tmp_path):
    from scripts import gen_bigdata
    out1 = tmp_path / "g1.db"
    out2 = tmp_path / "g2.db"
    c1 = gen_bigdata.build(out1, n_stu=600, n_high=12, n_jun=8, seed=1234)
    c2 = gen_bigdata.build(out2, n_stu=600, n_high=12, n_jun=8, seed=1234)
    assert c1["quota_ratio"] == 0.50
    assert 0.45 <= c1["quota"] / c1["students"] <= 0.55
    assert c1["base_g1_auto"] is True
    assert c1["quota"] == c2["quota"] and c1["plans"] == c2["plans"]
    assert c1["data_hash"] == c2["data_hash"]
    con = sqlite3.connect(out1)
    con.row_factory = sqlite3.Row
    try:
        quotas = [r["total_quota"] for r in con.execute(
            "SELECT total_quota FROM school WHERE school_type='H' ORDER BY school_id")]
        assert min(quotas) >= 2 and max(quotas) > min(quotas)
        for h in con.execute("SELECT school_id, recv_batch, total_quota FROM school WHERE school_type='H'"):
            plans = con.execute(
                "SELECT batch, category, init_quota FROM plan WHERE school_id=?", (h["school_id"],)).fetchall()
            if h["recv_batch"] == 4:
                assert all(p["batch"] == 4 and p["category"] == "TK" for p in plans)
                assert sum(p["init_quota"] for p in plans) == h["total_quota"]
            else:
                p1 = sum(p["init_quota"] for p in plans if p["batch"] == 1)
                p2 = sum(p["init_quota"] for p in plans if p["batch"] == 2)
                p3 = sum(p["init_quota"] for p in plans if p["batch"] == 3)
                assert p1 + p2 + p3 == h["total_quota"]
                assert p2 == h["total_quota"] * 50 // 100
        assert con.execute("SELECT COUNT(*) FROM plan WHERE batch IN (1,2) AND school_id IN "
                           "(SELECT school_id FROM school WHERE recv_batch=4)").fetchone()[0] == 0
    finally:
        con.close()
    # 非法配额比例被拒绝
    try:
        gen_bigdata.allocate_school_quotas(100, 5, quota_ratio=1.2)
        assert False, "应当拒绝非法配额比例"
    except ValueError:
        pass


def test_generator_auto_g1_matches_catalog_first_gradient(tmp_path):
    """生成器自动前 10% G1 必须与系统 /first-gradient 服务口径逐字段一致。"""
    from scripts import gen_bigdata
    from app.services import catalog_service
    out = tmp_path / "g_g1.db"
    c = gen_bigdata.build(out, n_stu=500, n_high=9, n_jun=6, seed=2027)
    assert c["base_g1_auto"] is True
    con = sqlite3.connect(out)
    con.row_factory = sqlite3.Row
    try:
        preview = catalog_service.first_gradient(con, 2027, 1)
        ver = con.execute(
            "SELECT base_l, base_g1, grad_step, grad_cnt, scale_cfg FROM sys_version"
            " WHERE year=2027 AND ver=1").fetchone()
        assert preview["base_g1"] == c["base_g1"] == ver["base_g1"]
        assert preview["students"] == c["students"] == 500
        assert preview["target"] == c["g1_target"]
        assert preview["included"] == c["g1_included"]
        scale = json.loads(ver["scale_cfg"])
        assert scale["g1_target"] == preview["target"]
        assert scale["g1_included"] == preview["included"]
        assert ver["grad_cnt"] == c["grad_cnt"]
    finally:
        con.close()