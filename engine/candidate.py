# -*- coding: utf-8 -*-
"""候选集查询：每一轮投档，一条 SQL 捞出该轮全部候选人（对应说明书 4.4）。

按 (批次, 梯度档, 志愿序号) 查询启用考生，再按计划分组。候选条件：
  1. 志愿指向该计划对应的高中，批次与志愿序号对得上，且志愿有效
  2. 二批还要满足「考生所属初中 = 子计划的初中」
  3. 总分落在该梯度档区间内，且不低于计划控制线与最低控制线 L
  4. 本次运行里还没被录取（C1 一人一次的前置过滤）
排序键三段全序：总分降序 → 同分序号升序 → 考生编号升序（R-TF-01）。
"""
from __future__ import annotations

import pathlib
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "zk_sim.db"

SQL_CANDIDATE = """
SELECT s.student_id, s.total_score, s.tie_no
  FROM volunteer v
  JOIN student  s ON s.student_id = v.student_id
 WHERE v.batch = :batch
   AND v.vol_no = :vol_no
   AND v.valid_flag = 1
   AND v.school_id = :school_id
   AND s.status = 1
   AND (:year IS NULL OR (s.year = :year AND s.ver = :ver))
   AND s.total_score >= :lo
   AND (:hi IS NULL OR s.total_score <= :hi)
   AND s.total_score >= :ctrl_line
   AND s.total_score >= :base_l
   AND (:junior_id IS NULL OR s.junior_id = :junior_id)
   AND NOT EXISTS (SELECT 1 FROM admission a
                    WHERE a.run_id = :run_id AND a.student_id = s.student_id)
 ORDER BY s.total_score DESC, s.tie_no ASC, s.student_id ASC
"""


# 先筛选本梯度未录取考生，再按志愿主键定位唯一一条记录。
# CROSS JOIN 固定 SQLite 的外层扫描，避免每个志愿序号都遍历整批志愿。
SQL_ROUND = """
SELECT s.student_id, s.total_score, s.tie_no, v.school_id, s.junior_id
  FROM student s
 CROSS JOIN volunteer v ON v.student_id = s.student_id
 WHERE s.year = :year AND s.ver = :ver
   AND s.status = 1
   AND s.total_score >= :lo
   AND (:hi IS NULL OR s.total_score <= :hi)
   AND NOT EXISTS (SELECT 1 FROM admission a
                    WHERE a.run_id = :run_id AND a.student_id = s.student_id)
   AND v.batch = :batch AND v.vol_no = :vol_no AND v.valid_flag = 1
 ORDER BY s.total_score DESC, s.tie_no ASC, s.student_id ASC
"""


def fetch_round_candidates(con, *, run_id, year, ver, batch, grad_no, vol_no, plans_by_key,
                           base_l, base_g1, step):
    """同一轮每人至多一个志愿，分组后各计划仍保持分数与同分序号顺序。"""
    lo, hi = grad_bounds(grad_no, base_l, base_g1, step)
    rows = con.execute(SQL_ROUND, dict(run_id=run_id, year=year, ver=ver, batch=batch, vol_no=vol_no,
                                       lo=lo, hi=hi))
    grouped = {}
    for sid, score, tie, school, junior in rows:
        # 二批按初中隔离子计划，三四批只看高中和全市最低线。
        plan = plans_by_key.get((school, junior if batch == 2 else None))
        if plan is None:
            continue
        plan_id, ctrl_line = plan
        if score < ctrl_line:
            continue
        grouped.setdefault(plan_id, []).append(
            dict(student_id=sid, total_score=score, tie_no=tie))
    return grouped


def validate_params(base_l: int, base_g1: int, step: int, grad_cnt: int | None = None) -> int:
    """校验 R-GR-01/02/08 梯度参数，返回按公式计算的 K；非法时抛出带明确说明的 ValueError。"""
    if base_l is None or base_g1 is None or step is None:
        raise ValueError("PARAM_INVALID: L、G1、Δ 均必填")
    if base_l <= 0:
        raise ValueError("PARAM_INVALID: L 必须大于 0")
    if base_g1 <= base_l:
        raise ValueError("PARAM_INVALID: G1 必须大于 L")
    if step <= 0:
        raise ValueError("PARAM_INVALID: Δ 必须大于 0")
    k_calc = (base_g1 - base_l + step - 1) // step
    if grad_cnt is not None and int(grad_cnt) != k_calc:
        raise ValueError(f"PARAM_INVALID: K 必须等于 ceil((G1-L)/Δ)={k_calc}，收到 {grad_cnt}")
    return k_calc


def grad_of(score: int, base_l: int, base_g1: int, step: int) -> int | None:
    """分数落在第几梯度档：>= G1 为 1 档，此后每 step 分一档；低于 L 返回 None。

    这是 R-GR-02 的唯一实现，投档（batch）与断言（check）都从这里取，避免两处公式漂移。
    """
    if score < base_l:
        return None
    if score >= base_g1:
        return 1
    return (base_g1 - score + step - 1) // step + 1


def grad_bounds(grad_no: int, base_l: int, base_g1: int, step: int) -> tuple[int, int | None]:
    """第 grad_no 档的分数区间 [lo, hi]，hi 为 None 表示不设上限。

    grad 1: [G1, +∞)
    grad g: [G1−(g−1)Δ, G1−(g−2)Δ−1]，下限不低于 L
    """
    if grad_no < 1:
        raise ValueError(f"梯度档从 1 起，收到 {grad_no}")
    if grad_no == 1:
        return base_g1, None
    k_calc = validate_params(base_l, base_g1, step)
    if grad_no > k_calc + 1:
        raise ValueError(f"梯度档 {grad_no} 超出合法范围 1..{k_calc + 1}")
    lo = max(base_g1 - (grad_no - 1) * step, base_l)
    hi = base_g1 - (grad_no - 2) * step - 1
    return lo, hi


def fetch_candidates(
    con: sqlite3.Connection,
    *,
    run_id: int,
    batch: int,
    grad_no: int,
    vol_no: int,
    school_id: str,
    ctrl_line: int,
    base_l: int,
    base_g1: int,
    step: int,
    junior_id: str | None = None,
    year: int | None = None,
    ver: int | None = None,
) -> list[dict]:
    """取某一轮的全部候选人，已按排序键排好序。"""
    lo, hi = grad_bounds(grad_no, base_l, base_g1, step)
    rows = con.execute(
        SQL_CANDIDATE,
        dict(run_id=run_id, batch=batch, vol_no=vol_no, school_id=school_id,
             lo=lo, hi=hi, ctrl_line=ctrl_line, base_l=base_l, junior_id=junior_id,
             year=year, ver=ver),
    ).fetchall()
    return [dict(student_id=r[0], total_score=r[1], tie_no=r[2]) for r in rows]


def main() -> int:
    # ---- 1. 梯度切分自测 ----
    expect = {1: (720, None), 2: (680, 719), 3: (640, 679), 4: (600, 639)}
    for g, (lo, hi) in expect.items():
        got = grad_bounds(g, 600, 720, 40)
        assert got == (lo, hi), f"第 {g} 档区间错：{got} != {(lo, hi)}"
    print("[ok  ] 梯度切分自测通过：≥720 / 680—719 / 640—679 / 600—639")

    if not DB_PATH.exists():
        print(f"[skip] 没找到 {DB_PATH}")
        return 0

    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA foreign_keys = ON")
    try:
        # ---- 2. 拿几个真实轮次演示 ----
        cases = [
            ("三批 H1 第4梯度 志愿1", dict(batch=3, grad_no=4, vol_no=1,
                                       school_id="H1", ctrl_line=600, junior_id=None)),
            ("三批 H2 第2梯度 志愿1", dict(batch=3, grad_no=2, vol_no=1,
                                       school_id="H2", ctrl_line=600, junior_id=None)),
            ("二批 H1-C2 第1梯度 志愿1", dict(batch=2, grad_no=1, vol_no=1,
                                          school_id="H1", ctrl_line=620, junior_id="C2")),
            ("二批 H3-C1 第3梯度 志愿1", dict(batch=2, grad_no=3, vol_no=1,
                                          school_id="H3", ctrl_line=620, junior_id="C1")),
        ]
        for title, kw in cases:
            got = fetch_candidates(con, run_id=0, base_l=600, base_g1=720, step=40, **kw)
            names = " ".join(f"{c['student_id']}({c['total_score']})" for c in got) or "无"
            print(f"[ok  ] {title}: {len(got)} 人 -> {names}")

        # ---- 3. 验证排序键 ----
        got = fetch_candidates(con, run_id=0, batch=2, grad_no=2, vol_no=1,
                              school_id="H1", ctrl_line=620, base_l=600,
                              base_g1=720, step=40, junior_id="C1")
        keys = [(c["total_score"], c["tie_no"]) for c in got]
        assert keys == sorted(keys, key=lambda x: (-x[0], x[1])), "排序键不是三段全序"
        print("[ok  ] 排序键验证通过：总分降序 → 同分序号升序")
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
