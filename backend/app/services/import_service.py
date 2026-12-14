# -*- coding: utf-8 -*-
"""CSV 导入与校验（V-01—V-08）。

原则：
  - 阻塞级错误一条都不写库，整份回滚，报告定位到行号与字段；
  - 警告级照常导入，写入报告；
  - 报告落盘 data/imports/<job_id>.json，接口可按 job_id 取回。
"""
from __future__ import annotations

import csv
import io
import json
import sqlite3
import uuid
from datetime import datetime

from ..core.config import IMPORT_DIR
from ..core.db import tx
from ..core.errors import AppError

BATCH_CAP = {1: 1, 2: 3, 3: 6, 4: 6}
KINDS = ("school", "student", "plan", "volunteer", "zz")
REQUIRED = {
    "school": ["school_id", "school_name", "school_type"],
    "student": ["student_id", "name", "junior_id", "total_score", "tie_no", "year", "ver"],
    "plan": ["year", "ver", "school_id", "batch", "category", "init_quota", "ctrl_line"],
    "volunteer": ["student_id", "batch", "vol_no", "school_id"],
    "zz": ["student_id", "school_id", "qual_status", "rank_no"],
}


def _err(row, field, value, msg, level="blocking"):
    return {"row": row, "field": field, "value": value, "message": msg, "level": level}


def _int(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def _read(content: bytes) -> tuple[list[dict], list[str]]:
    text = content.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    header = [h.strip() for h in (reader.fieldnames or [])]
    return list(reader), header


def _check_header(kind, header, errors):
    missing = [c for c in REQUIRED[kind] if c not in header]
    if missing:
        errors.append(_err(0, ",".join(missing), "", f"缺少必填列：{', '.join(missing)}"))


def _validate_school(con, rows, errors):
    out, seen = [], set()
    for i, r in enumerate(rows, start=2):
        r = {(k or "").strip(): (v or "").strip() for k, v in r.items()}
        sid, name, typ = r.get("school_id"), r.get("school_name"), r.get("school_type")
        if not sid or not name:
            errors.append(_err(i, "school_id/school_name", f"{sid}/{name}", "编号与名称必填"))
            continue
        if typ not in ("H", "J"):
            errors.append(_err(i, "school_type", typ, "只能是 H 或 J"))
            continue
        if sid in seen or con.execute("SELECT 1 FROM school WHERE school_id=?", (sid,)).fetchone():
            errors.append(_err(i, "school_id", sid, "学校编号重复"))
            continue
        seen.add(sid)
        recv = _int(r.get("recv_batch")) if r.get("recv_batch") else None
        quota = _int(r.get("total_quota")) if r.get("total_quota") else None
        zz = _int(r.get("zz_flag") or 0)
        if typ == "H":
            if recv not in (3, 4):
                errors.append(_err(i, "recv_batch", recv, "高中必须有且只有一个统招接收批次（3 或 4）"))
                continue
            if quota is None or quota < 0:
                errors.append(_err(i, "total_quota", quota, "总计划必须是非负整数"))
                continue
        else:
            if recv is not None or quota is not None:
                errors.append(_err(i, "recv_batch/total_quota", f"{recv}/{quota}", "初中不得带批次与总计划"))
                continue
        if zz not in (0, 1):
            errors.append(_err(i, "zz_flag", zz, "自招标志只能是 0 或 1"))
            continue
        out.append({"school_id": sid, "school_name": name, "school_type": typ,
                    "district": r.get("district") or None, "recv_batch": recv,
                    "zz_flag": zz, "total_quota": quota})
    return out


def _validate_student(con, rows, errors):
    out, seen_id, seen_tie = [], set(), set()
    for i, r in enumerate(rows, start=2):
        r = {(k or "").strip(): (v or "").strip() for k, v in r.items()}
        sid, name, jid = r.get("student_id"), r.get("name"), r.get("junior_id")
        score, tie = _int(r.get("total_score")), _int(r.get("tie_no"))
        year, ver = _int(r.get("year")), _int(r.get("ver"))
        if not sid or not name or not jid:
            errors.append(_err(i, "student_id/name/junior_id", f"{sid}/{name}/{jid}", "三项均必填"))
            continue
        if score is None or not 0 <= score <= 810:
            errors.append(_err(i, "total_score", r.get("total_score"), "总分必须是 0—810 的整数"))
            continue
        if tie is None or tie < 1:
            errors.append(_err(i, "tie_no", r.get("tie_no"), "同分序号必须是 ≥1 的整数"))
            continue
        if year is None or ver is None:
            errors.append(_err(i, "year/ver", f"{year}/{ver}", "年度与版本必填"))
            continue
        if sid in seen_id or con.execute("SELECT 1 FROM student WHERE student_id=?", (sid,)).fetchone():
            errors.append(_err(i, "student_id", sid, "考生编号重复"))
            continue
        jr = con.execute("SELECT school_type FROM school WHERE school_id=?", (jid,)).fetchone()
        if not jr or jr[0] != "J":
            errors.append(_err(i, "junior_id", jid, "所属初中不存在或不是 J 类学校"))
            continue
        if not con.execute("SELECT 1 FROM sys_version WHERE year=? AND ver=?", (year, ver)).fetchone():
            errors.append(_err(i, "year/ver", f"{year}-V{ver}", "数据版本不存在"))
            continue
        key = (year, ver, score, tie)
        dup = con.execute(
            "SELECT 1 FROM student WHERE year=? AND ver=? AND total_score=? AND tie_no=?",
            key).fetchone()
        if key in seen_tie or dup:
            errors.append(_err(i, "total_score/tie_no", f"{score}/{tie}", "同一总分内同分序号重复"))
            continue
        seen_id.add(sid)
        seen_tie.add(key)
        out.append({"student_id": sid, "name": name, "junior_id": jid, "total_score": score,
                    "tie_no": tie, "year": year, "ver": ver})
    return out


def _validate_plan(con, rows, errors):
    out, seen = [], set()
    for i, r in enumerate(rows, start=2):
        r = {(k or "").strip(): (v or "").strip() for k, v in r.items()}
        year, ver = _int(r.get("year")), _int(r.get("ver"))
        sid, batch, cat = r.get("school_id"), _int(r.get("batch")), r.get("category")
        quota, ctrl = _int(r.get("init_quota")), _int(r.get("ctrl_line"))
        jid = r.get("junior_id") or None
        if None in (year, ver, batch) or not sid or cat not in ("ZZ", "MB", "TK"):
            errors.append(_err(i, "year/ver/school_id/batch/category", str(r), "字段缺失或取值非法"))
            continue
        sch = con.execute("SELECT school_type, recv_batch FROM school WHERE school_id=?", (sid,)).fetchone()
        if not sch or sch["school_type"] != "H":
            errors.append(_err(i, "school_id", sid, "高中不存在"))
            continue
        legal = ((batch == 1 and cat == "ZZ") or (batch == 2 and cat == "MB")
                 or (batch in (3, 4) and cat == "TK"))
        if not legal:
            errors.append(_err(i, "batch/category", f"{batch}/{cat}", "批次与类别不匹配"))
            continue
        if batch == 2 and not jid:
            errors.append(_err(i, "junior_id", jid, "二批子计划必须指定初中"))
            continue
        if jid and not con.execute("SELECT 1 FROM school WHERE school_id=? AND school_type='J'",
                                   (jid,)).fetchone():
            errors.append(_err(i, "junior_id", jid, "初中不存在"))
            continue
        if quota is None or quota < 0 or ctrl is None:
            errors.append(_err(i, "init_quota/ctrl_line", f"{quota}/{ctrl}", "名额与控制线必须是非负整数"))
            continue
        L = con.execute("SELECT base_l FROM sys_version WHERE year=? AND ver=?", (year, ver)).fetchone()
        if not L:
            errors.append(_err(i, "year/ver", f"{year}-V{ver}", "数据版本不存在"))
            continue
        if ctrl < L[0]:
            errors.append(_err(i, "ctrl_line", ctrl, f"计划控制线低于 L={L[0]}"))
            continue
        key = (year, ver, sid, batch, cat, jid or "-")
        if key in seen:
            errors.append(_err(i, "plan", str(key), "计划唯一键重复"))
            continue
        seen.add(key)
        out.append({"year": year, "ver": ver, "school_id": sid, "batch": batch, "category": cat,
                    "junior_id": jid, "init_quota": quota, "ctrl_line": ctrl})
    return out


def _validate_volunteer(con, rows, errors, warnings):
    out, seen = [], set()
    for i, r in enumerate(rows, start=2):
        r = {(k or "").strip(): (v or "").strip() for k, v in r.items()}
        sid, batch, no = r.get("student_id"), _int(r.get("batch")), _int(r.get("vol_no"))
        school = r.get("school_id")
        if not sid or batch not in BATCH_CAP or no is None or not school:
            errors.append(_err(i, "student_id/batch/vol_no/school_id", str(r), "字段缺失或取值非法"))
            continue
        stu = con.execute("SELECT junior_id FROM student WHERE student_id=?", (sid,)).fetchone()
        if not stu:
            errors.append(_err(i, "student_id", sid, "考生不存在"))
            continue
        if not 1 <= no <= BATCH_CAP[batch]:
            errors.append(_err(i, "vol_no", no, f"第{batch}批志愿序号上限为 {BATCH_CAP[batch]}"))
            continue
        sch = con.execute("SELECT recv_batch FROM school WHERE school_id=?", (school,)).fetchone()
        if not sch:
            errors.append(_err(i, "school_id", school, "目标高中不存在"))
            continue
        key = (sid, batch, no)
        if key in seen or con.execute(
                "SELECT 1 FROM volunteer WHERE student_id=? AND batch=? AND vol_no=?", key).fetchone():
            errors.append(_err(i, "vol_no", no, "志愿序号重复"))
            continue
        seen.add(key)
        if batch == 2 and not con.execute(
                "SELECT 1 FROM plan WHERE batch=2 AND school_id=? AND junior_id=?",
                (school, stu["junior_id"])).fetchone():
            warnings.append(_err(i, "school_id", school,
                                 "该高中对本初中没有二批子计划，投档时记 N-05（本校无名额）", "warning"))
        out.append({"student_id": sid, "batch": batch, "vol_no": no, "school_id": school})
    return out


def _validate_zz(con, rows, errors):
    out, seen = [], set()
    for i, r in enumerate(rows, start=2):
        r = {(k or "").strip(): (v or "").strip() for k, v in r.items()}
        sid, school = r.get("student_id"), r.get("school_id")
        status, rank = _int(r.get("qual_status")), _int(r.get("rank_no"))
        if not sid or not school or rank is None or rank < 1:
            errors.append(_err(i, "student_id/school_id/rank_no", str(r), "字段缺失或取值非法"))
            continue
        if status not in (0, 1):
            errors.append(_err(i, "qual_status", status, "资格状态只能是 0 或 1"))
            continue
        if not con.execute("SELECT 1 FROM student WHERE student_id=?", (sid,)).fetchone():
            errors.append(_err(i, "student_id", sid, "考生不存在"))
            continue
        if not con.execute("SELECT 1 FROM school WHERE school_id=? AND school_type='H'",
                           (school,)).fetchone():
            errors.append(_err(i, "school_id", school, "高中不存在"))
            continue
        key = (school, rank)
        dup = con.execute("SELECT 1 FROM zz_qualification WHERE school_id=? AND rank_no=?",
                          key).fetchone()
        if key in seen or dup:
            errors.append(_err(i, "rank_no", rank, "同一高中考核排名重复"))
            continue
        seen.add(key)
        out.append({"student_id": sid, "school_id": school, "qual_status": status,
                    "rank_no": rank, "score_snapshot": _int(r.get("score_snapshot"))})
    return out


def _insert(con, kind, rows):
    if kind == "school":
        con.executemany(
            "INSERT INTO school (school_id, school_name, school_type, district, recv_batch,"
            " zz_flag, total_quota, status) VALUES (:school_id,:school_name,:school_type,"
            ":district,:recv_batch,:zz_flag,:total_quota,1)", rows)
    elif kind == "student":
        con.executemany(
            "INSERT INTO student (student_id,name,junior_id,total_score,tie_no,year,ver,status)"
            " VALUES (:student_id,:name,:junior_id,:total_score,:tie_no,:year,:ver,1)", rows)
    elif kind == "plan":
        con.executemany(
            "INSERT INTO plan (year,ver,school_id,batch,category,junior_id,init_quota,ctrl_line,status)"
            " VALUES (:year,:ver,:school_id,:batch,:category,:junior_id,:init_quota,:ctrl_line,1)", rows)
    elif kind == "volunteer":
        con.executemany(
            "INSERT INTO volunteer (student_id,batch,vol_no,school_id) VALUES"
            " (:student_id,:batch,:vol_no,:school_id)", rows)
    elif kind == "zz":
        con.executemany(
            "INSERT INTO zz_qualification (student_id,school_id,qual_status,rank_no,score_snapshot)"
            " VALUES (:student_id,:school_id,:qual_status,:rank_no,:score_snapshot)", rows)


def _report(job_id, kind, filename, total, imported, blocking, warnings):
    return {"job_id": job_id, "kind": kind, "filename": filename, "total": total,
            "imported": imported, "blocking": blocking, "warnings": warnings,
            "blocking_count": len(blocking), "warning_count": len(warnings),
            "created_at": datetime.now().isoformat(timespec="seconds")}


def _save(report):
    IMPORT_DIR.mkdir(parents=True, exist_ok=True)
    (IMPORT_DIR / f"{report['job_id']}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


def import_csv(con: sqlite3.Connection, kind: str, filename: str, content: bytes) -> dict:
    if kind not in KINDS:
        raise AppError("E-IMP-KIND", f"未知导入类型 {kind}，可选 {', '.join(KINDS)}", 400)
    rows, header = _read(content)
    errors: list[dict] = []
    warnings: list[dict] = []
    _check_header(kind, header, errors)
    if not rows:
        errors.append(_err(0, "file", filename, "文件没有数据行"))

    if kind == "school":
        prepared = _validate_school(con, rows, errors)
    elif kind == "student":
        prepared = _validate_student(con, rows, errors)
    elif kind == "plan":
        prepared = _validate_plan(con, rows, errors)
    elif kind == "volunteer":
        prepared = _validate_volunteer(con, rows, errors, warnings)
        # 志愿序号必须从 1 起连续：把已有与本批合并后逐组核对
        groups: dict[tuple, list[int]] = {}
        for r in prepared:
            groups.setdefault((r["student_id"], r["batch"]), []).append(r["vol_no"])
        for (sid, b), nos in groups.items():
            exist = [x[0] for x in con.execute(
                "SELECT vol_no FROM volunteer WHERE student_id=? AND batch=? ORDER BY vol_no",
                (sid, b))]
            merged = sorted(set(exist) | set(nos))
            if merged != list(range(1, len(merged) + 1)):
                errors.append(_err(0, "vol_no", f"{sid}-B{b}", f"志愿序号不连续：{merged}"))
    else:
        prepared = _validate_zz(con, rows, errors)

    job_id = uuid.uuid4().hex[:12]
    if errors:
        report = _report(job_id, kind, filename, len(rows), 0, errors, warnings)
        _save(report)
        raise AppError("E-IMP-BLOCK", f"导入被 {len(errors)} 条阻塞级错误拒绝", 422,
                       {"job_id": job_id, "report": report})

    try:
        with tx(con):
            _insert(con, kind, prepared)
    except sqlite3.IntegrityError as e:
        err = _err(0, "-", "-", f"写入违反数据库约束：{e}")
        report = _report(job_id, kind, filename, len(rows), 0, [err], warnings)
        _save(report)
        raise AppError("E-IMP-BLOCK", "导入写入失败，已整份回滚", 422,
                       {"job_id": job_id, "report": report})

    report = _report(job_id, kind, filename, len(rows), len(prepared), [], warnings)
    _save(report)
    return report


def get_report(job_id: str) -> dict:
    if not job_id.isalnum():
        raise AppError("E-VAL-001", "job_id 非法")
    path = IMPORT_DIR / f"{job_id}.json"
    if not path.exists():
        raise AppError("E-NOT-FOUND", f"导入报告 {job_id} 不存在", 404)
    return json.loads(path.read_text(encoding="utf-8"))