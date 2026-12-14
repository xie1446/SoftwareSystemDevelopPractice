# -*- coding: utf-8 -*-
"""高分滑档对照实验（F-18 / UC-15）。

做法：把运行库整份备份成一个实验库（放在 data/experiments/），只改目标考生的志愿，
在实验库上重新完整投档，再与基准运行逐人比对。主库的成绩、计划、其他考生志愿不动。
这样既满足“复制数据版本”，也不触碰 volunteer 表没有 year/ver 字段的建模限制。
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime

from .. import engine_adapter as engine
from ..core.config import EXPERIMENT_DIR
from ..core.db import connect, tx
from ..core.errors import AppError
from ..repositories import catalog as catalog_repo
from ..repositories import runs as run_repo
from ..repositories.base import dicts, first

BATCH_CAP = {1: 1, 2: 3, 3: 6, 4: 6}


def _volunteers(con, student_id):
    return dicts(con.execute(
        "SELECT batch, vol_no, school_id FROM volunteer WHERE student_id=?"
        " ORDER BY batch, vol_no", (student_id,)))


def _admissions(con, run_id):
    return {r["student_id"]: r for r in dicts(con.execute(
        "SELECT student_id, plan_id, batch, vol_no, seq_no, total_score"
        " FROM admission WHERE run_id=?", (run_id,)))}


def _summary_map(con):
    return {(r["school_id"], r["batch"]): r for r in dicts(con.execute(
        "SELECT school_id, batch, plan_cnt, eff_quota, admitted, remain, min_score,"
        " last_student, last_score FROM v_result_summary"))}


def _check_volunteers(con, student_id, volunteers) -> list[dict]:
    seen = set()
    groups: dict[int, list[int]] = {}
    for v in volunteers:
        b, no = v.batch, v.vol_no
        if b not in BATCH_CAP or not 1 <= no <= BATCH_CAP[b]:
            raise AppError("E-VAL-001", f"第 {b} 批志愿序号 {no} 越界")
        if (b, no) in seen:
            raise AppError("E-VAL-001", f"第 {b} 批志愿 {no} 重复")
        seen.add((b, no))
        if not con.execute("SELECT 1 FROM school WHERE school_id=?", (v.school_id,)).fetchone():
            raise AppError("E-VAL-001", f"学校 {v.school_id} 不存在")
        groups.setdefault(b, []).append(no)
    for b, nos in groups.items():
        if sorted(nos) != list(range(1, len(nos) + 1)):
            raise AppError("E-VAL-001", f"第 {b} 批志愿序号必须从 1 起连续，当前 {sorted(nos)}")
    return [{"batch": v.batch, "vol_no": v.vol_no, "school_id": v.school_id} for v in volunteers]


def run_experiment(con, *, base_run_id: int, student_id: str, volunteers) -> dict:
    base = run_repo.get_run(con, base_run_id)
    run_repo.require_finished(con, base)
    stu = catalog_repo.get_student(con, student_id)
    volunteers = _check_volunteers(con, student_id, volunteers)

    before_vols = _volunteers(con, student_id)
    before_adm = _admissions(con, base_run_id)
    before_summary = _summary_map(con)

    exp_id = uuid.uuid4().hex[:12]
    EXPERIMENT_DIR.mkdir(parents=True, exist_ok=True)
    db_path = EXPERIMENT_DIR / f"exp_{exp_id}.db"
    dst = sqlite3.connect(db_path)
    try:
        con.backup(dst)
    finally:
        dst.close()

    copy = connect(db_path)
    try:
        with tx(copy):
            run_repo.clear_run_tables(copy)
            copy.execute("DELETE FROM volunteer WHERE student_id=?", (student_id,))
            copy.executemany(
                "INSERT INTO volunteer (student_id, batch, vol_no, school_id)"
                " VALUES (?,?,?,?)",
                [(student_id, v["batch"], v["vol_no"], v["school_id"]) for v in volunteers])
        with tx(copy):
            res = engine.run_engine(copy, year=base["year"], ver=base["ver"],
                                    run_code=f"EXP-{exp_id}", oper=f"滑档实验，基准 R{base_run_id}",
                                    scope=0)
        if not res.get("ok"):
            raise AppError("E-RUN-PRECHECK", "实验运行预检未通过", 409,
                           {"precheck": res.get("precheck")})
        after_adm = _admissions(copy, res["run_id"])
        after_summary = _summary_map(copy)
        checks = engine.verify(copy, res["run_id"])
    finally:
        copy.close()

    changed = []
    for sid in sorted(set(before_adm) | set(after_adm)):
        b, a = before_adm.get(sid), after_adm.get(sid)
        if (b or {}).get("plan_id") != (a or {}).get("plan_id") or \
                (b or {}).get("seq_no") != (a or {}).get("seq_no"):
            changed.append({
                "student_id": sid,
                "before_plan": (b or {}).get("plan_id"),
                "after_plan": (a or {}).get("plan_id"),
                "before_seq": (b or {}).get("seq_no"),
                "after_seq": (a or {}).get("seq_no"),
            })

    summary_diff = []
    for key in sorted(set(before_summary) | set(after_summary)):
        b = before_summary.get(key, {})
        a = after_summary.get(key, {})
        if (b.get("admitted"), b.get("remain"), b.get("min_score")) != \
                (a.get("admitted"), a.get("remain"), a.get("min_score")):
            summary_diff.append({"school_id": key[0], "batch": key[1], "before": b, "after": a})

    report = {
        "experiment_id": exp_id,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "base_run_id": base_run_id,
        "student": stu,
        "volunteers_before": before_vols,
        "volunteers_after": volunteers,
        "before": {"admission": before_adm.get(student_id),
                   "unadmitted": before_adm.get(student_id) is None},
        "after": {"admission": after_adm.get(student_id),
                  "unadmitted": after_adm.get(student_id) is None,
                  "run_id": res["run_id"], "rounds": res["rounds"],
                  "total_admitted": res["admitted"]},
        "changed_students": changed,
        "summary_diff": summary_diff,
        "checks": checks,
        "db": str(db_path),
    }
    (EXPERIMENT_DIR / f"{exp_id}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def get_experiment(exp_id: str) -> dict:
    if not exp_id.isalnum():
        raise AppError("E-VAL-001", "experiment_id 非法")
    path = EXPERIMENT_DIR / f"{exp_id}.json"
    if not path.exists():
        raise AppError("E-NOT-FOUND", f"实验 {exp_id} 不存在", 404)
    return json.loads(path.read_text(encoding="utf-8"))