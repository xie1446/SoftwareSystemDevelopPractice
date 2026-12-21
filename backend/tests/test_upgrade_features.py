# -*- coding: utf-8 -*-
"""本轮修复的自动化测试：CRUD、冻结、统计查询、导出、快照重跑与进度可读。"""
from __future__ import annotations

import io
import sqlite3

from conftest import run_once
from app.services import snapshot_store


def _run(client, code="2027-V1-R01"):
    r = run_once(client, run_code=code)
    assert r.status_code == 201, r.text
    return r.json()


def test_school_crud_plan_consistency_and_freeze(client):
    # 新增一所第三批无自招高中（总计划 12）
    r = client.post("/api/schools", json={
        "school_id": "H99", "school_name": "测试高中", "school_type": "H",
        "district": "测试区", "recv_batch": 3, "zz_flag": 0, "total_quota": 12})
    assert r.status_code == 201, r.text
    # 预览必须使用学校总计划，显式传入不一致的 total_quota 拒绝
    r = client.post("/api/plans/preview", json={"school_id": "H99", "total_quota": 99})
    assert r.status_code in (400, 409, 422) and r.json()["code"] == "E-VAL-001"
    r = client.post("/api/plans/preview", json={"school_id": "H99"})
    assert r.status_code == 200, r.text
    assert r.json()["split"] == {"zz": 0, "mb": 6, "tk": 6, "total": 12}
    assert sum(x["quota"] for x in r.json()["subplans"]) == 6
    # 生成、修订子计划（合计守恒）并删除
    r = client.post("/api/plans/generate", json={"year": 2027, "ver": 1, "school_id": "H99"})
    assert r.status_code == 201, r.text
    plans = client.get("/api/plans", params={"year": 2027, "ver": 1, "school_id": "H99"}).json()["items"]
    b2 = [p for p in plans if p["batch"] == 2]
    assert sum(p["init_quota"] for p in b2) == 6 and len(b2) >= 2
    # 修改学校总计划/接收批次与已有计划不一致 → 409
    r = client.put("/api/schools/H99", json={"total_quota": 6})
    assert r.status_code == 409 and r.json()["code"] == "E-CONFLICT"
    r = client.put("/api/schools/H99", json={"recv_batch": 4})
    assert r.status_code == 409 and r.json()["code"] == "E-CONFLICT"
    r = client.put("/api/schools/H99", json={"school_name": "测试高中改", "district": "新城区"})
    assert r.status_code == 200 and r.json()["school_name"] == "测试高中改"
    # 学校计划新增、修订、校验、删除（新学校单条第三批统招计划）
    r = client.post("/api/schools", json={
        "school_id": "H97", "school_name": "新增计划测试校", "school_type": "H",
        "district": "测试区", "recv_batch": 3, "zz_flag": 0, "total_quota": 2})
    assert r.status_code == 201, r.text
    r = client.post("/api/plans", json={
        "year": 2027, "ver": 1, "school_id": "H97", "batch": 3, "category": "TK",
        "init_quota": 2, "ctrl_line": 600})
    assert r.status_code == 201, r.text
    pid = r.json()["plan_id"]
    r = client.put(f"/api/plans/{pid}", json={"ctrl_line": 500})
    assert r.status_code in (400, 409, 422)
    r = client.put(f"/api/plans/{pid}", json={"init_quota": 2, "ctrl_line": 610})
    assert r.status_code == 200 and r.json()["ctrl_line"] == 610
    r = client.delete(f"/api/plans/{pid}")
    assert r.status_code == 200, r.text
    # 删除计划后把测试学校总计划同步为 0，避免影响后续基线运行预检
    r = client.put("/api/schools/H97", json={"total_quota": 0})
    assert r.status_code == 200, r.text
    # 初中新增并软删除（运行前可操作）
    r = client.post("/api/schools", json={
        "school_id": "J98", "school_name": "临时初中", "school_type": "J", "district": "测试区"})
    assert r.status_code == 201, r.text
    r = client.delete("/api/schools/J98")
    assert r.status_code == 200, r.text
    # 完成运行后：基础数据已冻结，学校显示名也不得再静默修改（R-YX-04）；旧快照保持可回看
    body = _run(client)
    frozen_eff = body["totals"]["eff"]
    r = client.put("/api/schools/H1", json={"school_name": "H1 显示名修改"})
    assert r.status_code == 409 and r.json()["code"] == "E-CONFLICT"
    # 影响计划一致性的字段修改同样被拒绝；旧运行快照保持冻结可回看
    r = client.put("/api/schools/H1", json={"total_quota": 999})
    assert r.status_code == 409 and r.json()["code"] == "E-CONFLICT"
    old = client.get(f"/api/runs/{body['run_id']}/result")
    assert old.status_code == 200 and old.json()["totals"]["eff"] == frozen_eff
    plan_id = client.get("/api/plans", params={"year": 2027, "ver": 1}).json()["items"][0]["plan_id"]
    r = client.put(f"/api/plans/{plan_id}", json={"init_quota": 99})
    assert r.status_code == 409 and r.json()["code"] == "E-CONFLICT"
    # 已被历史运行引用的计划不能物理删除，只允许停用
    r = client.delete(f"/api/plans/{plan_id}")
    assert r.status_code == 200 and r.json()["deleted"] is False \
        and r.json()["action"] == "disabled"
    rows = client.get("/api/plans", params={"year": 2027, "ver": 1}).json()["items"]
    row = next(p for p in rows if p["plan_id"] == plan_id)
    assert row["status"] == 0
    r = client.put(f"/api/plans/{plan_id}", json={"status": 1})
    assert r.status_code == 409 and r.json()["code"] == "E-CONFLICT"
    # 存在启用计划/有效引用的学校仍禁止删除
    r = client.delete("/api/schools/H99")
    assert r.status_code == 409 and r.json()["code"] == "E-CONFLICT"


def test_student_qualification_volunteer_crud(client):
    r = client.post("/api/students", json={
        "student_id": "T01", "name": "测试生", "junior_id": "C1",
        "total_score": 700, "tie_no": 1, "year": 2027, "ver": 1})
    assert r.status_code == 201, r.text
    assert client.post("/api/students", json={
        "student_id": "T01", "name": "重复", "junior_id": "C1",
        "total_score": 700, "tie_no": 1, "year": 2027, "ver": 1}).status_code == 409
    r = client.put("/api/students/T01", json={"total_score": 710, "name": "测试生改"})
    assert r.status_code == 200 and r.json()["total_score"] == 710
    # 志愿：跳号拒绝；新增连续志愿；删除后序号前移
    r = client.post("/api/volunteers", json={"student_id": "T01", "batch": 3, "vol_no": 2, "school_id": "H2"})
    assert r.status_code in (400, 409, 422)
    r = client.post("/api/volunteers", json={"student_id": "T01", "batch": 3, "vol_no": 1, "school_id": "H1"})
    assert r.status_code == 201, r.text
    r = client.post("/api/volunteers", json={"student_id": "T01", "batch": 3, "vol_no": 2, "school_id": "H2"})
    assert r.status_code == 201, r.text
    r = client.put("/api/volunteers/T01/3/2", json={"school_id": "H3"})
    assert r.status_code == 200 and r.json()["school_id"] == "H3"
    r = client.delete("/api/volunteers/T01/3/1")
    assert r.status_code == 200, r.text
    rows = client.get("/api/volunteers", params={"student_id": "T01"}).json()["items"]
    assert [(x["batch"], x["vol_no"], x["school_id"]) for x in rows] == [(3, 1, "H3")]
    # 第四批高中不接受一/二批志愿
    r = client.post("/api/volunteers", json={"student_id": "T01", "batch": 4, "vol_no": 1, "school_id": "H4"})
    assert r.status_code == 201, r.text
    # 自招资格 CRUD 与同校排名唯一
    r = client.post("/api/qualifications", json={
        "student_id": "T01", "school_id": "H1", "rank_no": 99, "qual_status": 1})
    assert r.status_code == 201, r.text
    r = client.put("/api/qualifications/T01/H1", json={"rank_no": 98, "score_snapshot": 710})
    assert r.status_code == 200 and r.json()["rank_no"] == 98
    r = client.delete("/api/qualifications/T01/H1")
    assert r.status_code == 200, r.text
    # 版本参数配置：非法参数拒绝，合法修改记录备注
    r = client.put("/api/meta/versions/2027/1", json={"base_l": 0, "base_g1": 720, "grad_step": 40})
    assert r.status_code in (400, 409, 422)
    r = client.put("/api/meta/versions/2027/1", json={"grad_cnt": 9})
    assert r.status_code in (400, 409, 422)
    r = client.put("/api/meta/versions/2027/1", json={
        "base_l": 600, "base_g1": 720, "grad_step": 40, "grad_cnt": 3,
        "ctrl_b1": 600, "ctrl_b2": 600, "ctrl_b3": 600, "ctrl_b4": 600,
        "remark": "参数测试"})
    assert r.status_code == 200, r.text
    assert "参数测试" in r.json()["remark"]
    # 删除学生
    r = client.delete("/api/students/T01")
    assert r.status_code == 200, r.text


def test_stats_levels_query_and_exports(client):
    first = _run(client)
    run_id = first["run_id"]
    plans = client.get("/api/stats/plans", params={"run_id": run_id}).json()["items"]
    assert plans
    for p in plans:
        for k in ("min_score", "min_score_tie_no", "last_student", "last_student_id",
                  "last_score", "last_vol_no", "last_tie_no"):
            assert k in p
        if p["admitted"] == 0:
            assert p["min_score"] == "无" and p["last_student"] == "无"
            assert p["min_score_tie_no"] == "无" and p["last_student_id"] == "无"
        else:
            assert p["min_score"] != "无" and p["last_student"] != "无"
    levels = client.get("/api/stats/levels", params={"run_id": run_id}).json()
    for k in ("school", "school_batch", "school_batch_category", "plan"):
        assert k in levels and levels[k]
    assert sum(r["admitted"] for r in levels["school"]) == sum(r["admitted"] for r in levels["plan"])
    assert levels["school"][0]["min_score"] is not None
    sc = client.get("/api/stats/score-distribution", params={"run_id": run_id}).json()
    assert sc["items"] and sc["gradient"] and len(sc["gradient"]) == 4
    reasons = client.get("/api/stats/reasons", params={"run_id": run_id}).json()["items"]
    assert reasons
    code = reasons[0]["code"]
    dr = client.get(f"/api/stats/reasons/{code}/students", params={"run_id": run_id}).json()
    assert dr["code"] == code and dr["total"] == reasons[0]["count"] and len(dr["items"]) == dr["total"]
    inv = client.get("/api/stats/inversion", params={"run_id": run_id}).json()
    for item in inv["items"]:
        for k in ("b2_last_student", "b2_last_score", "b2_last_vol_no", "b2_last_tie_no",
                  "b3_last_student", "b3_last_score", "b3_last_vol_no", "b3_last_tie_no"):
            assert k in item
    # 学校结果：完整名单 + 计划余额 + 最低分/末位字段
    sr = client.get("/api/schools/H1/result", params={"run_id": run_id}).json()
    assert sr["summary"] and sr["plans"] and sr["admissions"]
    assert all("actual_remain" in p and "min_score" in p for p in sr["plans"])
    for s in sr["summary"]:
        assert s["last_student"] != ""
        assert "last_student_id" in s
    # 初中结果：二批子计划 + 全部批次录取名单
    jr = client.get("/api/juniors/C1/result", params={"run_id": run_id}).json()
    assert "plans" in jr and "other_batches" in jr and "admissions" in jr
    assert jr["admissions"]
    # 计划名单：最低分与末位考生字段独立，无人录取显示“无”
    pid = plans[0]["plan_id"]
    pa = client.get(f"/api/plans/{pid}/admissions", params={"run_id": run_id}).json()
    for k in ("min_score", "min_score_tie_no", "last_student", "last_student_id",
              "last_score", "last_vol_no", "last_tie_no"):
        assert k in pa
    empty = next((p for p in plans if p["admitted"] == 0), None)
    if empty:
        ea = client.get(f"/api/plans/{empty['plan_id']}/admissions", params={"run_id": run_id}).json()
        assert ea["min_score"] == "无" and ea["last_student"] == "无" and ea["min_score_tie_no"] == "无"
    # CSV 导出首行含数据版本/口径，plans 表头含新增字段
    r = client.get("/api/exports/plans", params={"run_id": run_id, "format": "csv"})
    assert r.status_code == 200
    text = r.content.decode("utf-8-sig")
    first_line = text.splitlines()[0]
    assert "data_version=" in first_line and "caliber=" in first_line
    header = text.splitlines()[1]
    for col in ("min_score", "min_score_tie_no", "last_student", "last_student_id",
                "last_vol_no", "last_tie_no"):
        assert col in header
    for kind in ("score_distribution", "inversion"):
        r = client.get(f"/api/exports/{kind}", params={"run_id": run_id})
        assert r.status_code == 200 and "data_version=" in r.content.decode("utf-8-sig").splitlines()[0]
    # XLSX 导出
    r = client.get("/api/exports/plans", params={"run_id": run_id, "format": "xlsx"})
    assert r.status_code == 200
    assert "spreadsheetml" in r.headers.get("content-type", "")
    try:
        from openpyxl import load_workbook
    except ImportError:
        return
    wb = load_workbook(io.BytesIO(r.content), read_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    assert "# run_code=" in str(rows[0][0]) and "data_version=" in str(rows[0][0])
    assert "min_score" in list(rows[1])


def test_rerun_uses_original_snapshot_and_progress_readable(client, db_path):
    first = _run(client)
    orig_id = first["run_id"]
    # 修改主库当前输入（模拟冻结违规场景）
    con = sqlite3.connect(db_path)
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("UPDATE student SET total_score=100 WHERE student_id='K01'")
    con.commit()
    con.close()
    r = client.post(f"/api/runs/{orig_id}/rerun")
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["totals"] == first["totals"]
    assert d["admitted"] == first["admitted"]
    # 进度文件在运行中可读：写入独立进度文件后接口返回当前批次/梯度/志愿/余额
    con = sqlite3.connect(db_path)
    con.execute(
        "INSERT INTO sim_run (run_code, year, ver, scope_batch, mode, status, oper)"
        " VALUES ('LIVE-1', 2027, 1, 0, 1, 1, 'live')")
    live_id = con.execute("SELECT MAX(run_id) FROM sim_run").fetchone()[0]
    snapshot_store.write_progress(con, live_id, {
        "stage": "round", "batch": 2, "grad_no": 1, "vol_no": 2,
        "plan_id": 3, "action": "ADMIT", "student_id": "K01",
        "quota_before": 4, "quota_after": 3,
        "admitted": 5, "rounds": 7})
    con.commit()
    con.close()
    pr = client.get(f"/api/runs/{live_id}/progress")
    assert pr.status_code == 200, pr.text
    body = pr.json()
    assert body["current_batch"] == 2 and body["current_grad"] == 1
    assert body["current_vol"] == 2 and body["current_quota_before"] == 4
    assert body["current_quota_after"] == 3 and body["current_remain"] == 3
    assert body["status"] == 1

def test_first_gradient_preview_and_save(client, db_path):
    url = "/api/meta/versions/2027/1"
    before = client.get(url).json()
    # 16 人取第 2 名，边界同分时两人都应进入第一档。
    with sqlite3.connect(db_path) as con:
        con.execute("UPDATE student SET total_score=722 WHERE student_id='K02'")
    data = client.get(url + "/first-gradient").json()
    assert data == {"base_g1": 722, "students": 16, "target": 2, "included": 3}
    assert client.get(url).json() == before
    saved = client.put(url, json={"base_g1": data["base_g1"], "grad_cnt": 4})
    assert saved.status_code == 200
    assert client.get(url).json()["base_g1"] == 722
    assert run_once(client, "AUTO-G1").status_code == 201


def test_first_gradient_empty_and_single_student(client, db_path):
    with sqlite3.connect(db_path) as con:
        con.execute(
            "INSERT INTO sys_version (year, ver, base_l, base_g1, grad_step, grad_cnt,"
            " ctrl_b1, ctrl_b2, ctrl_b3, ctrl_b4, status)"
            " SELECT year, 2, base_l, base_g1, grad_step, grad_cnt,"
            " ctrl_b1, ctrl_b2, ctrl_b3, ctrl_b4, status FROM sys_version WHERE ver=1")
    url = "/api/meta/versions/2027/2/first-gradient"
    assert client.get(url).status_code == 400
    with sqlite3.connect(db_path) as con:
        con.execute("UPDATE student SET ver=2 WHERE student_id='K05'")
    assert client.get(url).json() == {"base_g1": 682, "students": 1, "target": 1, "included": 1}
