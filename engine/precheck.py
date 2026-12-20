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
    ("school", "SELECT school_id, school_name, school_type, district, recv_batch, zz_flag, total_quota, status FROM school ORDER BY school_id", ()),
    ("student", "SELECT student_id, name, junior_id, total_score, tie_no, status FROM student WHERE year=? AND ver=? ORDER BY student_id", None),
    ("volunteer", "SELECT v.student_id, v.batch, v.vol_no, v.school_id, v.valid_flag, v.invalid_reason"
                   " FROM volunteer v WHERE v.student_id IN (SELECT student_id FROM student WHERE year=? AND ver=?)"
                   " ORDER BY v.student_id, v.batch, v.vol_no", None),
    ("plan", "SELECT plan_id, school_id, batch, category, junior_id, init_quota, ctrl_line, status"
             " FROM plan WHERE year=? AND ver=? ORDER BY plan_id", None),
    ("zz_qualification", "SELECT z.student_id, z.school_id, z.qual_status, z.rank_no FROM zz_qualification z"
                         " WHERE z.student_id IN (SELECT student_id FROM student WHERE year=? AND ver=?)"
                         " ORDER BY z.student_id, z.school_id", None),
)


def data_hash(con, year, ver) -> str:
    """把五张业务表按固定顺序拼成一行一行的文本，算 SHA-256。"""
    h = hashlib.sha256()
    for name, sql, fixed_params in HASH_SQL:
        h.update(name.encode())
        params = fixed_params if fixed_params is not None else (year, ver)
        for row in con.execute(sql, params):
            h.update(("|".join("" if v is None else str(v) for v in row)).encode())
            h.update(b"\n")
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
        plans_by_school: dict[str, list[sqlite3.Row]] = {}
        for p in con.execute(
                "SELECT plan_id, school_id, batch, category, junior_id, init_quota, ctrl_line, status"
                " FROM plan WHERE year=? AND ver=? ORDER BY plan_id", (year, ver)).fetchall():
            plans_by_school.setdefault(p["school_id"], []).append(p)

        errors: list[tuple] = []
        for sch in schools:
            sid = sch["school_id"]
            recv = sch["recv_batch"]
            zz = sch["zz_flag"]
            total = sch["total_quota"]
            plans = plans_by_school.get(sid, [])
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
            # 关系校验对所有库生效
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
                if b == 2 and jr and con.execute(
                        "SELECT 1 FROM school WHERE school_id=? AND school_type='J'", (jr,)).fetchone() is None:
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
            if recv == 4:
                if any(p["batch"] != 4 or p["category"] != "TK" for p in active):
                    errors.append((sid, "第四批高中只能设置第四批统招 TK 计划"))
                elif total is not None and sum(p["init_quota"] for p in active) != total:
                    errors.append((sid, "第四批统招计划合计不等于总计划"))
                continue

            # 第三批高中：是否为完整结构化数据
            batches_present = {p["batch"] for p in active}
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
            b1 = [p for p in active if p["batch"] == 1]
            b2 = [p for p in active if p["batch"] == 2]
            b3 = [p for p in active if p["batch"] == 3]
            b4 = [p for p in active if p["batch"] == 4]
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
        return errors
    finally:
        con.row_factory = old


def _relation_errors(con, year, ver) -> list[tuple]:
    """只取学校批次—计划关系类错误，供 P-04 复用。"""
    out = []
    for row in plan_structure_errors(con, year, ver):
        msg = str(row[1]) if len(row) > 1 else ""
        if any(k in msg for k in ("第四批", "第一批", "第二批计划只能", "第三批计划只能", "zz_flag", "recv_batch")):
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
    p02_rows = _rows(con,
        "SELECT s.school_id, s.total_quota, IFNULL(SUM(p.init_quota),0) AS q"
        "  FROM school s"
        "  LEFT JOIN plan p ON p.school_id=s.school_id AND p.year=? AND p.ver=? AND p.status=1"
        " WHERE s.school_type='H'"
        " GROUP BY s.school_id, s.total_quota "
        "HAVING IFNULL(SUM(p.init_quota),0) <> IFNULL(s.total_quota, -1)", (year, ver))
    p02_rows = [tuple(r) for r in p02_rows]
    p02_rows.extend((sid, issue) for sid, issue in plan_structure_errors(con, year, ver))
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
    p04_rows = _rows(con,
        "SELECT school_id, recv_batch FROM school"
        " WHERE school_type='H' AND (recv_batch IS NULL OR recv_batch NOT IN (3,4))", ())
    p04_rows = [tuple(r) for r in p04_rows]
    p04_rows.extend(_relation_errors(con, year, ver))
    items.append(Item("P-04", "统招接收批次与计划关系合法", "阻塞", len(p04_rows), p04_rows))

    # P-05 志愿序号从 1 起连续且不超过批次上限
    # 志愿本身没有版本字段，通过考生限定预检范围。
    add("P-05", "志愿序号连续", "阻塞",
        "SELECT v.student_id, v.batch, COUNT(*) AS n, MAX(v.vol_no) AS m"
        " FROM volunteer v JOIN student s ON s.student_id=v.student_id"
        " WHERE s.year=? AND s.ver=? GROUP BY v.student_id, v.batch"
        " HAVING n <> m OR MIN(v.vol_no) <> 1 OR m > CASE v.batch"
        " WHEN 1 THEN ? WHEN 2 THEN ? WHEN 3 THEN ? WHEN 4 THEN ? END",
        (year, ver, *[BATCH_CAP[b] for b in range(1, 5)]))

    # P-06 同分序号在同分内唯一
    add("P-06", "同分序号唯一", "阻塞",
        "SELECT year, ver, total_score, tie_no, COUNT(*) AS n FROM student"
        " WHERE year=? AND ver=? GROUP BY year, ver, total_score, tie_no HAVING n > 1",
        (year, ver))

    # P-07 自招校内考核排名唯一
    add("P-07", "自招排名唯一", "阻塞",
        "SELECT z.school_id, z.rank_no, COUNT(*) AS n FROM zz_qualification z"
        " JOIN student s ON s.student_id=z.student_id WHERE s.year=? AND s.ver=?"
        " GROUP BY z.school_id, z.rank_no HAVING n > 1",
        (year, ver))

    # P-08 余额表里不能留有历史明细
    add("P-08", "计划余额未被占用", "阻塞",
        "SELECT 'admission' AS src, COUNT(*) AS n FROM admission HAVING COUNT(*)>0"
        " UNION ALL"
        " SELECT 'transfer_log', COUNT(*) FROM transfer_log HAVING COUNT(*)>0",
        ())

    # P-09 同版本没有处于“运行中”的其他运行
    add("P-09", "无并行运行", "阻塞",
        "SELECT run_id, run_code FROM sim_run"
        " WHERE year=? AND ver=? AND status=1 AND run_id<>?",
        (year, ver, run_id))

    # P-10 每所高中的计划初始名额之和 > 0（警告）
    add("P-10", "计划不为零宽", "警告",
        "SELECT s.school_id FROM school s"
        "  LEFT JOIN plan p ON p.school_id=s.school_id AND p.year=? AND p.ver=?"
        " WHERE s.school_type='H' GROUP BY s.school_id "
        "HAVING IFNULL(SUM(p.init_quota),0) <= 0",
        (year, ver))

    # P-11 有考生的初中，二批至少要有一条子计划（警告）
    add("P-11", "考生初中有对应子计划", "警告",
        "SELECT DISTINCT s.junior_id FROM student s"
        " WHERE s.year=? AND s.ver=? AND NOT EXISTS ("
        "   SELECT 1 FROM plan p WHERE p.batch=2 AND p.junior_id=s.junior_id"
        "     AND p.year=s.year AND p.ver=s.ver AND p.status=1)",
        (year, ver))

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
    import sys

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