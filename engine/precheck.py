# -*- coding: utf-8 -*-
"""运行前预检（对应说明书 4.2 / 表31 的 P-01—P-12）。

12 项，阻塞项一旦命中，执行模拟立刻中止：
sim_run.status = 3，remark 里写命中的编号与样例，不产生任何录取数据。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field

from engine.candidate import validate_params

BATCH_CAP = {1: 1, 2: 3, 3: 6, 4: 6}


@dataclass
class Item:
    code: str
    name: str
    level: str                     # 阻塞 / 警告
    rows: int = 0
    sample: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.rows == 0

    def as_dict(self) -> dict:
        return dict(code=self.code, name=self.name, level=self.level,
                    rows=self.rows, sample=self.sample[:20], ok=self.ok)


def _rows(con, sql, params=()):
    return [tuple(r) for r in con.execute(sql, params).fetchall()]


# ---------------------------------------------------------------- P-12 用的数据哈希
# 只覆盖与当前版本投档有关的内容；有 year/ver 字段的表按版本过滤，避免多版本相互污染。
HASH_SQL = (
    ("sys_version", "SELECT year, ver, base_l, base_g1, grad_step, grad_cnt,"
                    " ctrl_b1, ctrl_b2, ctrl_b3, ctrl_b4, zz_rate, p2_rate,"
                    " seed, scale_cfg, status"
                    " FROM sys_version WHERE year=? AND ver=?", None),
    ("school", "SELECT school_id, school_name, school_type, district, recv_batch, zz_flag, total_quota, status FROM school ORDER BY school_id", ()),
    ("student", "SELECT student_id, name, junior_id, total_score, tie_no, status"
                " FROM student INDEXED BY sqlite_autoindex_student_1"
                " WHERE year=? AND ver=? ORDER BY student_id", None),
    ("volunteer", "SELECT v.student_id, v.batch, v.vol_no, v.school_id, v.valid_flag, v.invalid_reason"
                   " FROM volunteer v INDEXED BY sqlite_autoindex_volunteer_1"
                   " CROSS JOIN student s ON s.student_id = v.student_id"
                   " WHERE s.year=? AND s.ver=?"
                   " ORDER BY v.student_id, v.batch, v.vol_no", None),
    ("plan", "SELECT plan_id, school_id, batch, category, junior_id, init_quota, ctrl_line, parent_id, status"
             " FROM plan WHERE year=? AND ver=? ORDER BY plan_id", None),
    ("zz_qualification", "SELECT z.student_id, z.school_id, z.qual_status, z.rank_no"
                         " FROM zz_qualification z INDEXED BY sqlite_autoindex_zz_qualification_1"
                         " CROSS JOIN student s ON s.student_id = z.student_id"
                         " WHERE s.year=? AND s.ver=?"
                         " ORDER BY z.student_id, z.school_id", None),
)


def data_hash(con, year, ver) -> str:
    """把五张业务表按固定顺序拼成一行一行的文本，算 SHA-256（分块更新减少 Python 调用）。"""
    h = hashlib.sha256()
    for name, sql, fixed_params in HASH_SQL:
        h.update(name.encode())
        params = fixed_params if fixed_params is not None else (year, ver)
        cur = con.execute(sql, params)
        while True:
            chunk = cur.fetchmany(20000)
            if not chunk:
                break
            h.update(b"".join(
                ("|".join("" if v is None else str(v) for v in row) + "\n").encode()
                for row in chunk))
    return h.hexdigest()


# ---------------------------------------------------------------- 计划结构校验（预检 / 导入 / API 共用口径）
def plan_structure_errors(con, year: int, ver: int) -> list[tuple]:
    """返回计划结构错误行：(school_id, issue)。

    同时校验“学校接收批次—计划批次—类别—自招资格”关系、总计划守恒、
    10%/50% 完整切分比例、二批子计划合计以及初中唯一性。
    对于历史手工最小场景库（scale_cfg 为空且只含单一批次计划），保留总额校验，
    不强制要求它具备完整三批结构；生成库/带规模配置的库一律严格校验。
    """
    old = con.row_factory
    con.row_factory = sqlite3.Row
    try:
        ver_row = con.execute(
            "SELECT base_l, scale_cfg FROM sys_version WHERE year=? AND ver=?", (year, ver)).fetchone()
        if ver_row is None:
            return [("sys_version", "版本不存在")]
        L = ver_row["base_l"]
        scale_raw = ver_row["scale_cfg"]
        has_scale = bool(scale_raw and str(scale_raw).strip() not in ("", "null", "{}"))
        schools = con.execute(
            "SELECT school_id, school_type, recv_batch, zz_flag, total_quota, status"
            " FROM school WHERE school_type='H' ORDER BY school_id").fetchall()
        junior_status = {r[0]: r[1] for r in con.execute(
            "SELECT school_id, status FROM school WHERE school_type='J'").fetchall()}
        plans_by_school: dict[str, list[sqlite3.Row]] = {}
        for p in con.execute(
                "SELECT plan_id, school_id, batch, category, junior_id, init_quota, ctrl_line, status"
                " FROM plan WHERE year=? AND ver=? ORDER BY plan_id", (year, ver)).fetchall():
            plans_by_school.setdefault(p["school_id"], []).append(p)

        errors: list[tuple] = []
        high_ids = set()
        for sch in schools:
            sid = sch["school_id"]
            high_ids.add(sid)
            recv = sch["recv_batch"]
            zz = sch["zz_flag"]
            total = sch["total_quota"]
            plans = plans_by_school.get(sid, [])
            # R-PL-06：同一高中同批次同类别同生源初中的计划只能有一条；SQLite 的 UNIQUE
            # 对 NULL 不判重，因此必须在此显式校验（含一/三/四批无初中计划与停用计划）。
            seen_plan_keys: dict[tuple, str] = {}
            for p in plans:
                pkey = (p["batch"], p["category"], p["junior_id"] or "-")
                if pkey in seen_plan_keys:
                    errors.append((sid, f"计划唯一键重复：{seen_plan_keys[pkey]} 与 {p['plan_id']}"))
                else:
                    seen_plan_keys[pkey] = p["plan_id"]
            if recv not in (3, 4):
                errors.append((sid, "recv_batch 必须为 3 或 4"))
                continue
            if zz not in (0, 1):
                errors.append((sid, "zz_flag 必须为 0 或 1"))
                continue
            if recv == 4 and zz != 0:
                errors.append((sid, "第四批高中不得设置自招资格 zz_flag"))
            if recv == 3 and total is not None and total < 0:
                errors.append((sid, "total_quota 不能为负"))
            active = [p for p in plans if p["status"] == 1]
            quota_sum = sum(p["init_quota"] for p in plans)
            if quota_sum != (total if total is not None else -1):
                errors.append((sid, f"计划总额 {quota_sum} 不等于学校总计划 {total}"))
            # 停用学校不得再保留启用计划；停用计划保留在完整结构中用于守恒校验
            if sch["status"] != 1 and active:
                errors.append((sid, "学校已停用但仍有启用计划，不得参与投档"))
            # 关系校验对所有计划生效（完整结构校验）
            for p in plans:
                b, cat, jr, q, ctrl = p["batch"], p["category"], p["junior_id"], p["init_quota"], p["ctrl_line"]
                if q is None or q < 0:
                    errors.append((sid, f"计划 {p['plan_id']} 名额为负"))
                if ctrl is None or ctrl < L:
                    errors.append((sid, f"计划 {p['plan_id']} 控制线低于 L={L}"))
                legal_cat = ((b == 1 and cat == "ZZ") or (b == 2 and cat == "MB")
                             or (b in (3, 4) and cat == "TK"))
                if not legal_cat:
                    errors.append((sid, f"计划 {p['plan_id']} 批次 {b} 与类别 {cat} 不匹配"))
                if b == 2 and not jr:
                    errors.append((sid, f"计划 {p['plan_id']} 二批子计划缺初中"))
                if b == 2 and jr and jr not in junior_status:
                    errors.append((sid, f"计划 {p['plan_id']} 子计划初中 {jr} 不存在"))
                if recv == 4 and b != 4:
                    errors.append((sid, f"第四批高中不得有第 {b} 批计划"))
                if recv == 3 and b == 4:
                    errors.append((sid, f"第三批高中不得有第四批计划"))
                if b == 1 and not (recv == 3 and zz == 1):
                    errors.append((sid, f"计划 {p['plan_id']} 第一批计划要求第三批高中且 zz_flag=1"))
                if b == 2 and recv != 3:
                    errors.append((sid, "第二批计划只能属于第三批高中"))
                if b == 3 and recv != 3:
                    errors.append((sid, "第三批计划只能属于第三批高中"))
            # 本次运行有效计划（status=1）：必须指向启用学校与启用初中，结构仍需合法
            for p in active:
                b, cat, jr = p["batch"], p["category"], p["junior_id"]
                if sch["status"] != 1:
                    errors.append((sid, f"有效计划 {p['plan_id']} 所属高中已停用"))
                if b == 2 and jr and junior_status.get(jr) != 1:
                    errors.append((sid, f"有效计划 {p['plan_id']} 的初中 {jr} 已停用或不存在"))
            # 完整结构校验：使用该版本全部计划（含已停用计划），避免合法停用触发矛盾阻塞
            all_batches = {p["batch"] for p in plans}
            if recv == 4:
                if any(p["batch"] != 4 or p["category"] != "TK" for p in plans):
                    errors.append((sid, "第四批高中只能设置第四批统招 TK 计划"))
                elif total is not None and sum(p["init_quota"] for p in plans) != total:
                    errors.append((sid, "第四批统招计划合计不等于总计划"))
                continue

            # 第三批高中：是否为完整结构化数据
            batches_present = all_batches
            strict = has_scale or any(b in (1, 4) for b in batches_present) or (
                batches_present and batches_present <= {1, 2, 3} and
                (1 in batches_present or (2 in batches_present and 3 in batches_present)) and
                total is not None and total >= 2)
            # 旧最小场景：只有 batch3（S00/S04）或只有 batch2（S03/S07）且无规模配置时只查关系和总额
            if not has_scale and batches_present in ({3}, {2}):
                strict = False
            if not strict:
                continue
            if total is None:
                errors.append((sid, "缺少 total_quota"))
                continue
            p1_expect = (total * 10 // 100) if zz else 0
            p2_expect = total * 50 // 100
            p3_expect = total - p1_expect - p2_expect
            b1 = [p for p in plans if p["batch"] == 1]
            b2 = [p for p in plans if p["batch"] == 2]
            b3 = [p for p in plans if p["batch"] == 3]
            b4 = [p for p in plans if p["batch"] == 4]
            if b4:
                errors.append((sid, "第三批高中不得设置第四批计划"))
            if sum(p["init_quota"] for p in b1) != p1_expect:
                errors.append((sid, f"第一批计划 {sum(p['init_quota'] for p in b1)} ≠ 应切分 {p1_expect}"))
            if any(p["category"] != "ZZ" or p["junior_id"] is not None for p in b1):
                errors.append((sid, "第一批计划必须为无初中的 ZZ 自招计划"))
            if sum(p["init_quota"] for p in b2) != p2_expect:
                errors.append((sid, f"第二批子计划合计 {sum(p['init_quota'] for p in b2)} ≠ 应切分 {p2_expect}"))
            if any(p["category"] != "MB" or not p["junior_id"] for p in b2):
                errors.append((sid, "第二批计划必须为带初中的 MB 子计划"))
            juniors = [p["junior_id"] for p in b2]
            if len(juniors) != len(set(juniors)):
                errors.append((sid, "同一高中二批子计划初中重复"))
            if any(p["init_quota"] <= 0 for p in b2):
                errors.append((sid, "二批子计划名额必须为正数"))
            if sum(p["init_quota"] for p in b3) != p3_expect:
                errors.append((sid, f"第三批计划 {sum(p['init_quota'] for p in b3)} ≠ 应切分 {p3_expect}"))
            if any(p["category"] != "TK" or p["junior_id"] is not None for p in b3):
                errors.append((sid, "第三批计划必须为无初中的 TK 统招计划"))
        # 计划只能挂在普通高中名下：防止外部库/旧数据把计划挂到初中或不存在学校
        for sid, plist in plans_by_school.items():
            if sid not in high_ids:
                for p in plist:
                    errors.append((sid, f"计划 {p['plan_id']} 所属学校不存在或不是普通高中"))
        return errors
    finally:
        con.row_factory = old


def _relation_errors(con, year, ver) -> list[tuple]:
    """只取学校批次—计划关系类错误，供 P-04 复用。"""
    out = []
    for row in plan_structure_errors(con, year, ver):
        msg = str(row[1]) if len(row) > 1 else ""
        if any(k in msg for k in ("第四批", "第一批", "第二批计划只能", "第三批计划只能",
                                  "zz_flag", "recv_batch", "停用")):
            out.append(row)
    return out


# ---------------------------------------------------------------- 12 项预检
def run(con, *, year: int, ver: int, run_id: int) -> list[Item]:
    items: list[Item] = []

    def add(code, name, level, sql, params):
        rows = _rows(con, sql, params)
        items.append(Item(code, name, level, len(rows), rows))

    # P-01 版本生效 + 参数合法（L>0、G1>L、Δ>0、K=ceil((G1-L)/Δ)）
    vrow = con.execute(
        "SELECT status, base_l, base_g1, grad_step, grad_cnt FROM sys_version WHERE year=? AND ver=?",
        (year, ver)).fetchone()
    p01_rows: list[tuple] = []
    if vrow is None:
        p01_rows.append(("sys_version", year, ver, "缺少版本行"))
    else:
        if vrow[0] != 1:
            p01_rows.append(("sys_version", year, ver, f"版本状态 {vrow[0]} 未生效"))
        try:
            validate_params(vrow[1], vrow[2], vrow[3], vrow[4])
        except ValueError as e:
            p01_rows.append(("sys_version", year, ver, str(e)))
    items.append(Item("P-01", "数据版本与参数合法", "阻塞", len(p01_rows), p01_rows))

    # P-02 计划切分自洽（总额 + 完整切分比例 + 二批子计划合计 + 关系）
    # 完整结构按全部计划（含已停用）校验，有效计划仅参与投档；合法停用不会造成矛盾阻塞。
    structure_errors = plan_structure_errors(con, year, ver)
    p02_rows = list(structure_errors)
    items.append(Item("P-02", "计划切分自洽", "阻塞", len(p02_rows), p02_rows))

    # P-03 控制线不低于 L（版本级默认值与计划级都查）
    add("P-03", "控制线不低于 L", "阻塞",
        "SELECT 'sys_version' AS src, year AS k1, ver AS k2 FROM sys_version"
        " WHERE year=? AND ver=? AND (ctrl_b1<base_l OR ctrl_b2<base_l OR ctrl_b3<base_l OR ctrl_b4<base_l)"
        " UNION ALL"
        " SELECT 'plan', plan_id, ctrl_line FROM plan"
        " WHERE year=? AND ver=? AND ctrl_line < (SELECT base_l FROM sys_version WHERE year=? AND ver=?)",
        (year, ver, year, ver, year, ver))

    # P-04 统招接收批次唯一 + 学校批次/计划关系 + 自招资格关系
    p04_rows = [tuple(r) for r in _rows(con,
        "SELECT school_id, recv_batch FROM school"
        " WHERE school_type='H' AND (recv_batch IS NULL OR recv_batch NOT IN (3,4))", ())]
    p04_rows.extend(row for row in structure_errors
                    if any(k in str(row[1]) for k in (
                        "第四批", "第一批", "第二批计划只能", "第三批计划只能",
                        "zz_flag", "recv_batch", "停用", "所属学校不存在或不是普通高中")))
    # 非法 recv_batch 会同时命中原生查询与结构校验，按行去重后计数
    p04_rows = list(dict.fromkeys(tuple(r) for r in p04_rows))
    items.append(Item("P-04", "统招接收批次与计划关系合法", "阻塞", len(p04_rows), p04_rows))

    # P-05 志愿序号从 1 起连续且不超过批次上限（只校验当前版本有效考生）
    add("P-05", "志愿序号连续", "阻塞",
        "SELECT v.student_id, v.batch, COUNT(*) AS n, MAX(v.vol_no) AS m FROM volunteer v"
        " JOIN student s ON s.student_id=v.student_id"
        " WHERE s.year=? AND s.ver=? AND s.status=1"
        " GROUP BY v.student_id, v.batch HAVING n <> m OR MIN(v.vol_no) <> 1",
        (year, ver))
    bad_cap = _rows(
        con, "SELECT v.student_id, v.batch, MAX(v.vol_no) FROM volunteer v"
             " JOIN student s ON s.student_id=v.student_id"
             " WHERE s.year=? AND s.ver=? AND s.status=1"
             " GROUP BY v.student_id, v.batch", (year, ver))
    bad_cap = [r for r in bad_cap if r[1] in BATCH_CAP and r[2] > BATCH_CAP[r[1]]]
    if bad_cap:
        items[-1].rows += len(bad_cap)
        items[-1].sample = (items[-1].sample + bad_cap)[:20]

    # P-06 同分序号在同分内唯一
    add("P-06", "同分序号唯一", "阻塞",
        "SELECT year, ver, total_score, tie_no, COUNT(*) AS n FROM student"
        " WHERE year=? AND ver=? GROUP BY year, ver, total_score, tie_no HAVING n > 1",
        (year, ver))

    # P-07 自招校内考核排名唯一（按版本隔离，只校验当前版本有效考生的资格）
    add("P-07", "自招排名唯一", "阻塞",
        "SELECT z.school_id, z.rank_no, COUNT(*) AS n FROM zz_qualification z"
        " JOIN student s ON s.student_id=z.student_id"
        " WHERE s.year=? AND s.ver=? AND s.status=1"
        " GROUP BY z.school_id, z.rank_no HAVING n > 1",
        (year, ver))

    # P-08 余额表里不能留有历史明细（录取、投档日志、结转日志三张明细表都不允许残留）
    add("P-08", "计划余额未被占用", "阻塞",
        "SELECT 'admission' AS src, COUNT(*) AS n FROM admission HAVING COUNT(*)>0"
        " UNION ALL"
        " SELECT 'bid_log', COUNT(*) FROM bid_log HAVING COUNT(*)>0"
        " UNION ALL"
        " SELECT 'transfer_log', COUNT(*) FROM transfer_log HAVING COUNT(*)>0",
        ())

    # P-09 同版本没有处于“运行中”的其他运行
    add("P-09", "无并行运行", "阻塞",
        "SELECT run_id, run_code FROM sim_run"
        " WHERE year=? AND ver=? AND status=1 AND run_id<>?",
        (year, ver, run_id))

    # P-10 每所高中生效计划的初始名额之和 > 0（警告；停用学校/计划不参与本次运行）
    add("P-10", "计划不为零宽", "警告",
        "SELECT s.school_id FROM school s"
        "  LEFT JOIN plan p ON p.school_id=s.school_id AND p.year=? AND p.ver=? AND p.status=1"
        " WHERE s.school_type='H' AND s.status=1 GROUP BY s.school_id "
        "HAVING IFNULL(SUM(p.init_quota),0) <= 0",
        (year, ver))

    # P-11 有效考生的初中，二批至少要有一条启用子计划（警告）
    student_juniors = {r[0] for r in con.execute(
        "SELECT DISTINCT s.junior_id FROM student s"
        " JOIN school j ON j.school_id=s.junior_id AND j.status=1"
        " WHERE s.year=? AND s.ver=? AND s.status=1", (year, ver))}
    plan_juniors = {r[0] for r in con.execute(
        "SELECT DISTINCT p.junior_id FROM plan p"
        " JOIN school j ON j.school_id=p.junior_id AND j.status=1"
        " WHERE p.year=? AND p.ver=? AND p.batch=2"
        " AND p.status=1 AND p.junior_id IS NOT NULL", (year, ver))}
    p11_rows = [(j,) for j in sorted(student_juniors - plan_juniors,
                                     key=lambda x: (x is None, x or ""))]
    items.append(Item("P-11", "考生初中有对应子计划", "警告", len(p11_rows), p11_rows))

    # P-12 数据哈希一致（警告）：版本里没记哈希或哈希不一致仅提示，不阻断普通运行；
    # 旧运行重跑时由引擎/服务层按数据哈希额外严格校验。
    stored = con.execute("SELECT data_hash FROM sys_version WHERE year=? AND ver=?",
                         (year, ver)).fetchone()
    now_hash = data_hash(con, year, ver)
    if not stored or not stored[0]:
        items.append(Item("P-12", "数据哈希一致", "警告", 1, [("data_hash", "未记录，无法比对")]))
    elif stored[0] != now_hash:
        items.append(Item("P-12", "数据哈希一致", "警告", 1,
                          [("data_hash", stored[0][:12] + "…", "重算", now_hash[:12] + "…")]))
    else:
        items.append(Item("P-12", "数据哈希一致", "警告", 0, []))

    return items


def blocking(items: list[Item]) -> list[Item]:
    return [i for i in items if i.level == "阻塞" and not i.ok]


def remark(items: list[Item]) -> str:
    bad = blocking(items)
    return json.dumps({
        "precheck": "不通过",
        "blocking": [i.code for i in bad],
        "detail": [i.as_dict() for i in bad],
    }, ensure_ascii=False)


def summary(items: list[Item]) -> str:
    return " ".join(("OK" if i.ok else "NG") + ":" + i.code for i in items)


def main() -> int:
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[1]
    con = sqlite3.connect(root / "data" / "zk_sim.db")
    con.execute("PRAGMA foreign_keys = ON")
    items = run(con, year=2027, ver=1, run_id=0)
    con.close()
    for i in items:
        flag = "PASS" if i.ok else ("BLOCK" if i.level == "阻塞" else "WARN")
        print(f"[{flag:<5}] {i.code} {i.name:<12} {i.level} 命中 {i.rows} 行")
    bad = blocking(items)
    print(f"\n阻塞项 {len(bad)} 个：" + ("无" if not bad else "、".join(i.code for i in bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    import sys
    sys.exit(main())