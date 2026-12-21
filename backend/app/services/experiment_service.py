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
from ..core.config import EXPERIMENT_DIR, ROOT
from ..core.db import connect, tx
from ..core.errors import AppError
from ..repositories import catalog as catalog_repo
from ..repositories import runs as run_repo
from ..repositories.base import dicts
from ..schemas.requests import VolunteerIn
from . import snapshot_store
from .input_hash import refresh_data_hash

CASE_SLIDE_DB = ROOT / "data" / "case_slide.db"

PRESETS = {
    "S05_ADJUST": {
        "preset_id": "S05_ADJUST",
        "title": "对照实验 1：S05（715 分）将 B 校调为第三批第一志愿",
        "student_id": "S05",
        "desc": "原志愿三批 v1=A、v2=B、四批 v1=C（三批滑档、四批录 C）；调整为三批 v1=B、v2=A、四批 v1=C，验证同梯度志愿优先改善滑档。",
        "volunteers": [
            {"batch": 3, "vol_no": 1, "school_id": "B"},
            {"batch": 3, "vol_no": 2, "school_id": "A"},
            {"batch": 4, "vol_no": 1, "school_id": "C"},
        ],
    },
    "S03_RESCUE": {
        "preset_id": "S03_RESCUE",
        "title": "对照实验 2：S03（725 分）增加 B 校为第三批第二志愿",
        "student_id": "S03",
        "desc": "原志愿仅填三批 v1=A（全部批次未录取 N-08）；增加三批 v2=B，验证第一梯度(≥720)第二志愿优先于第二梯度录取 B 校。",
        "volunteers": [
            {"batch": 3, "vol_no": 1, "school_id": "A"},
            {"batch": 3, "vol_no": 2, "school_id": "B"},
        ],
    },
}

BATCH_CAP = {1: 1, 2: 3, 3: 6, 4: 6}


def _volunteers(con, student_id):
    return dicts(con.execute(
        "SELECT batch, vol_no, school_id FROM volunteer WHERE student_id=?"
        " ORDER BY batch, vol_no", (student_id,)))


def _admissions(con, run_id):
    return {r["student_id"]: r for r in dicts(con.execute(
        "SELECT a.student_id, s.name AS student_name, s.total_score, a.plan_id, p.school_id,"
        " sc.school_name, a.batch, a.grad_no, a.vol_no, a.seq_no"
        " FROM admission a"
        " JOIN student s ON s.student_id = a.student_id"
        " JOIN plan p ON p.plan_id = a.plan_id"
        " JOIN school sc ON sc.school_id = p.school_id"
        " WHERE a.run_id=?", (run_id,)))}


def _students_map(con, base):
    # 作废考生不参与投档与原因判码，避免实验差异统计调用 judge 时崩溃
    return {r["student_id"]: r for r in dicts(con.execute(
        "SELECT s.student_id, s.name AS student_name, s.total_score, s.junior_id,"
        " j.school_name AS junior_name FROM student s JOIN school j ON j.school_id = s.junior_id"
        " WHERE s.status=1 AND s.year=? AND s.ver=?", (base["year"], base["ver"])))}


def _summary_map(con, base):
    # 视图 v_result_summary 的 last_student 沿用旧列为考生编号；对照实验输出按 R-TJ-02
    # 同时给出姓名（关联 student）与编号，避免前端把编号当姓名展示。
    return {(r["school_id"], r["batch"]): r for r in dicts(con.execute(
        "SELECT s.school_id, sc.school_name, s.batch, s.plan_cnt, s.eff_quota, s.admitted,"
        " s.remain, s.min_score, s.last_student AS last_student_id,"
        " COALESCE(st.name, s.last_student) AS last_student, s.last_score"
        " FROM v_result_summary s JOIN school sc ON sc.school_id = s.school_id"
        " LEFT JOIN student st ON st.student_id = s.last_student"
        " WHERE s.year=? AND s.ver=?", (base["year"], base["ver"])))}


def _check_volunteers(con, student_id, volunteers) -> list[dict]:
    stu = con.execute(
        "SELECT year, ver, junior_id, status FROM student WHERE student_id=?", (student_id,)).fetchone()
    if stu is None:
        raise AppError("E-NOT-FOUND", f"考生 {student_id} 不存在", 404)
    if stu["status"] != 1:
        raise AppError("E-VAL-001", f"考生 {student_id} 已作废，不能参加对照实验")
    seen = set()
    groups: dict[int, list[int]] = {}
    for v in volunteers:
        b, no = v.batch, v.vol_no
        if b not in BATCH_CAP or not 1 <= no <= BATCH_CAP[b]:
            raise AppError("E-VAL-001", f"第 {b} 批志愿序号 {no} 越界")
        if (b, no) in seen:
            raise AppError("E-VAL-001", f"第 {b} 批志愿 {no} 重复")
        seen.add((b, no))
        sch = con.execute(
            "SELECT school_type, status, recv_batch, zz_flag FROM school WHERE school_id=?",
            (v.school_id,)).fetchone()
        if sch is None or sch["school_type"] != "H":
            raise AppError("E-VAL-001", f"志愿目标 {v.school_id} 不存在或不是高中")
        if sch["status"] != 1:
            raise AppError("E-VAL-001", f"高中 {v.school_id} 已停用，不能填报为其志愿")
        recv, zz = sch["recv_batch"], sch["zz_flag"] or 0
        if recv == 4 and b != 4:
            raise AppError("E-VAL-001", f"第四批高中 {v.school_id} 不接受第 {b} 批志愿")
        if b == 1 and not (recv == 3 and zz == 1):
            raise AppError("E-VAL-001", "第一批志愿只能填报第三批且有自招资格的高中")
        if b in (2, 3) and recv != 3:
            raise AppError("E-VAL-001", f"第 {b} 批志愿只能填报第三批高中")
        has_plan = con.execute(
            "SELECT 1 FROM plan WHERE year=? AND ver=? AND school_id=? AND batch=? AND status=1",
            (stu["year"], stu["ver"], v.school_id, b)).fetchone()
        if not has_plan:
            raise AppError("E-VAL-001",
                           f"{v.school_id} 在 {stu['year']}-V{stu['ver']} 第 {b} 批没有有效计划")
        if b == 2:
            has_sub = con.execute(
                "SELECT 1 FROM plan WHERE year=? AND ver=? AND school_id=? AND batch=2"
                " AND category='MB' AND junior_id=? AND status=1",
                (stu["year"], stu["ver"], v.school_id, stu["junior_id"])).fetchone()
            if not has_sub:
                raise AppError("E-VAL-001",
                               f"{v.school_id} 在 {stu['year']}-V{stu['ver']} 对初中"
                               f" {stu['junior_id']} 没有有效二批子计划")
        groups.setdefault(b, []).append(no)
    for b, nos in groups.items():
        if sorted(nos) != list(range(1, len(nos) + 1)):
            raise AppError("E-VAL-001", f"第 {b} 批志愿序号必须从 1 起连续，当前 {sorted(nos)}")
    return [{"batch": v.batch, "vol_no": v.vol_no, "school_id": v.school_id} for v in volunteers]


def run_experiment(con, *, base_run_id: int, student_id: str, volunteers) -> dict:
    base = snapshot_store.ensure_queryable(con, base_run_id)
    with snapshot_store.open_run_conn(con, base_run_id) as rcon:
        stu = catalog_repo.get_student(rcon, student_id, run=base)
        volunteers = _check_volunteers(rcon, student_id, volunteers)

        before_vols = _volunteers(rcon, student_id)
        before_adm = _admissions(rcon, base_run_id)
        before_summary = _summary_map(rcon, base)
        students = _students_map(rcon, base)
        before_reason = None if student_id in before_adm else engine.judge(rcon, base_run_id, student_id)
        before_unadm_reasons = {
            sid: engine.judge(rcon, base_run_id, sid)
            for sid in students if sid not in before_adm
        }

        exp_id = uuid.uuid4().hex[:12]
        EXPERIMENT_DIR.mkdir(parents=True, exist_ok=True)
        db_path = EXPERIMENT_DIR / f"exp_{exp_id}.db"
        dst = sqlite3.connect(db_path)
        try:
            rcon.backup(dst)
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
            # 实验版本只改目标考生志愿：同步重算该版本 data_hash，使实验输入自身可校验
            exp_hash = refresh_data_hash(copy, base["year"], base["ver"])
        with tx(copy):
            res = engine.run_engine(copy, year=base["year"], ver=base["ver"],
                                    run_code=f"EXP-{exp_id}", oper=f"滑档实验，基准 R{base_run_id}",
                                    scope=0)
        if not res.get("ok"):
            raise AppError("E-RUN-PRECHECK", "实验运行预检未通过", 409,
                           {"precheck": res.get("precheck")})
        after_adm = _admissions(copy, res["run_id"])
        after_summary = _summary_map(copy, base)
        after_reason = None if student_id in after_adm else engine.judge(copy, res["run_id"], student_id)
        after_unadm_reasons = {
            sid: engine.judge(copy, res["run_id"], sid)
            for sid in students if sid not in after_adm
        }
        checks = engine.verify(copy, res["run_id"])
    finally:
        copy.close()

    changed = []
    for sid in sorted(set(before_adm) | set(after_adm)):
        b, a = before_adm.get(sid), after_adm.get(sid)
        if (b or {}).get("plan_id") != (a or {}).get("plan_id") or \
                (b or {}).get("seq_no") != (a or {}).get("seq_no") or \
                (b or {}).get("vol_no") != (a or {}).get("vol_no"):
            sinfo = students.get(sid, {})
            changed.append({
                "student_id": sid,
                "student_name": sinfo.get("student_name", sid),
                "total_score": sinfo.get("total_score"),
                "before_plan": (b or {}).get("plan_id"),
                "before_school": (b or {}).get("school_id"),
                "before_batch": (b or {}).get("batch"),
                "before_vol": (b or {}).get("vol_no"),
                "before_reason": before_unadm_reasons.get(sid),
                "after_plan": (a or {}).get("plan_id"),
                "after_school": (a or {}).get("school_id"),
                "after_batch": (a or {}).get("batch"),
                "after_vol": (a or {}).get("vol_no"),
                "after_reason": after_unadm_reasons.get(sid),
                "before_seq": (b or {}).get("seq_no"),
                "after_seq": (a or {}).get("seq_no"),
            })

    summary_diff = []
    for key in sorted(set(before_summary) | set(after_summary)):
        b = before_summary.get(key, {})
        a = after_summary.get(key, {})
        if (b.get("admitted"), b.get("remain"), b.get("min_score"),
                b.get("last_student"), b.get("last_student_id")) != \
                (a.get("admitted"), a.get("remain"), a.get("min_score"),
                 a.get("last_student"), a.get("last_student_id")):
            summary_diff.append({"school_id": key[0], "batch": key[1], "before": b, "after": a})

    def _outcome(adm: dict | None, reason: str | None) -> str:
        if admi := adm:
            school = admi.get("school_name") or admi.get("school_id")
            return (f"第{admi['batch']}批 {school}（计划{admi['plan_id']}，"
                    f"第{admi['vol_no']}志愿，第{admi['seq_no']}号）")
        return f"未录取（{reason or '无原因码'}）"

    before_one = before_adm.get(student_id)
    after_one = after_adm.get(student_id)
    before_text = _outcome(before_one, before_reason)
    after_text = _outcome(after_one, after_reason)
    if before_text == after_text:
        conclusion = (f"调整志愿后目标考生结果未变化：{after_text}；"
                      f"共 {len(changed)} 名考生录取结果变化，{len(summary_diff)} 个学校×批次汇总变化。")
    else:
        conclusion = (f"调整志愿后目标考生由 {before_text} 变为 {after_text}；"
                      f"共 {len(changed)} 名考生录取结果变化（含目标考生），"
                      f"{len(summary_diff)} 个学校×批次汇总变化。")

    report = {
        "experiment_id": exp_id,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "base_run_id": base_run_id,
        "new_run_id": res["run_id"],
        "experiment_data_hash": exp_hash,
        "conclusion": conclusion,
        "student": stu,
        "volunteers_before": before_vols,
        "volunteers_after": volunteers,
        "before": {"admission": before_adm.get(student_id),
                   "unadmitted": before_adm.get(student_id) is None,
                   "reason_code": before_reason},
        "after": {"admission": after_adm.get(student_id),
                  "unadmitted": after_adm.get(student_id) is None,
                  "reason_code": after_reason,
                  "run_id": res["run_id"], "rounds": res["rounds"],
                  "total_admitted": res["admitted"]},
        "changed_students": changed,
        "summary_diff": summary_diff,
        "checks": checks,
        "db": db_path.name,  # 仅返回实验库逻辑文件名，不暴露服务器绝对路径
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
    report = json.loads(path.read_text(encoding="utf-8"))
    # 兼容修复前落盘的旧报告：读取时同样剥离绝对路径，只返回逻辑文件名
    if isinstance(report.get("db"), str):
        report["db"] = report["db"].replace("\\", "/").rsplit("/", 1)[-1]
    return report


def list_presets() -> list[dict]:
    return list(PRESETS.values())


def run_preset(preset_id: str) -> dict:
    """在独立 20 人滑档案例库（data/case_slide.db）上执行预置对照实验，不触碰主运行库。"""
    preset = PRESETS.get(preset_id)
    if preset is None:
        raise AppError("E-NOT-FOUND", f"预置滑档实验 {preset_id} 不存在", 404)

    if not CASE_SLIDE_DB.exists():
        import scripts.build_cases as build_cases
        build_cases.build(db_path=CASE_SLIDE_DB)

    case_con = connect(CASE_SLIDE_DB)
    try:
        # 确保案例库具备基准已完成运行
        row = case_con.execute(
            "SELECT run_id FROM sim_run WHERE status=2 ORDER BY run_id DESC LIMIT 1"
        ).fetchone()
        if row is None:
            with tx(case_con):
                run_repo.clear_run_tables(case_con)
                base_res = engine.run_engine(
                    case_con, year=2027, ver=1, run_code="2027-V1-CASE", oper="滑档案例基准"
                )
            base_run_id = base_res["run_id"]
        else:
            base_run_id = row[0]

        vols = [VolunteerIn(**v) for v in preset["volunteers"]]
        report = run_experiment(
            case_con, base_run_id=base_run_id, student_id=preset["student_id"], volunteers=vols
        )
        report["preset_id"] = preset_id
        report["preset_title"] = preset["title"]
        report["preset_desc"] = preset["desc"]
        (EXPERIMENT_DIR / f"{report['experiment_id']}.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return report
    finally:
        case_con.close()