# -*- coding: utf-8 -*-
"""第六轮独立审计回归：
- CSV 严格引号解析与初中可选整数字段的脏值拦截；
- 停用计划后主库统计 active 口径一致（总览/录取行/原因/分数分布/倒挂/守恒校验不崩溃）；
- 切换生成库候选库只允许单一数据版本；
- 重跑快照复制时归档同名历史 run_code，避免 uk_run_code 唯一约束冲突。"""
from __future__ import annotations

import pathlib
import sqlite3
import subprocess
import sys

from conftest import run_once
from app.core import db
from app.repositories import stats as stats_repo
from app.services import snapshot_store
from engine import batch as engine_batch
from engine import check as engine_check


def test_import_rejects_malformed_quoted_csv(client):
    content = (
        'school_id,school_name,school_type\n'
        'H97,"未闭合名称,H\n'
    ).encode("utf-8")
    r = client.post("/api/imports/school", files={"file": ("bad_quote.csv", content, "text/csv")})
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["code"] == "E-IMP-BLOCK"
    report = body["detail"]["report"]
    assert report["blocking_count"] == 1
    assert report["blocking"][0]["field"] == "format"


def test_import_rejects_garbage_optional_integers_for_junior_school(client):
    rows = [
        "school_id,school_name,school_type,recv_batch,total_quota,zz_flag",
        "J98,初中甲,J,,abc,0",
        "J99,初中乙,J,abc,,0",
    ]
    content = ("\n".join(rows) + "\n").encode("utf-8")
    r = client.post("/api/imports/school", files={"file": ("bad_j.csv", content, "text/csv")})
    assert r.status_code == 422, r.text
    report = r.json()["detail"]["report"]
    fields = {e["field"] for e in report["blocking"]}
    assert {"total_quota", "recv_batch"} <= fields, report


def test_active_plan_caliber_after_disable_for_main_stats(client, db_path):
    rid = run_once(client, run_code="R6-STATS-ACTIVE").json()["run_id"]
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        row = con.execute(
            "SELECT a.plan_id, a.student_id, COUNT(*) AS cnt FROM admission a"
            " WHERE a.run_id=? GROUP BY a.plan_id, a.student_id"
            " ORDER BY cnt DESC LIMIT 1", (rid,)).fetchone()
        assert row is not None
        pid = row["plan_id"]
    finally:
        con.close()

    r = client.put(f"/api/plans/{pid}", json={"status": 0})
    assert r.status_code == 200 and r.json()["status"] == 0, r.text

    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        total_adm = con.execute(
            "SELECT COUNT(*) FROM admission WHERE run_id=?", (rid,)).fetchone()[0]
        disabled_adm = con.execute(
            "SELECT COUNT(*) FROM admission WHERE run_id=? AND plan_id=?",
            (rid, pid)).fetchone()[0]
        assert disabled_adm >= 1

        ov = stats_repo.overview(con, rid)
        assert ov["admitted"] == total_adm - disabled_adm
        admitted_rows = stats_repo.admitted_rows(con, rid)
        assert all(x["plan_id"] != pid for x in admitted_rows)
        # 被停用计划录取的考生按 active 口径回到未录取名单并参与原因判码
        unadm = stats_repo.reason_counts(con, rid)
        assert any(x["student_id"] == row["student_id"] for x in unadm)
        buckets = stats_repo.score_buckets(con, rid, 10)
        assert sum(x["admitted"] for x in buckets) == total_adm - disabled_adm
    finally:
        con.close()


def test_check_c4_tolerates_transfer_from_disabled_plan(client, db_path):
    rid = run_once(client, run_code="R6-C4-DISABLED").json()["run_id"]
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        tr = con.execute(
            "SELECT from_plan_id FROM transfer_log WHERE run_id=? LIMIT 1",
            (rid,)).fetchone()
        assert tr is not None, "样例库基线运行应包含结转流水以覆盖停用来源计划场景"
        src_pid = tr["from_plan_id"]
    finally:
        con.close()

    r = client.put(f"/api/plans/{src_pid}", json={"status": 0})
    assert r.status_code == 200 and r.json()["status"] == 0, r.text

    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        results = engine_check.verify(con, rid)
        c4 = next(x for x in results if x.code == "C4-计划")
        assert c4.ok is False
        assert "结转来源不在当前有效计划账本中" in c4.detail
    finally:
        con.close()


def test_switch_rejects_candidate_with_multiple_versions(client, db_path):
    gen = db_path.parent / "zk_gen_6161_16.db"
    src = sqlite3.connect(db_path)
    out = sqlite3.connect(gen)
    try:
        src.backup(out)
        old = out.execute(
            "SELECT base_l, base_g1, grad_step, grad_cnt, ctrl_b1, ctrl_b2,"
            " ctrl_b3, ctrl_b4, zz_rate, p2_rate, data_hash FROM sys_version"
            " WHERE year=2027 AND ver=1").fetchone()
        out.execute(
            "INSERT INTO sys_version (year, ver, base_l, base_g1, grad_step, grad_cnt,"
            " ctrl_b1, ctrl_b2, ctrl_b3, ctrl_b4, zz_rate, p2_rate, data_hash, status)"
            " VALUES (2026, 1, ?,?,?,?,?,?,?,?,?,?,?,1)", old)
        out.commit()
    finally:
        out.close()
        src.close()
    r = client.post("/api/data/use", json={"file": gen.name})
    assert r.status_code == 422, r.text
    assert "仅支持一个数据版本" in r.json()["message"]
    # 原运行库未被替换
    assert client.get("/api/meta/versions").json()["items"][0]["year"] == 2027


def test_save_snapshot_from_conn_archives_conflicting_run_code(tmp_path, db_path):
    src_path = tmp_path / "src.db"
    dst_path = tmp_path / "dst.db"
    for target in (src_path, dst_path):
        s = sqlite3.connect(db_path)
        d = sqlite3.connect(target)
        try:
            s.backup(d)
        finally:
            d.close()
            s.close()

    src_con = db.connect(src_path)
    dst_con = db.connect(dst_path)
    try:
        hist_id = engine_batch.new_run(
            src_con, year=2027, ver=1, run_code="FINAL-CODE")
        tmp_id = engine_batch.new_run(
            src_con, year=2027, ver=1, run_code="TMP-FINAL-CODE")
        src_con.execute("UPDATE sim_run SET status=2 WHERE run_id IN (?,?)",
                        (hist_id, tmp_id))
        target_id = 99
        dst_con.execute(
            "INSERT INTO sim_run (run_id, run_code, year, ver, scope_batch, mode,"
            " status, oper) VALUES (?, 'FINAL-CODE', 2027, 1, 0, 2, 1, 'test')",
            (target_id,))
        meta = snapshot_store.save_snapshot_from_conn(src_con, tmp_id, dst_con, target_id)
        assert meta["run_id"] == target_id
        snap_path = snapshot_store.snapshot_db_path(dst_con, target_id)
        assert snap_path is not None and snap_path.exists()
        snap = sqlite3.connect(snap_path)
        try:
            codes = dict(snap.execute("SELECT run_id, run_code FROM sim_run").fetchall())
        finally:
            snap.close()
        assert codes[target_id] == "FINAL-CODE"
        assert codes[hist_id] == f"FINAL-CODE#R{hist_id}"
    finally:
        src_con.close()
        dst_con.close()


def test_scripts_support_db_arg_without_touching_runtime_db(tmp_path):
    """一键质检/脚本支持临时 --db 副本，避免误覆盖 data/zk_sim.db。"""
    root = pathlib.Path(__file__).resolve().parents[2]
    runtime_db = root / "data" / "zk_sim.db"
    before = (runtime_db.stat().st_size, runtime_db.stat().st_mtime_ns) if runtime_db.exists() else None
    scratch = tmp_path / "scratch.db"

    def run_cmd(*args):
        pc = subprocess.run([sys.executable, *args], cwd=root, capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
        assert pc.returncode == 0, f"{args}\n{pc.stdout}\n{pc.stderr}"
        return pc

    run_cmd("scripts/init_db.py", "--db", str(scratch))
    run_cmd("scripts/seed.py", "--db", str(scratch))
    run_cmd("scripts/check_data.py", "--db", str(scratch))
    out = run_cmd("engine/batch.py", "--db", str(scratch))
    assert "C1—C5" in out.stdout

    con = sqlite3.connect(scratch)
    try:
        assert con.execute("SELECT COUNT(*) FROM student").fetchone()[0] == 16
        row = con.execute("SELECT status, remark FROM sim_run ORDER BY run_id DESC LIMIT 1").fetchone()
        assert row[0] == 2 and "OK:P-01" in row[1]
    finally:
        con.close()
    after = (runtime_db.stat().st_size, runtime_db.stat().st_mtime_ns) if runtime_db.exists() else None
    assert after == before