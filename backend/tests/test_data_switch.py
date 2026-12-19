# -*- coding: utf-8 -*-
"""生成库切换：/api/data/generated、/api/data/use 的正常与拒绝路径。"""
from __future__ import annotations

import sqlite3


def _make_gen(db_path, name="zk_gen_1234_50.db", base_l=555):
    """复制当前测试库为一份“生成库”，改 base_l 便于区分，并清空 data_hash。"""
    dst = db_path.parent / name
    src = sqlite3.connect(db_path)
    out = sqlite3.connect(dst)
    try:
        src.backup(out)
        out.execute("UPDATE sys_version SET base_l=?, base_g1=?, data_hash=NULL",
                    (base_l, base_l + 120))
        out.commit()
    finally:
        out.close()
        src.close()
    return dst


def test_generated_list_and_switch(client, db_path):
    gen = _make_gen(db_path)
    snap = db_path.parent / "run_snapshots"
    snap.mkdir()
    (snap / "run_9.db").write_bytes(b"x")

    r = client.get("/api/data/generated")
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert [i["file"] for i in items] == [gen.name]
    assert items[0]["base_l"] == 555 and items[0]["students"] == 16

    r = client.post("/api/data/use", json={"file": gen.name})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["file"] == gen.name
    assert body["backup"].startswith("zk_sim_switch_")
    assert body["snapshots_archived"] and body["snapshots_archived"].endswith("_snapshots")
    assert body["current"]["base_l"] == 555 and body["current"]["students"] == 16
    assert body["hash_filled"] is True

    # 运行库已换成生成库的版本参数
    v = client.get("/api/meta/versions").json()["items"][0]
    assert v["base_l"] == 555 and v["ver"] == 1
    # 备份文件保留了旧运行库（base_l=600）
    backup = db_path.parent / "backup" / body["backup"]
    con = sqlite3.connect(backup)
    try:
        assert con.execute("SELECT base_l FROM sys_version").fetchone()[0] == 600
    finally:
        con.close()
    # 旧快照已归档到备份目录
    assert not (snap / "run_9.db").exists()
    archived = db_path.parent / "backup" / body["snapshots_archived"]
    assert (archived / "run_9.db").exists()
    # data_hash 已按引擎口径补写，预检 P-12 不再告警
    con = sqlite3.connect(db_path)
    try:
        h = con.execute("SELECT data_hash FROM sys_version WHERE year=2027 AND ver=1").fetchone()[0]
    finally:
        con.close()
    assert h and len(h) == 64
    pc = client.post("/api/precheck", json={"year": 2027, "ver": 1}).json()
    p12 = next(i for i in pc["items"] if i["code"] == "P-12")
    assert p12["ok"] is True


def test_generated_list_ignores_reserved_dbs(client, db_path):
    # case_slide.db / zk_sim.db 不在可切换列表里
    (db_path.parent / "case_slide.db").write_bytes(b"")
    items = client.get("/api/data/generated").json()["items"]
    assert items == []


def test_use_rejects_bad_names_and_missing(client):
    for name in ("../zk_sim.db", "zk_sim.db", "case_slide.db", "a/b.db", "..", ""):
        r = client.post("/api/data/use", json={"file": name})
        assert r.status_code in (422,), (name, r.status_code, r.text)
    r = client.post("/api/data/use", json={"file": "zk_gen_999_99.db"})
    assert r.status_code == 404
    assert r.json()["code"] == "E-NOT-FOUND"


def test_use_rejects_invalid_candidate(client, db_path):
    bad = db_path.parent / "zk_gen_1_1.db"
    con = sqlite3.connect(bad)
    con.execute("CREATE TABLE t(x)")
    con.commit()
    con.close()
    r = client.post("/api/data/use", json={"file": bad.name})
    assert r.status_code == 422
    assert r.json()["code"] == "E-VAL-001"


def test_use_rejects_candidate_failing_precheck(client, db_path):
    """候选库结构未通过 P-02/P-04 时必须拒绝切换且不改动运行库。"""
    gen = _make_gen(db_path, "zk_gen_1234_51.db")
    con = sqlite3.connect(gen)
    con.execute("UPDATE school SET zz_flag=1 WHERE school_id='H4'")
    con.commit()
    con.close()
    r = client.post("/api/data/use", json={"file": gen.name})
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["code"] == "E-VAL-001"
    assert "预检未通过" in body["message"]
    assert body["detail"] and body["detail"]["blocking"]
    assert client.get("/api/meta/versions").json()["items"][0]["base_l"] == 600


def test_use_blocks_when_run_running(client, db_path):
    gen = _make_gen(db_path)
    con = sqlite3.connect(db_path)
    con.execute("INSERT INTO sim_run (run_code, year, ver, oper, status) VALUES ('TEST-RUN', 2027, 1, 'test', 1)")
    con.commit()
    con.close()
    r = client.post("/api/data/use", json={"file": gen.name})
    assert r.status_code == 409
    assert r.json()["code"] == "E-RUN-BUSY"
    # 未切换：运行库仍是原参数
    assert client.get("/api/meta/versions").json()["items"][0]["base_l"] == 600


def test_delete_generated_only_removes_whitelisted_candidate(client, db_path):
    gen = _make_gen(db_path, "zk_gen_777_88.db")
    r = client.delete("/api/data/generated", params={"file": gen.name})
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "file": gen.name}
    assert not gen.exists()
    assert client.get("/api/data/generated").json()["items"] == []

    r = client.delete("/api/data/generated", params={"file": gen.name})
    assert r.status_code == 404 and r.json()["code"] == "E-NOT-FOUND"

    for bad in ("zk_sim.db", "case_slide.db", "../zk_sim.db", "a/b.db", "zk_gen_1.db", ""):
        r = client.delete("/api/data/generated", params={"file": bad})
        assert r.status_code == 422 and r.json()["code"] == "E-VAL-001", (bad, r.status_code, r.text)
    # 主库与保留库不受影响
    assert db_path.exists()
    assert client.get("/api/meta/versions").status_code == 200