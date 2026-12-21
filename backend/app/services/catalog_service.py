# -*- coding: utf-8 -*-
"""基础数据服务：学校、计划、考生、自招资格、志愿维护与参数配置。"""
from __future__ import annotations

from .. import engine_adapter as engine_api
from ..core.db import tx
from ..core.errors import AppError
from ..repositories import catalog as repo
from ..repositories.base import dicts
from .input_hash import refresh_all_versions, refresh_data_hash

BATCH_CAP = {1: 1, 2: 3, 3: 6, 4: 6}
PLAN_META = {
    (1, "ZZ"): "第一批自主招生", (2, "MB"): "第二批名额分配",
    (3, "TK"): "第三批统招", (4, "TK"): "第四批统招",
}


# ---------------------------------------------------------------- 公共校验
def _assert_editable(con, year: int | None = None, ver: int | None = None) -> None:
    """输入冻结：版本已有运行中/已完成运行时，禁止直接修改基础数据（须新建版本或重建版本库）。"""
    if year is not None and ver is not None:
        row = con.execute(
            "SELECT run_id FROM sim_run WHERE year=? AND ver=? AND status IN (1,2) LIMIT 1",
            (year, ver)).fetchone()
    else:
        row = con.execute("SELECT run_id FROM sim_run WHERE status IN (1,2) LIMIT 1").fetchone()
    if row is not None:
        raise AppError(
            "E-CONFLICT",
            "数据版本已有运行记录，输入已冻结；请新建数据版本或重建版本库后再修改基础数据，旧快照仍保留",
            409, {"run_id": row[0], "year": year, "ver": ver})


def _version_l(con, year: int, ver: int) -> tuple[dict, int]:
    v = repo.get_version(con, year, ver)
    return v, v["base_l"]


def _validate_school_values(con, data: dict, existing: dict | None = None) -> dict:
    cur = dict(existing or {})
    cur.update({k: v for k, v in data.items() if v is not None or k in ("recv_batch", "zz_flag", "total_quota")})
    stype = cur.get("school_type")
    if stype not in ("H", "J"):
        raise AppError("E-VAL-001", "school_type 只能为 H（高中）或 J（初中）")
    if not cur.get("school_name"):
        raise AppError("E-VAL-001", "学校名称不能为空")
    if stype == "J":
        if cur.get("recv_batch") not in (None, 0):
            raise AppError("E-VAL-001", "初中不得设置统招接收批次 recv_batch")
        if cur.get("zz_flag") not in (None, 0):
            raise AppError("E-VAL-001", "初中不得设置自招资格 zz_flag")
        if cur.get("total_quota") not in (None, 0):
            raise AppError("E-VAL-001", "初中不得设置招生总计划 total_quota")
        cur["recv_batch"] = None
        cur["zz_flag"] = 0
        cur["total_quota"] = None
    else:
        if cur.get("recv_batch") not in (3, 4):
            raise AppError("E-VAL-001", "高中统招接收批次 recv_batch 必须为 3 或 4")
        if cur.get("zz_flag") not in (0, 1):
            raise AppError("E-VAL-001", "高中 zz_flag 必须为 0 或 1")
        if cur["recv_batch"] == 4 and cur["zz_flag"] != 0:
            raise AppError("E-VAL-001", "第四批高中不得设置自招资格 zz_flag=1")
        if cur.get("total_quota") is None or cur["total_quota"] < 0:
            raise AppError("E-VAL-001", "高中 total_quota 必须为非负整数")
    if data.get("status") not in (None, 0, 1):
        raise AppError("E-VAL-001", "status 必须为 0 或 1")
    return cur


def _check_school_plan_consistency(con, school_id: str, new_vals: dict) -> None:
    """修改学校接收批次/自招资格/总计划前，检查每个版本中已有计划是否仍完全匹配。"""
    rows = con.execute(
        "SELECT DISTINCT year, ver FROM plan WHERE school_id=? ORDER BY year, ver",
        (school_id,)).fetchall()
    for year, ver in rows:
        plans = dicts(con.execute(
            "SELECT plan_id, batch, category, junior_id, init_quota, ctrl_line, status"
            " FROM plan WHERE school_id=? AND year=? AND ver=?", (school_id, year, ver)))
        total = new_vals["total_quota"] or 0
        recv = new_vals["recv_batch"]
        zz = new_vals["zz_flag"] or 0
        if recv == 4:
            if zz != 0 or any(p["batch"] != 4 or p["category"] != "TK" for p in plans) \
                    or sum(p["init_quota"] for p in plans) != total:
                raise AppError("E-CONFLICT",
                               f"{school_id} 在 {year}-V{ver} 已有计划与新的学校属性不一致；"
                               "请先按新属性重建/调整计划", 409)
            continue
        p1 = total * 10 // 100 if zz else 0
        p2 = total * 50 // 100
        p3 = total - p1 - p2
        b1 = [p for p in plans if p["batch"] == 1]
        b2 = [p for p in plans if p["batch"] == 2]
        b3 = [p for p in plans if p["batch"] == 3]
        other = [p for p in plans if p["batch"] not in (1, 2, 3)]
        ok = (not other and sum(p["init_quota"] for p in b1) == p1
              and sum(p["init_quota"] for p in b2) == p2
              and sum(p["init_quota"] for p in b3) == p3
              and all(p["category"] == "ZZ" and p["junior_id"] is None for p in b1)
              and all(p["category"] == "MB" and p["junior_id"] for p in b2)
              and all(p["category"] == "TK" and p["junior_id"] is None for p in b3))
        if not ok:
            raise AppError(
                "E-CONFLICT",
                f"{school_id} 在 {year}-V{ver} 已有计划无法与新属性保持切分一致"
                f"（应为一批 {p1}、二批 {p2}、三批 {p3}）；请先调整计划或新建数据版本",
                409)


# ---------------------------------------------------------------- 学校
def _assert_school_can_disable(con, school_id: str) -> None:
    """学校软删除/停用：存在启用计划或有效引用时拒绝，只允许软删除。"""
    checks = [
        ("启用计划", "SELECT plan_id FROM plan WHERE (school_id=? OR junior_id=?) AND status=1 LIMIT 1",
         (school_id, school_id)),
        ("考生", "SELECT student_id FROM student WHERE junior_id=? LIMIT 1", (school_id,)),
        ("志愿", "SELECT student_id FROM volunteer WHERE school_id=? LIMIT 1", (school_id,)),
        ("自招资格", "SELECT student_id FROM zz_qualification WHERE school_id=? LIMIT 1", (school_id,)),
    ]
    for label, sql, args in checks:
        hit = con.execute(sql, args).fetchone()
        if hit is not None:
            raise AppError(
                "E-CONFLICT",
                f"学校 {school_id} 仍被{label}引用（{hit[0]}），不能停用/删除；请先调整关联数据",
                409, {"school_id": school_id, "reference": label, "value": hit[0]})


def create_school(con, data: dict) -> dict:
    with tx(con):
        _assert_editable(con)
        vals = _validate_school_values(con, data)
        school_id = data.get("school_id")
        if con.execute("SELECT 1 FROM school WHERE school_id=?", (school_id,)).fetchone():
            raise AppError("E-CONFLICT", f"学校编号 {school_id} 已存在", 409,
                           {"school_id": school_id})
        payload = dict(data)
        payload.update(recv_batch=vals.get("recv_batch"), zz_flag=vals.get("zz_flag") or 0,
                       total_quota=vals.get("total_quota"))
        row = repo.create_school(con, payload)
        refresh_all_versions(con)
        return row


def list_volunteers(con, student_id: str) -> list[dict]:
    """按考生查询志愿；考生不存在返回 404，与考生详情接口保持同一资源语义。"""
    repo.get_student(con, student_id)
    return repo.list_volunteers(con, student_id)


def update_school(con, school_id: str, data: dict) -> dict:
    with tx(con):
        _assert_editable(con)
        old = repo.get_school(con, school_id)
        vals = _validate_school_values(con, data, old)
        diff_keys = {"recv_batch", "zz_flag", "total_quota"}
        if any(k in data and data[k] is not None and data[k] != old.get(k) for k in diff_keys):
            _check_school_plan_consistency(con, school_id, vals)
        if data.get("status") == 0 and old.get("status") == 1:
            _assert_school_can_disable(con, school_id)
        row = repo.update_school(con, school_id, data)
        refresh_all_versions(con)
        return row


def delete_school(con, school_id: str) -> dict:
    with tx(con):
        _assert_editable(con)
        _assert_school_can_disable(con, school_id)
        row = repo.soft_delete_school(con, school_id)
        refresh_all_versions(con)
        return row


# ---------------------------------------------------------------- 计划切分
def _split(total: int, zz_flag: int, recv_batch: int | None) -> dict:
    """R-PL-02/03/04：10%、50% 向下取整；第四批不切分；三批合计必须等于总计划。"""
    if total is None or total < 0:
        raise AppError("E-VAL-001", "总计划不能为负")
    if recv_batch == 4:
        return {"zz": 0, "mb": 0, "tk": total, "total": total}
    if recv_batch != 3:
        raise AppError("E-VAL-001", "高中的统招接收批次必须是 3 或 4")
    zz = total // 10 if zz_flag else 0
    mb = total // 2
    tk = total - zz - mb
    if tk < 0 or mb < 0 or zz < 0:
        raise AppError("E-VAL-001", "切分结果为负，拒绝生成")
    if zz + mb + tk != total:
        raise AppError("E-VAL-001", "切分合计不等于总计划，拒绝生成")
    return {"zz": zz, "mb": mb, "tk": tk, "total": total}


def _distribute(amount: int, juniors: list[str]) -> list[dict]:
    if amount <= 0:
        return []
    if not juniors:
        raise AppError("E-VAL-001", "名额分配数为正，但没有任何初中可分配")
    # 子计划每份必须为正：名额不足以覆盖全部初中时，只分配给前 amount 所初中（其余 0 名额不建子计划）
    partners = juniors[:min(len(juniors), amount)]
    base, rem = divmod(amount, len(partners))
    return [{"junior_id": j, "quota": base + (1 if i < rem else 0)}
            for i, j in enumerate(partners)]


def junior_list(con) -> list[dict]:
    return dicts(con.execute(
        "SELECT school_id, school_name FROM school WHERE school_type='J' AND status=1"
        " ORDER BY school_id"))


def preview(con, *, school_id: str, total_quota: int | None = None,
            zz_flag: int | None = None) -> dict:
    school = repo.get_school(con, school_id)
    if school["school_type"] != "H":
        raise AppError("E-VAL-001", "只有高中可以设计划")
    if school.get("status", 1) != 1:
        raise AppError("E-VAL-001", f"高中 {school_id} 已停用，不能设计划")
    if total_quota is not None and total_quota != school["total_quota"]:
        raise AppError("E-VAL-001",
                       f"计划生成必须使用学校总计划 total_quota={school['total_quota']}，"
                       f"不接受独立请求值 {total_quota}")
    if zz_flag is not None and zz_flag != school["zz_flag"]:
        raise AppError("E-VAL-001",
                       f"计划生成必须使用学校自招标记 zz_flag={school['zz_flag']}，"
                       f"不接受独立请求值 {zz_flag}")
    total = school["total_quota"]
    zz = school["zz_flag"] or 0
    split = _split(total, zz, school["recv_batch"])
    juniors = [j["school_id"] for j in junior_list(con)] if school["recv_batch"] == 3 else []
    subplans = _distribute(split["mb"], juniors)
    return {
        "school": school,
        "split": split,
        "subplans": subplans,
        "checks": {
            "sum_eq_total": split["zz"] + split["mb"] + split["tk"] == total,
            "subplan_sum": sum(x["quota"] for x in subplans) == split["mb"],
        },
        "params": {"zz_rate": 10, "p2_rate": 50, "rounding": "向下取整"},
    }


def generate(con, *, year: int, ver: int, school_id: str, total_quota: int | None = None,
             zz_flag: int | None = None, junior_alloc=None, ctrl_line_b1=None,
             ctrl_line_b2=None, replace: bool = False) -> dict:
    with tx(con):
        _assert_editable(con, year, ver)
        res = _generate(con, year=year, ver=ver, school_id=school_id,
                        total_quota=total_quota, zz_flag=zz_flag,
                        junior_alloc=junior_alloc, ctrl_line_b1=ctrl_line_b1,
                        ctrl_line_b2=ctrl_line_b2, replace=replace)
        refresh_data_hash(con, year, ver)
        return res


def _generate(con, *, year, ver, school_id, total_quota, zz_flag, junior_alloc,
              ctrl_line_b1, ctrl_line_b2, replace=False) -> dict:
    school = repo.get_school(con, school_id)
    if school["school_type"] != "H":
        raise AppError("E-VAL-001", "只有高中可以设计划")
    if school.get("status", 1) != 1:
        raise AppError("E-VAL-001", f"高中 {school_id} 已停用，不能生成计划")
    if total_quota is not None and total_quota != school["total_quota"]:
        raise AppError("E-VAL-001",
                       f"计划生成必须使用学校 total_quota={school['total_quota']}，不接受独立值 {total_quota}")
    if zz_flag is not None and zz_flag != school["zz_flag"]:
        raise AppError("E-VAL-001",
                       f"计划生成必须使用学校 zz_flag={school['zz_flag']}，不接受独立值 {zz_flag}")
    total_quota = school["total_quota"]
    zz_flag = school["zz_flag"] or 0
    ver_row = repo.get_version(con, year, ver)
    split = _split(total_quota, zz_flag, school["recv_batch"])
    existing = con.execute(
        "SELECT COUNT(*) FROM plan WHERE year=? AND ver=? AND school_id=?",
        (year, ver, school_id)).fetchone()[0]
    if existing and not replace:
        raise AppError("E-CONFLICT",
                       f"{school_id} 在 {year}-V{ver} 已有 {existing} 条计划；"
                       "请先预览并逐行修订，或确认覆盖/停用后再生成", 409)
    if existing and replace:
        refs = con.execute(
            "SELECT COUNT(*) FROM plan p WHERE p.year=? AND p.ver=? AND p.school_id=?"
            " AND (EXISTS (SELECT 1 FROM admission a WHERE a.plan_id=p.plan_id)"
            "   OR EXISTS (SELECT 1 FROM bid_log b WHERE b.plan_id=p.plan_id)"
            "   OR EXISTS (SELECT 1 FROM transfer_log t WHERE t.from_plan_id=p.plan_id OR t.to_plan_id=p.plan_id))",
            (year, ver, school_id)).fetchone()[0]
        if refs:
            raise AppError("E-CONFLICT", "已有历史运行引用的计划只能停用或新建数据版本，不能覆盖删除", 409)
        con.execute("DELETE FROM plan WHERE year=? AND ver=? AND school_id=?", (year, ver, school_id))

    if junior_alloc:
        alloc = [{"junior_id": a.junior_id if hasattr(a, "junior_id") else a["junior_id"],
                  "quota": a.quota if hasattr(a, "quota") else a["quota"]} for a in junior_alloc]
    else:
        alloc = _distribute(split["mb"], [j["school_id"] for j in junior_list(con)])
    if sum(x["quota"] for x in alloc) != split["mb"]:
        raise AppError("E-VAL-001",
                       f"子计划合计 {sum(x['quota'] for x in alloc)} ≠ 二批计划 {split['mb']}")
    seen_j = set()
    for x in alloc:
        if x["quota"] <= 0:
            raise AppError("E-VAL-001", f"二批子计划名额必须为正（{x['junior_id']}）")
        if x["junior_id"] in seen_j:
            raise AppError("E-VAL-001", f"二批子计划初中重复：{x['junior_id']}")
        seen_j.add(x["junior_id"])
        if not con.execute("SELECT 1 FROM school WHERE school_id=? AND school_type='J' AND status=1",
                           (x["junior_id"],)).fetchone():
            raise AppError("E-VAL-001", f"初中 {x['junior_id']} 不存在、不是 J 类学校或已停用")

    # 默认计划控制线必须为 L；显式传入值时不得低于 L
    ctrl1 = ver_row["base_l"] if ctrl_line_b1 is None else ctrl_line_b1
    ctrl2 = ver_row["base_l"] if ctrl_line_b2 is None else ctrl_line_b2
    if ctrl1 < ver_row["base_l"] or ctrl2 < ver_row["base_l"]:
        raise AppError("E-VAL-001", "一批/二批控制线不得低于 L")

    created = []
    if split["zz"] > 0:
        cur = con.execute(
            "INSERT INTO plan (year, ver, school_id, batch, category, junior_id, init_quota, ctrl_line)"
            " VALUES (?,?,?,1,'ZZ',NULL,?,?)", (year, ver, school_id, split["zz"], ctrl1))
        created.append(cur.lastrowid)
    for x in alloc:
        cur = con.execute(
            "INSERT INTO plan (year, ver, school_id, batch, category, junior_id, init_quota, ctrl_line)"
            " VALUES (?,?,?,2,'MB',?,?,?)", (year, ver, school_id, x["junior_id"], x["quota"], ctrl2))
        created.append(cur.lastrowid)
    tk_batch = 3 if school["recv_batch"] == 3 else 4
    if split["tk"] > 0:
        cur = con.execute(
            "INSERT INTO plan (year, ver, school_id, batch, category, junior_id, init_quota, ctrl_line)"
            " VALUES (?,?,?,?, 'TK', NULL, ?, ?)",
            (year, ver, school_id, tk_batch, split["tk"], ver_row["base_l"]))
        created.append(cur.lastrowid)
    return {"created": created, "count": len(created), "split": split,
            "subplans": alloc, "school_id": school_id, "year": year, "ver": ver}


# ---------------------------------------------------------------- 计划逐行维护
def _plan_relation_error(con, data: dict, L: int, exclude_plan_id=None) -> None:
    school = repo.get_school(con, data["school_id"])
    if school["school_type"] != "H":
        raise AppError("E-VAL-001", f"{data['school_id']} 不是高中，不能设计划")
    if school.get("status", 1) != 1:
        raise AppError("E-VAL-001", f"高中 {data['school_id']} 已停用，不能关联新计划")
    batch, cat = data["batch"], data["category"]
    if (batch, cat) not in PLAN_META:
        raise AppError("E-VAL-001", f"批次 {batch} 与类别 {cat} 不匹配")
    recv, zz = school["recv_batch"], school["zz_flag"] or 0
    if recv == 4 and (batch != 4 or cat != "TK"):
        raise AppError("E-VAL-001", "第四批高中只能设置第四批统招 TK 计划")
    if recv == 3 and batch == 4:
        raise AppError("E-VAL-001", "第三批高中不得设置第四批计划")
    if batch == 1 and not (recv == 3 and zz == 1):
        raise AppError("E-VAL-001", "第一批计划只属于第三批且有自招资格的高中")
    if batch in (2, 3) and recv != 3:
        raise AppError("E-VAL-001", "第二、三批计划只属于第三批高中")
    jr = data.get("junior_id")
    if cat == "MB":
        if not jr:
            raise AppError("E-VAL-001", "第二批名额分配子计划必须填写 junior_id")
        j = con.execute(
            "SELECT 1 FROM school WHERE school_id=? AND school_type='J' AND status=1",
            (jr,)).fetchone()
        if not j:
            raise AppError("E-VAL-001", f"初中 {jr} 不存在、不是 J 类学校或已停用")
    elif jr:
        raise AppError("E-VAL-001", "只有第二批 MB 子计划可以填写 junior_id")
    if data["init_quota"] is None or data["init_quota"] < 0:
        raise AppError("E-VAL-001", "计划名额 init_quota 不能为负")
    if data["ctrl_line"] is None or data["ctrl_line"] < L:
        raise AppError("E-VAL-001", f"计划控制线不得低于 L={L}")
    if data.get("status", 1) not in (0, 1):
        raise AppError("E-VAL-001", "计划状态 status 只能为 0 或 1")
    if data.get("parent_id") is not None:
        raise AppError("E-VAL-001",
                       "计划模型为扁平批次计划：parent_id 必须为空，二批子计划通过 junior_id 关联")
    q = ("SELECT plan_id FROM plan WHERE year=? AND ver=? AND school_id=? AND batch=?"
         " AND category=? AND IFNULL(junior_id,'-')=?")
    args = [data["year"], data["ver"], data["school_id"], batch, cat, jr if jr else "-"]
    if exclude_plan_id is not None:
        q += " AND plan_id<>?"
        args.append(exclude_plan_id)
    if con.execute(q, args).fetchone():
        raise AppError("E-CONFLICT",
                       f"{data['school_id']} 在 {data['year']}-V{data['ver']} 的第 {batch} 批"
                       f" {cat} 计划已存在（年度/高中/批次/类别/生源初中唯一）", 409)


def create_plan(con, data: dict) -> dict:
    with tx(con):
        _assert_editable(con, data["year"], data["ver"])
        _, L = _version_l(con, data["year"], data["ver"])
        payload = {"year": data["year"], "ver": data["ver"], "school_id": data["school_id"],
                   "batch": data["batch"], "category": data["category"],
                   "junior_id": data.get("junior_id"), "init_quota": data["init_quota"],
                   "ctrl_line": (data["ctrl_line"] if data.get("ctrl_line") is not None else L),
                   "parent_id": data.get("parent_id"),
                   "status": data.get("status", 1)}
        _plan_relation_error(con, payload, L)
        row = repo.create_plan(con, payload)
        refresh_data_hash(con, data["year"], data["ver"])
        return row


def update_plan(con, plan_id: int, data: dict) -> dict:
    with tx(con):
        old = repo.get_plan_raw(con, plan_id)
        refs = repo.plan_reference_count(con, plan_id)
        changed = {k for k in ("init_quota", "ctrl_line", "status", "junior_id")
                   if k in data and data[k] is not None and old.get(k) != data[k]}
        if "status" in data and data["status"] is not None and data["status"] not in (0, 1):
            raise AppError("E-VAL-001", "计划状态 status 只能为 0 或 1")
        if data.get("parent_id") is not None:
            raise AppError("E-VAL-001",
                           "计划模型为扁平批次计划：parent_id 必须为空，二批子计划通过 junior_id 关联")
        if refs > 0:
            if changed - {"status"}:
                raise AppError("E-CONFLICT",
                               "已有历史引用的计划只能停用（status=0），不能修改名额/控制线/初中", 409)
            if data.get("status") is not None and data.get("status") != old["status"]:
                if con.execute(
                        "SELECT 1 FROM sim_run WHERE year=? AND ver=? AND status=1 LIMIT 1",
                        (old["year"], old["ver"])).fetchone():
                    raise AppError("E-CONFLICT",
                                   "数据版本正在运行投档，运行期间不能修改或停用计划；请等待运行结束",
                                   409, {"plan_id": plan_id})
            if old["status"] == 0 and data.get("status") == 1:
                raise AppError("E-CONFLICT", "已有历史引用的计划只能停用，不能重新启用", 409)
            if "status" in data and data["status"] is not None:
                row = repo.update_plan(con, plan_id, {"status": data["status"]})
                refresh_data_hash(con, old["year"], old["ver"])
                return row
            return repo.get_plan_raw(con, plan_id)
        _assert_editable(con, old["year"], old["ver"])
        _, L = _version_l(con, old["year"], old["ver"])
        merged = dict(old)
        for k in ("init_quota", "ctrl_line", "status", "junior_id"):
            if k in data:
                merged[k] = data[k]
        _plan_relation_error(con, merged, L, exclude_plan_id=plan_id)
        row = repo.update_plan(con, plan_id, data)
        refresh_data_hash(con, old["year"], old["ver"])
        return row


def delete_plan(con, plan_id: int) -> dict:
    with tx(con):
        old = repo.get_plan_raw(con, plan_id)
        if repo.plan_reference_count(con, plan_id) > 0:
            if old.get("status", 1) != 0 and con.execute(
                    "SELECT 1 FROM sim_run WHERE year=? AND ver=? AND status=1 LIMIT 1",
                    (old["year"], old["ver"])).fetchone():
                raise AppError("E-CONFLICT",
                               "数据版本正在运行投档，运行期间不能停用计划；请等待运行结束",
                               409, {"plan_id": plan_id})
            repo.update_plan(con, plan_id, {"status": 0})
            refresh_data_hash(con, old["year"], old["ver"])
            return {"plan_id": plan_id, "deleted": False, "action": "disabled",
                    "message": "计划已被历史运行引用，已停用而非物理删除"}
        _assert_editable(con, old["year"], old["ver"])
        res = repo.delete_plan(con, plan_id)
        refresh_data_hash(con, old["year"], old["ver"])
        return res


# ---------------------------------------------------------------- 考生
def _validate_student_values(con, data: dict, existing: dict | None = None) -> dict:
    cur = dict(existing or {})
    cur.update(data)
    if not cur.get("student_id"):
        raise AppError("E-VAL-001", "student_id 不能为空")
    if not cur.get("name"):
        raise AppError("E-VAL-001", "考生姓名不能为空")
    j = con.execute("SELECT 1 FROM school WHERE school_id=? AND school_type='J' AND status=1",
                    (cur.get("junior_id"),)).fetchone()
    if not j:
        raise AppError("E-VAL-001", f"初中 {cur.get('junior_id')} 不存在、不是 J 类学校或已停用")
    score = cur.get("total_score")
    if score is None or not isinstance(score, int) or score < 0 or score > 810:
        raise AppError("E-VAL-001", "总分 total_score 必须为 0—810 的整数")
    tie = cur.get("tie_no")
    if tie is None or tie < 1:
        raise AppError("E-VAL-001", "同分序号 tie_no 必须为正整数")
    if cur.get("status", 1) not in (0, 1):
        raise AppError("E-VAL-001", "status 必须为 0 或 1")
    sid = cur.get("student_id")
    if sid and cur.get("year") is not None and cur.get("ver") is not None:
        dup = con.execute(
            "SELECT student_id FROM student WHERE year=? AND ver=? AND total_score=?"
            " AND tie_no=? AND student_id<>?",
            (cur["year"], cur["ver"], score, tie, sid)).fetchone()
        if dup:
            raise AppError(
                "E-CONFLICT",
                f"同分序号 {tie}（总分 {score}）已被考生 {dup[0]} 占用，同一总分内同分序号必须唯一",
                409, {"student_id": sid, "total_score": score, "tie_no": tie,
                      "conflict_student_id": dup[0]})
    return cur


def create_student(con, data: dict) -> dict:
    with tx(con):
        _assert_editable(con, data["year"], data["ver"])
        repo.get_version(con, data["year"], data["ver"])
        if repo_student_exists(con, data["student_id"]):
            raise AppError("E-CONFLICT", f"考生 {data['student_id']} 已存在", 409)
        vals = _validate_student_values(con, data)
        row = repo.create_student(con, vals)
        refresh_data_hash(con, data["year"], data["ver"])
        return row


def update_student(con, student_id: str, data: dict) -> dict:
    with tx(con):
        old = repo.get_student(con, student_id)
        _assert_editable(con, old["year"], old["ver"])
        vals = _validate_student_values(con, data, old)
        for k in ("name", "junior_id", "total_score", "tie_no", "status"):
            if k in data:
                vals[k] = data[k]
        row = repo.update_student(con, student_id, {k: vals[k] for k in
                                                     ("name", "junior_id", "total_score", "tie_no", "status")})
        refresh_data_hash(con, old["year"], old["ver"])
        return row


def delete_student(con, student_id: str) -> dict:
    with tx(con):
        old = repo.get_student(con, student_id)
        _assert_editable(con, old["year"], old["ver"])
        res = repo.delete_student(con, student_id)
        refresh_data_hash(con, old["year"], old["ver"])
        return res


def repo_student_exists(con, student_id: str) -> bool:
    return con.execute("SELECT 1 FROM student WHERE student_id=?", (student_id,)).fetchone() is not None


# ---------------------------------------------------------------- 自招资格
def _validate_qualification(con, student_id: str, school_id: str, data: dict,
                            existing: dict | None = None) -> dict:
    stu = repo.get_student(con, student_id)
    sch = repo.get_school(con, school_id)
    if sch["school_type"] != "H":
        raise AppError("E-VAL-001", "自招资格只能指向高中")
    if sch.get("status", 1) != 1:
        raise AppError("E-VAL-001", f"高中 {school_id} 已停用，不能关联自招资格")
    merged = dict(existing or {})
    merged.update({k: v for k, v in data.items() if v is not None})
    rank = merged.get("rank_no")
    if rank is None or rank < 1:
        raise AppError("E-VAL-001", "自招考核排名 rank_no 必须为正整数")
    if merged.get("qual_status", 1) not in (0, 1):
        raise AppError("E-VAL-001", "qual_status 必须为 0 或 1")
    dup = con.execute(
        "SELECT student_id FROM zz_qualification WHERE school_id=? AND rank_no=? AND student_id<>?",
        (school_id, rank, student_id)).fetchone()
    if dup:
        raise AppError("E-CONFLICT", f"{school_id} 校内考核排名 {rank} 已被 {dup[0]} 占用", 409)
    merged.setdefault("qual_status", 1)
    if merged.get("score_snapshot") is None:
        merged["score_snapshot"] = stu["total_score"]
    merged["student_id"], merged["school_id"] = student_id, school_id
    return merged


def create_qualification(con, data: dict) -> dict:
    with tx(con):
        stu = repo.get_student(con, data["student_id"])
        _assert_editable(con, stu["year"], stu["ver"])
        if con.execute("SELECT 1 FROM zz_qualification WHERE student_id=? AND school_id=?",
                       (data["student_id"], data["school_id"])).fetchone():
            raise AppError("E-CONFLICT", "该考生自招资格已存在", 409)
        vals = _validate_qualification(con, data["student_id"], data["school_id"], data)
        row = repo.create_qualification(con, vals)
        refresh_data_hash(con, stu["year"], stu["ver"])
        return row


def update_qualification(con, student_id: str, school_id: str, data: dict) -> dict:
    with tx(con):
        stu = repo.get_student(con, student_id)
        _assert_editable(con, stu["year"], stu["ver"])
        old = repo.get_qualification(con, student_id, school_id)
        vals = _validate_qualification(con, student_id, school_id, data, old)
        payload = {k: vals[k] for k in ("qual_status", "rank_no", "score_snapshot")}
        row = repo.update_qualification(con, student_id, school_id, payload)
        refresh_data_hash(con, stu["year"], stu["ver"])
        return row


def delete_qualification(con, student_id: str, school_id: str) -> dict:
    with tx(con):
        stu = repo.get_student(con, student_id)
        _assert_editable(con, stu["year"], stu["ver"])
        res = repo.delete_qualification(con, student_id, school_id)
        refresh_data_hash(con, stu["year"], stu["ver"])
        return res


# ---------------------------------------------------------------- 志愿
def _validate_volunteer(con, student_id: str, batch: int, vol_no: int, school_id: str,
                        *, exclude_self: bool = False) -> tuple[dict, list[str]]:
    stu = repo.get_student(con, student_id)
    sch = repo.get_school(con, school_id)
    if sch["school_type"] != "H":
        raise AppError("E-VAL-001", "志愿目标学校必须是高中")
    if sch.get("status", 1) != 1:
        raise AppError("E-VAL-001", f"高中 {school_id} 已停用，不能填报或修改为其志愿")
    if batch not in BATCH_CAP:
        raise AppError("E-VAL-001", "志愿批次必须为 1—4")
    if vol_no < 1 or vol_no > BATCH_CAP[batch]:
        raise AppError("E-VAL-001", f"第 {batch} 批志愿序号必须在 1—{BATCH_CAP[batch]} 之间")
    if sch["recv_batch"] == 4 and batch in (1, 2):
        raise AppError("E-VAL-001", "第四批高中不接受第一批/第二批志愿")
    if batch == 1 and not (sch["recv_batch"] == 3 and sch["zz_flag"] == 1):
        raise AppError("E-VAL-001", "第一批志愿只能填报第三批且有自招资格的高中")
    has_plan = con.execute(
        "SELECT 1 FROM plan WHERE year=? AND ver=? AND school_id=? AND batch=? AND status=1",
        (stu["year"], stu["ver"], school_id, batch)).fetchone()
    warnings: list[str] = []
    invalid_reason = None
    if batch == 2:
        sub = con.execute(
            "SELECT 1 FROM plan WHERE year=? AND ver=? AND school_id=? AND batch=2"
            " AND junior_id=? AND status=1",
            (stu["year"], stu["ver"], school_id, stu["junior_id"])).fetchone()
        if not has_plan:
            raise AppError("E-VAL-001", f"{school_id} 在 {stu['year']}-V{stu['ver']} 没有有效第二批计划")
        if not sub:
            invalid_reason = "N-05"
            warnings.append(f"{school_id} 在初中 {stu['junior_id']} 无二批子计划，按 R-TD-04 记为 N-05（本校无名额）")
    elif not has_plan:
        raise AppError("E-VAL-001", f"{school_id} 在 {stu['year']}-V{stu['ver']} 第 {batch} 批没有有效计划")
    # 志愿序号必须从 1 连续；新建/修改不能跳跃
    existing_nos = [r[0] for r in con.execute(
        "SELECT vol_no FROM volunteer WHERE student_id=? AND batch=? ORDER BY vol_no",
        (student_id, batch)).fetchall()]
    others = [n for n in existing_nos if not (exclude_self and n == vol_no)]
    if vol_no in others:
        raise AppError("E-CONFLICT", f"考生 {student_id} 第{batch}批第{vol_no}志愿已存在", 409)
    if vol_no > len(others) + 1:
        raise AppError("E-VAL-001", "志愿序号必须从 1 起连续，不能跳号")
    return {"student_id": student_id, "batch": batch, "vol_no": vol_no,
            "school_id": school_id, "valid_flag": 1, "invalid_reason": invalid_reason}, warnings


def create_volunteer(con, data: dict) -> dict:
    with tx(con):
        stu = repo.get_student(con, data["student_id"])
        _assert_editable(con, stu["year"], stu["ver"])
        payload, warnings = _validate_volunteer(con, data["student_id"], data["batch"],
                                                 data["vol_no"], data["school_id"])
        row = repo.create_volunteer(con, payload)
        refresh_data_hash(con, stu["year"], stu["ver"])
        if warnings:
            row["warnings"] = warnings
        return row


def update_volunteer(con, student_id: str, batch: int, vol_no: int, data: dict) -> dict:
    with tx(con):
        stu = repo.get_student(con, student_id)
        _assert_editable(con, stu["year"], stu["ver"])
        old = repo.get_volunteer(con, student_id, batch, vol_no)
        target_school = data.get("school_id", old["school_id"])
        payload, warnings = _validate_volunteer(con, student_id, batch, vol_no, target_school,
                                                exclude_self=True)
        row = repo.update_volunteer(con, student_id, batch, vol_no,
                                    {"school_id": target_school, "valid_flag": 1,
                                     "invalid_reason": payload["invalid_reason"]})
        refresh_data_hash(con, stu["year"], stu["ver"])
        if warnings:
            row["warnings"] = warnings
        return row


def delete_volunteer(con, student_id: str, batch: int, vol_no: int) -> dict:
    with tx(con):
        stu = repo.get_student(con, student_id)
        _assert_editable(con, stu["year"], stu["ver"])
        res = repo.delete_volunteer(con, student_id, batch, vol_no)
        refresh_data_hash(con, stu["year"], stu["ver"])
        return res


# ---------------------------------------------------------------- 版本参数配置
def _validate_version_payload(data: dict, existing: dict | None = None, creating=False) -> dict:
    cur = dict(existing or {})
    cur.update({k: v for k, v in data.items() if v is not None and k != "grad_cnt"})
    explicit_k = data.get("grad_cnt")
    try:
        # 未显式提供 K 时按公式 K=ceil((G1-L)/Δ) 自动计算；显式提供则必须与公式一致
        k = engine_api.validate_params(cur.get("base_l"), cur.get("base_g1"),
                                       cur.get("grad_step"), explicit_k)
    except ValueError as e:
        raise AppError("E-VAL-001", str(e), 400, {"rule": "R-GR-01/R-GR-02/R-GR-08"})
    cur["grad_cnt"] = k
    L = cur["base_l"]
    for i in range(1, 5):
        key = f"ctrl_b{i}"
        val = cur.get(key)
        # 保留字段只作为生成默认值，默认值必须为 L；显式提供时不得低于 L
        if val is None:
            cur[key] = L
        elif val < L:
            raise AppError("E-VAL-001", f"{key} 计划控制线默认值不得低于 L={L}")
    for key in ("zz_rate", "p2_rate"):
        val = cur.get(key, 10 if key == "zz_rate" else 50)
        if val < 0 or val > 100:
            raise AppError("E-VAL-001", f"{key} 必须在 0—100 之间")
        cur.setdefault(key, val)
    if cur.get("status", 1) not in (0, 1):
        raise AppError("E-VAL-001", "status 必须为 0 或 1")
    return cur


def first_gradient(con, year: int, ver: int) -> dict:
    """预览第一梯度线，不自动改写版本参数。"""
    repo.get_version(con, year, ver)
    counts = repo.score_counts(con, year, ver)
    total = sum(n for _, n in counts)
    if total == 0:
        raise AppError("E-VAL-001", "当前版本没有考生，无法计算第一梯度线", 400)

    # 前 10% 人数向上取整，累计到边界分数时整组同分考生一起入档。
    target = (total + 9) // 10
    included = 0
    for score, count in counts:
        included += count
        if included >= target:
            break
    return {"base_g1": score, "students": total, "target": target, "included": included}


def create_version(con, data: dict) -> dict:
    with tx(con):
        if con.execute("SELECT 1 FROM sys_version WHERE year=? AND ver=?",
                       (data["year"], data["ver"])).fetchone():
            raise AppError("E-CONFLICT", f"版本 {data['year']}-V{data['ver']} 已存在", 409)
        if con.execute("SELECT 1 FROM sys_version LIMIT 1").fetchone():
            raise AppError("E-CONFLICT",
                           "同一数据库仅支持一个数据版本；新增数据版本请使用独立的版本库文件"
                           "并在系统管理中切换，避免同库多版本口径混用", 409)
        merged = {k: data.get(k) for k in ("base_l", "base_g1", "grad_step", "grad_cnt",
                                          "ctrl_b1", "ctrl_b2", "ctrl_b3", "ctrl_b4",
                                          "zz_rate", "p2_rate", "status")}
        vals = _validate_version_payload(merged, creating=True)
        payload = dict(data)
        payload.update({k: vals[k] for k in ("base_l", "base_g1", "grad_step", "grad_cnt",
                                             "ctrl_b1", "ctrl_b2", "ctrl_b3", "ctrl_b4",
                                             "zz_rate", "p2_rate", "status")})
        row = repo.create_version(con, payload)
        refresh_data_hash(con, data["year"], data["ver"])
        return row


def update_version(con, year: int, ver: int, data: dict) -> dict:
    with tx(con):
        _assert_editable(con, year, ver)
        old = repo.get_version(con, year, ver)
        vals = _validate_version_payload(data, old)
        payload = {k: vals[k] for k in ("base_l", "base_g1", "grad_step", "grad_cnt",
                                         "ctrl_b1", "ctrl_b2", "ctrl_b3", "ctrl_b4",
                                         "zz_rate", "p2_rate")}
        for k in ("status", "remark"):
            if k in data and data[k] is not None:
                payload[k] = data[k]
        # 明确记录本次配置变更来源
        note = f"参数更新：L={vals['base_l']},G1={vals['base_g1']},Δ={vals['grad_step']},K={vals['grad_cnt']}"
        if payload.get("remark"):
            payload["remark"] = f"{payload['remark']}；{note}"
        elif old.get("remark"):
            payload["remark"] = f"{old['remark']}；{note}"
        else:
            payload["remark"] = note
        row = repo.update_version(con, year, ver, payload)
        refresh_data_hash(con, year, ver)
        return row