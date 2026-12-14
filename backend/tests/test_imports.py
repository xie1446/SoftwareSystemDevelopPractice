# -*- coding: utf-8 -*-
"""导入：阻塞级 422 带行号字段、警告级正常导入、报告可按 job_id 取回。"""
import io


def _csv(header, rows):
    buf = io.StringIO()
    buf.write(",".join(header) + "\n")
    for r in rows:
        buf.write(",".join(str(x) for x in r) + "\n")
    return buf.getvalue().encode("utf-8-sig")


def test_import_student_blocking_row_and_field(client):
    body = _csv(["student_id", "name", "junior_id", "total_score", "tie_no", "year", "ver"],
                [["X001", "测试生", "C1", 999, 1, 2027, 1]])
    r = client.post("/api/imports/student", files={"file": ("s.csv", body, "text/csv")})
    assert r.status_code == 422
    d = r.json()
    assert d["code"] == "E-IMP-BLOCK"
    rep = d["detail"]["report"]
    assert rep["blocking"][0]["row"] == 2
    assert rep["blocking"][0]["field"] == "total_score"
    assert rep["blocking"][0]["value"] == "999"
    assert client.get(f"/api/imports/{rep['job_id']}").status_code == 200


def test_import_school_ok(client):
    body = _csv(["school_id", "school_name", "school_type", "district", "recv_batch", "zz_flag", "total_quota"],
                [["H9", "测试高中", "H", "越秀", 3, 0, 4]])
    r = client.post("/api/imports/school", files={"file": ("school.csv", body, "text/csv")})
    assert r.status_code == 200
    rep = r.json()
    assert rep["imported"] == 1 and rep["blocking_count"] == 0
    assert client.get("/api/schools?keyword=H9").json()["total"] == 1


def test_import_volunteer_warning_kept(client):
    body = _csv(["student_id", "batch", "vol_no", "school_id"],
                [["K15", 2, 1, "H4"]])
    r = client.post("/api/imports/volunteer", files={"file": ("v.csv", body, "text/csv")})
    assert r.status_code == 200
    rep = r.json()
    assert rep["warning_count"] >= 1
    assert rep["warnings"][0]["level"] == "warning"


def test_import_unknown_kind(client):
    r = client.post("/api/imports/teachers", files={"file": ("x.csv", b"a\n1\n", "text/csv")})
    assert r.status_code == 400 and r.json()["code"] == "E-IMP-KIND"