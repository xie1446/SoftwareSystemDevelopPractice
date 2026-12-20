# -*- coding: utf-8 -*-
"""CSV 导入与校验（V-01—V-08）。

原则：
  - 阻塞级错误一条都不写库，整份回滚，报告定位到行号与字段；
  - 警告级照常导入，写入报告；
  - 重复策略统一为“拒绝重复”：遇到已存在主键/唯一键一律作为阻塞级错误；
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
from .input_hash import refresh_all_versions, refresh_data_hash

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
    # R-JY-03：CSV 必须是严格 UTF-8，非法字节不得用替换字符静默吞掉；
    # strict=True 让未闭合引号等畸形格式抛出 csv.Error，而不是被解析器静默吞掉
    text = content.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text), strict=True)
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
        raw_recv = r.get("recv_batch") or ""
        raw_quota = r.get("total_quota") or ""
        recv = _int(raw_recv) if raw_recv else None
        quota = _int(raw_quota) if raw_quota else None
        if raw_recv and recv is None:
            errors.append(_err(i, "recv_batch", raw_recv, "统招接收批次必须是整数 3 或 4"))
            continue
        if raw_quota and quota is None:
            errors.append(_err(i, "total_quota", raw_quota, "总计划必须是非负整数"))
            continue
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
        if typ == "J" and zz != 0:
            errors.append(_err(i, "zz_flag", zz, "初中不得设置自招资格"))
            continue
        if typ == "H" and recv == 4 and zz != 0:
            errors.append(_err(i, "zz_flag", zz, "第四批高中不得设置自招资格 zz_flag=1"))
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
        jr = con.execute("SELECT school_type, status FROM school WHERE school_id=?", (jid,)).fetchone()
        if not jr or jr["school_type"] != "J" or jr["status"] != 1:
            errors.append(_err(i, "junior_id", jid, "所属初中不存在、不是 J 类学校或已停用"))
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
        sch = con.execute("SELECT school_type, recv_batch, zz_flag, total_quota, status FROM school WHERE school_id=?", (sid,)).fetchone()
        if not sch or sch["school_type"] != "H":
            errors.append(_err(i, "school_id", sid, "高中不存在"))
            continue
        if sch["status"] != 1:
            errors.append(_err(i, "school_id", sid, "目标高中已停用，不能导入其计划"))
            continue
        legal = ((batch == 1 and cat == "ZZ") or (batch == 2 and cat == "MB")
                 or (batch in (3, 4) and cat == "TK"))
        if not legal:
            errors.append(_err(i, "batch/category", f"{batch}/{cat}", "批次与类别不匹配"))
            continue
        if batch == 2 and not jid:
            errors.append(_err(i, "junior_id", jid, "二批子计划必须指定初中"))
            continue
        if jid and not con.execute(
                "SELECT 1 FROM school WHERE school_id=? AND school_type='J' AND status=1",
                (jid,)).fetchone():
            errors.append(_err(i, "junior_id", jid, "初中不存在或已停用"))
            continue
        if quota is None or quota < 0 or ctrl is None:
            errors.append(_err(i, "init_quota/ctrl_line", f"{quota}/{ctrl}", "名额与控制线必须是非负整数"))
            continue
        L = con.execute("SELECT base_l FROM sys_version WHERE year=? AND ver=?", (year, ver)).fetchone()
        if not L:
            errors.append(_err(i, "year/ver", f"{year}-V{ver}", "数据版本不存在"))
            continue
        Lv = L[0]
        if ctrl < Lv:
            errors.append(_err(i, "ctrl_line", ctrl, f"计划控制线低于 L={Lv}"))
            continue
        recv = sch["recv_batch"]
        zz_flag = sch["zz_flag"] or 0
        if recv == 4 and (batch != 4 or cat != "TK"):
            errors.append(_err(i, "batch/category", f"{batch}/{cat}", "第四批高中只允许第四批统招 TK 计划"))
            continue
        if recv == 3 and batch == 4:
            errors.append(_err(i, "batch", batch, "第三批高中不得设置第四批计划"))
            continue
        if batch == 1 and not (recv == 3 and zz_flag == 1):
            errors.append(_err(i, "batch/category", "1/ZZ", "第一批自招计划只属于第三批且有自招资格的高中"))
            continue
        if batch in (2, 3) and recv != 3:
            errors.append(_err(i, "batch", batch, "第二、三批计划只属于第三批高中"))
            continue
        if cat != "MB" and jid:
            errors.append(_err(i, "junior_id", jid, "只有二批 MB 子计划可以填写 junior_id"))
            continue
        key = (year, ver, sid, batch, cat, jid or "-")
        if key in seen:
            errors.append(_err(i, "plan", str(key), "计划唯一键重复"))
            continue
        if con.execute(
                "SELECT 1 FROM plan WHERE year=? AND ver=? AND school_id=? AND batch=?"
                " AND category=? AND IFNULL(junior_id,'-')=?",
                (year, ver, sid, batch, cat, jid or "-")).fetchone():
            errors.append(_err(i, "plan", str(key), "计划已存在（重复主键）"))
            continue
        seen.add(key)
        out.append({"year": year, "ver": ver, "school_id": sid, "batch": batch, "category": cat,
                    "junior_id": jid, "init_quota": quota, "ctrl_line": ctrl})
    # 与已有计划合并后校验每所受影响高中的完整切分与子计划合计
    affected = sorted({(r["year"], r["ver"], r["school_id"]) for r in out})
    for year, ver, sid in affected:
        sch = con.execute(
            "SELECT recv_batch, zz_flag, total_quota FROM school WHERE school_id=?", (sid,)).fetchone()
        vrow = con.execute("SELECT base_l FROM sys_version WHERE year=? AND ver=?", (year, ver)).fetchone()
        if not sch or not vrow:
            continue
        Lv = vrow[0]
        total = sch["total_quota"] or 0
        zz = sch["zz_flag"] or 0
        recv = sch["recv_batch"]
        plans = [dict(batch=r[0], category=r[1], junior_id=r[2], init_quota=r[3], ctrl_line=r[4])
                 for r in con.execute(
                     "SELECT batch, category, junior_id, init_quota, ctrl_line FROM plan"
                     " WHERE year=? AND ver=? AND school_id=?", (year, ver, sid)).fetchall()]
        plans.extend({k: r[k] for k in ("batch", "category", "junior_id", "init_quota", "ctrl_line")}
                     for r in out if r["year"] == year and r["ver"] == ver and r["school_id"] == sid)
        if recv == 4:
            ok = (zz == 0 and all(p["batch"] == 4 and p["category"] == "TK" for p in plans)
                  and sum(p["init_quota"] for p in plans) == total)
            if not ok:
                errors.append(_err(0, "plan_set", sid,
                                   "第四批高中导入后的计划必须全部为第四批统招且合计等于总计划"))
            continue
        p1 = total * 10 // 100 if zz else 0
        p2 = total * 50 // 100
        p3 = total - p1 - p2
        b1 = [p for p in plans if p["batch"] == 1]
        b2 = [p for p in plans if p["batch"] == 2]
        b3 = [p for p in plans if p["batch"] == 3]
        other = [p for p in plans if p["batch"] not in (1, 2, 3)]
        jrs = [p["junior_id"] for p in b2]
        ok = (not other
              and sum(p["init_quota"] for p in b1) == p1
              and sum(p["init_quota"] for p in b2) == p2
              and sum(p["init_quota"] for p in b3) == p3
              and all(p["category"] == "ZZ" and p["junior_id"] is None for p in b1)
              and all(p["category"] == "MB" and p["junior_id"] for p in b2)
              and all(p["init_quota"] > 0 for p in b2)
              and len(jrs) == len(set(jrs))
              and all(p["category"] == "TK" and p["junior_id"] is None for p in b3)
              and all(p["ctrl_line"] >= Lv for p in plans))
        if not ok:
            errors.append(_err(0, "plan_set", sid,
                               f"导入后 {sid} {year}-V{ver} 计划不满足完整切分："
                               f"一批 {p1}、二批 {p2}、三批 {p3}，子计划合计须等于二批"))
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
        stu = con.execute("SELECT junior_id, year, ver FROM student WHERE student_id=?", (sid,)).fetchone()
        if not stu:
            errors.append(_err(i, "student_id", sid, "考生不存在"))
            continue
        if not 1 <= no <= BATCH_CAP[batch]:
            errors.append(_err(i, "vol_no", no, f"第{batch}批志愿序号上限为 {BATCH_CAP[batch]}"))
            continue
        sch = con.execute(
            "SELECT recv_batch, zz_flag, status FROM school WHERE school_id=? AND school_type='H'",
            (school,)).fetchone()
        if not sch:
            errors.append(_err(i, "school_id", school, "目标高中不存在"))
            continue
        if sch["status"] != 1:
            errors.append(_err(i, "school_id", school, "目标高中已停用，不能导入其志愿"))
            continue
        if batch == 1:
            plan_ok = con.execute(
                "SELECT 1 FROM plan WHERE year=? AND ver=? AND school_id=? AND batch=1"
                " AND category='ZZ' AND status=1", (stu["year"], stu["ver"], school)).fetchone()
            if sch["recv_batch"] != 3 or (sch["zz_flag"] or 0) != 1 or not plan_ok:
                errors.append(_err(i, "school_id", school,
                                   "第一批志愿目标必须是第三批且有自招资格/自招计划的高中"))
                continue
        elif batch in (3, 4):
            plan_ok = con.execute(
                "SELECT 1 FROM plan WHERE year=? AND ver=? AND school_id=? AND batch=?"
                " AND category='TK' AND status=1", (stu["year"], stu["ver"], school, batch)).fetchone()
            if not plan_ok:
                errors.append(_err(i, "school_id", school,
                                   f"目标高中在 {stu['year']}-V{stu['ver']} 第 {batch} 批没有有效统招计划"))
                continue
        key = (sid, batch, no)
        if key in seen or con.execute(
                "SELECT 1 FROM volunteer WHERE student_id=? AND batch=? AND vol_no=?", key).fetchone():
            errors.append(_err(i, "vol_no", no, "志愿序号重复"))
            continue
        seen.add(key)
        invalid_reason = None
        if batch == 2:
            has_school_plan = con.execute(
                "SELECT 1 FROM plan WHERE year=? AND ver=? AND batch=2 AND school_id=? AND status=1",
                (stu["year"], stu["ver"], school)).fetchone()
            has_sub = con.execute(
                "SELECT 1 FROM plan WHERE year=? AND ver=? AND batch=2 AND school_id=?"
                " AND junior_id=? AND status=1",
                (stu["year"], stu["ver"], school, stu["junior_id"])).fetchone()
            if not has_school_plan:
                invalid_reason = "N-05"
                warnings.append(_err(i, "school_id", school,
                                     "目标高中该版本没有有效二批计划，按 R-TD-04 统一记 N-05（本校无名额）",
                                     "warning"))
            elif not has_sub:
                invalid_reason = "N-05"
                warnings.append(_err(i, "school_id", school,
                                     "该高中对本初中没有二批子计划，按 R-TD-04 统一记 N-05（本校无名额）",
                                     "warning"))
        out.append({"student_id": sid, "batch": batch, "vol_no": no, "school_id": school,
                    "invalid_reason": invalid_reason})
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
        if not con.execute("SELECT 1 FROM school WHERE school_id=? AND school_type='H' AND status=1",
                           (school,)).fetchone():
            errors.append(_err(i, "school_id", school, "高中不存在或已停用"))
            continue
        key = (school, rank)
        dup = con.execute("SELECT 1 FROM zz_qualification WHERE school_id=? AND rank_no=?",
                          key).fetchone()
        if key in seen or dup:
            errors.append(_err(i, "rank_no", rank, "同一高中考核排名重复"))
            continue
        if con.execute("SELECT 1 FROM zz_qualification WHERE student_id=? AND school_id=?",
                       (sid, school)).fetchone():
            errors.append(_err(i, "student_id/school_id", f"{sid}/{school}", "该考生自招资格已存在"))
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
            "INSERT INTO volunteer (student_id,batch,vol_no,school_id,invalid_reason) VALUES"
            " (:student_id,:batch,:vol_no,:school_id,:invalid_reason)", rows)
    elif kind == "zz":
        con.executemany(
            "INSERT INTO zz_qualification (student_id,school_id,qual_status,rank_no,score_snapshot)"
            " VALUES (:student_id,:school_id,:qual_status,:rank_no,:score_snapshot)", rows)


def _report(job_id, kind, filename, total, imported, blocking, warnings):
    return {"job_id": job_id, "kind": kind, "filename": filename, "total": total,
            "imported": imported, "blocking": blocking, "warnings": warnings,
            "blocking_count": len(blocking), "warning_count": len(warnings),
            "duplicate_policy": "reject",
            "created_at": datetime.now().isoformat(timespec="seconds")}


def _save(report):
    IMPORT_DIR.mkdir(parents=True, exist_ok=True)
    (IMPORT_DIR / f"{report['job_id']}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


def _assert_import_editable(con, kind: str, prepared: list[dict]) -> None:
    """输入冻结：已完成/运行中的版本禁止再通过 CSV 静默修改基础数据。"""
    if kind == "school":
        row = con.execute("SELECT run_id, year, ver FROM sim_run"
                          " WHERE status IN (1,2) LIMIT 1").fetchone()
        if row:
            raise AppError("E-CONFLICT",
                           f"{row[1]}-V{row[2]} 已有运行记录，输入已冻结；"
                           "请重建版本库或切换独立数据版本后再导入学校",
                           409, {"run_id": row[0], "year": row[1], "ver": row[2]})
        return
    versions: set[tuple[int, int]] = set()
    if kind in ("student", "plan"):
        versions = {(r["year"], r["ver"]) for r in prepared}
    elif kind in ("volunteer", "zz"):
        sids = sorted({r["student_id"] for r in prepared})
        for sid in sids:
            row = con.execute("SELECT year, ver FROM student WHERE student_id=?", (sid,)).fetchone()
            if row:
                versions.add((row[0], row[1]))
    for year, ver in versions:
        row = con.execute(
            "SELECT run_id FROM sim_run WHERE year=? AND ver=? AND status IN (1,2) LIMIT 1",
            (year, ver)).fetchone()
        if row:
            raise AppError("E-CONFLICT",
                           f"{year}-V{ver} 已有运行记录，输入已冻结；请新建数据版本或重建版本库后再导入",
                           409, {"run_id": row[0], "year": year, "ver": ver})


def import_csv(con: sqlite3.Connection, kind: str, filename: str, content: bytes) -> dict:
    if kind not in KINDS:
        raise AppError("E-IMP-KIND", f"未知导入类型 {kind}，可选 {', '.join(KINDS)}", 400)
    job_id = uuid.uuid4().hex[:12]
    try:
        rows, header = _read(content)
    except UnicodeDecodeError as e:
        err = _err(0, "encoding", "", f"CSV 必须为严格 UTF-8 编码（非法字节位置 {e.start}）")
        report = _report(job_id, kind, filename, 0, 0, [err], [])
        _save(report)
        raise AppError("E-IMP-BLOCK", "导入被 1 条阻塞级错误拒绝", 422,
                       {"job_id": job_id, "report": report})
    except csv.Error as e:
        err = _err(0, "format", "", f"CSV 格式错误：{e}")
        report = _report(job_id, kind, filename, 0, 0, [err], [])
        _save(report)
        raise AppError("E-IMP-BLOCK", "导入被 1 条阻塞级错误拒绝", 422,
                       {"job_id": job_id, "report": report})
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

    if errors:
        report = _report(job_id, kind, filename, len(rows), 0, errors, warnings)
        _save(report)
        raise AppError("E-IMP-BLOCK", f"导入被 {len(errors)} 条阻塞级错误拒绝", 422,
                       {"job_id": job_id, "report": report})

    _assert_import_editable(con, kind, prepared)
    try:
        with tx(con):
            _insert(con, kind, prepared)
            if kind == "school":
                refresh_all_versions(con)
            elif kind in ("student", "plan"):
                for year, ver in sorted({(r["year"], r["ver"]) for r in prepared}):
                    refresh_data_hash(con, year, ver)
            else:
                for sid in sorted({r["student_id"] for r in prepared}):
                    row = con.execute("SELECT year, ver FROM student WHERE student_id=?", (sid,)).fetchone()
                    if row:
                        refresh_data_hash(con, row[0], row[1])
    except sqlite3.IntegrityError:
        err = _err(0, "-", "-", "写入违反数据约束")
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