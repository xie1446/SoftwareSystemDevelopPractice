# -*- coding: utf-8 -*-
"""未录取原因码判定（对应说明书 4.7 / 表37 的 N-01—N-10）。

口径按 4.7 的伪代码执行：
  N-09 前批已录取 → N-01 低于 L → 逐批逐志愿 N-04 / N-05 / N-06 / N-02 / N-07 / N-08
  → 都没命中则回退到 N-04，最后才是 N-10。
"""
from __future__ import annotations

import sqlite3

from engine.candidate import grad_of

CAT_OF_BATCH = {1: "ZZ", 2: "MB", 3: "TK", 4: "TK"}


def _params(con, year, ver):
    r = con.execute(
        "SELECT base_l, base_g1, grad_step, ctrl_b1, ctrl_b2, ctrl_b3, ctrl_b4"
        "  FROM sys_version WHERE year=? AND ver=?", (year, ver)).fetchone()
    if r is None:
        raise LookupError(f"找不到数据版本 {year}-V{ver}")
    return dict(L=r[0], G1=r[1], STEP=r[2], CTRL={1: r[3], 2: r[4], 3: r[5], 4: r[6]})


def _plan_of(con, *, year, ver, batch, school_id, junior_id):
    """把（批次, 志愿学校, 考生初中）解析成计划；二批按初中分子计划。"""
    if batch == 2:
        return con.execute(
            "SELECT p.plan_id, p.init_quota, p.ctrl_line FROM plan p"
            " JOIN school sc ON sc.school_id=p.school_id AND sc.status=1"
            " JOIN school j  ON j.school_id=p.junior_id AND j.status=1"
            " WHERE p.year=? AND p.ver=? AND p.batch=2 AND p.status=1"
            "   AND p.school_id=? AND p.junior_id=?", (year, ver, school_id, junior_id)).fetchone()
    return con.execute(
        "SELECT p.plan_id, p.init_quota, p.ctrl_line FROM plan p"
        " JOIN school sc ON sc.school_id=p.school_id AND sc.status=1"
        " WHERE p.year=? AND p.ver=? AND p.batch=? AND p.status=1"
        "   AND p.school_id=? AND p.category=? AND p.parent_id IS NULL",
        (year, ver, batch, school_id, CAT_OF_BATCH[batch])).fetchone()


def _filled_round(con, plan_id, run_id):
    """该计划“余额归零”的那一轮在哪个（批次, 梯度, 志愿）：用来区分 N-07 与 N-08。"""
    r = con.execute(
        "SELECT batch, grad_no, vol_no FROM bid_log"
        " WHERE run_id=? AND plan_id=? AND quota_after=0"
        " ORDER BY log_id LIMIT 1", (run_id, plan_id)).fetchone()
    return tuple(r) if r else None


def judge(con: sqlite3.Connection, run_id: int, student_id: str) -> str:
    """返回该考生的原因码：已录取给 N-09，未录取给 N-01—N-08 / N-10。"""
    old_factory = con.row_factory
    con.row_factory = sqlite3.Row
    try:
        if con.execute("SELECT 1 FROM admission WHERE run_id=? AND student_id=?",
                       (run_id, student_id)).fetchone():
            return "N-09"

        run = con.execute("SELECT year, ver FROM sim_run WHERE run_id=?", (run_id,)).fetchone()
        stu = con.execute(
            "SELECT junior_id, total_score FROM student WHERE student_id=? AND status=1"
            " AND (year,ver)=(SELECT year,ver FROM sim_run WHERE run_id=?)",
            (student_id, run_id)).fetchone()
        if run is None or stu is None:
            raise LookupError(f"运行 {run_id} 或有效考生 {student_id} 不存在")
        year, ver = run["year"], run["ver"]
        p = _params(con, year, ver)
        if stu["total_score"] < p["L"]:
            return "N-01"

        fallback = None
        for batch in (1, 2, 3, 4):
            vols = con.execute(
                "SELECT vol_no, school_id FROM volunteer"
                " WHERE student_id=? AND batch=? AND valid_flag=1 ORDER BY vol_no",
                (student_id, batch)).fetchall()
            if not vols:
                fallback = fallback or "N-04"
                continue
            my_grad = grad_of(stu["total_score"], p["L"], p["G1"], p["STEP"])
            for v in vols:
                pl = _plan_of(con, year=year, ver=ver, batch=batch,
                              school_id=v["school_id"], junior_id=stu["junior_id"])
                if pl is None:
                    return "N-05" if batch == 2 else "N-06"
                if batch == 1:
                    q = con.execute(
                        "SELECT qual_status FROM zz_qualification WHERE student_id=? AND school_id=?",
                        (student_id, v["school_id"])).fetchone()
                    if not q or q["qual_status"] != 1:
                        return "N-03"
                # R-PL-07 / R-GR-05：一二批按计划控制线（未设置取 L），三四批仅按 L。
                if batch in (1, 2):
                    eff_ctrl = max(p["L"], pl["ctrl_line"] if pl["ctrl_line"] is not None else p["L"])
                else:
                    eff_ctrl = p["L"]
                if stu["total_score"] < eff_ctrl:
                    return "N-02"
                filled = _filled_round(con, pl["plan_id"], run_id)
                if filled and filled < (batch, my_grad, v["vol_no"]):
                    return "N-07"
                return "N-08"
        return fallback or "N-10"
    finally:
        con.row_factory = old_factory


def explain(con, run_id):
    """给所有人算一遍：{student_id: 原因码}，供导出和对账用。"""
    ids = [r[0] for r in con.execute(
        "SELECT student_id FROM student WHERE status=1"
        " AND (year,ver)=(SELECT year,ver FROM sim_run WHERE run_id=?) ORDER BY student_id", (run_id,))]
    return {sid: judge(con, run_id, sid) for sid in ids}


# ---------------------------------------------------------------- 批量判定（同一套规则）
def _plan_ctx(ctx, batch, school_id, junior_id):
    """与 _plan_of 同口径：从预载的 plan 字典里解析计划 → (plan_id, ctrl_line)。"""
    if batch == 2:
        return ctx["plans2"].get((school_id, junior_id))
    return ctx["plans"].get((batch, school_id, CAT_OF_BATCH[batch]))


def _judge_ctx(ctx, student_id) -> str:
    """judge() 的内存上下文版本：判定顺序与返回码与 judge 完全一致。"""
    if student_id in ctx["admitted"]:
        return "N-09"
    stu = ctx["students"].get(student_id)
    if stu is None:
        raise LookupError(f"考生 {student_id} 不存在")
    junior_id, score = stu
    p = ctx["params"]
    if score < p["L"]:
        return "N-01"

    fallback = None
    my_grad = grad_of(score, p["L"], p["G1"], p["STEP"])
    stu_vols = ctx["vols"].get(student_id)
    for batch in (1, 2, 3, 4):
        vols = stu_vols.get(batch) if stu_vols else None
        if not vols:
            fallback = fallback or "N-04"
            continue
        for vol_no, school_id in vols:
            pl = _plan_ctx(ctx, batch, school_id, junior_id)
            if pl is None:
                return "N-05" if batch == 2 else "N-06"
            if batch == 1 and (student_id, school_id) not in ctx["zz"]:
                return "N-03"
            plan_ctrl = pl[1] if pl[1] is not None else p["L"]
            eff_ctrl = max(p["L"], plan_ctrl) if batch in (1, 2) else p["L"]
            if score < eff_ctrl:
                return "N-02"
            filled = ctx["filled"].get(pl[0])
            if filled and filled < (batch, my_grad, vol_no):
                return "N-07"
            return "N-08"
    return fallback or "N-10"


def judge_many(con, run_id: int, student_ids) -> dict:
    """批量判定原因码：{student_id: code}。

    大库统计（15 万考生、3.5 万未录取）时，逐个调用 judge() 的瓶颈在 _filled_round：
    它按 (run_id, plan_id) 查 bid_log 却只能走到 (run_id) 前缀索引，每次扫全轮日志。
    这里一次预载：录取集合、各计划首次满额的 (batch, grad, vol)、计划字典、自招资格、
    学生与有效志愿，再走与 judge() 相同的判定顺序，结果与逐个 judge() 逐人一致。
    """
    ids = list(student_ids)
    if not ids:
        return {}
    old_factory = con.row_factory
    con.row_factory = None          # 批量取数用元组，省掉 20 多万次 Row 包装
    try:
        run = con.execute("SELECT year, ver FROM sim_run WHERE run_id=?", (run_id,)).fetchone()
        if run is None:
            raise LookupError(f"运行 {run_id} 不存在")
        year, ver = run[0], run[1]
        admitted = set()
        for (sid,) in con.execute("SELECT student_id FROM admission WHERE run_id=?", (run_id,)):
            admitted.add(sid)
        filled = {}
        for plan_id, batch, grad_no, vol_no in con.execute(
                "SELECT b.plan_id, b.batch, b.grad_no, b.vol_no"
                "  FROM bid_log b"
                "  JOIN (SELECT plan_id, MIN(log_id) AS m FROM bid_log"
                "         WHERE run_id=? AND quota_after=0 GROUP BY plan_id) x"
                "    ON b.log_id=x.m", (run_id,)):
            filled[plan_id] = (batch, grad_no, vol_no)
        plans2 = {}
        plans = {}
        for plan_id, batch, school_id, category, junior_id, ctrl_line, parent_id in con.execute(
                "SELECT p.plan_id, p.batch, p.school_id, p.category, p.junior_id,"
                "       p.ctrl_line, p.parent_id"
                "  FROM plan p"
                "  JOIN school sc ON sc.school_id=p.school_id AND sc.status=1"
                "  LEFT JOIN school j ON j.school_id=p.junior_id"
                " WHERE p.year=? AND p.ver=? AND p.status=1"
                "   AND (p.junior_id IS NULL OR j.status=1)"
                " ORDER BY p.plan_id", (year, ver)):
            if batch == 2:
                key = (school_id, junior_id)
                if key not in plans2:
                    plans2[key] = (plan_id, ctrl_line)
            elif parent_id is None:
                key = (batch, school_id, category)
                if key not in plans:
                    plans[key] = (plan_id, ctrl_line)
        zz = set()
        for sid, school_id in con.execute(
                "SELECT student_id, school_id FROM zz_qualification WHERE qual_status=1"):
            zz.add((sid, school_id))

        students = {}
        vols_map = {}
        pending = [sid for sid in ids if sid not in admitted]
        for i in range(0, len(pending), 500):
            chunk = pending[i:i + 500]
            marks = ",".join("?" * len(chunk))
            for sid, junior_id, score, sy, sv in con.execute(
                    "SELECT student_id, junior_id, total_score, year, ver FROM student"
                    f" WHERE status=1 AND student_id IN ({marks})", chunk):
                # 先按考号主键查这一页，避免每批都扫描整版考生。
                if (sy, sv) == (year, ver):
                    students[sid] = (junior_id, score)
            last_sid = None
            bmap = None
            last_batch = None
            lst = None
            for sid, batch, vol_no, school_id in con.execute(
                    f"SELECT student_id, batch, vol_no, school_id FROM volunteer"
                    f" WHERE valid_flag=1 AND student_id IN ({marks})"
                    f" ORDER BY student_id, batch, vol_no", chunk):
                if sid != last_sid:
                    bmap = {}
                    vols_map[sid] = bmap
                    last_sid = sid
                    last_batch = None
                if batch != last_batch:
                    lst = []
                    bmap[batch] = lst
                    last_batch = batch
                lst.append((vol_no, school_id))
    finally:
        con.row_factory = old_factory
    ctx = {
        "params": _params(con, year, ver),
        "admitted": admitted,
        "students": students,
        "vols": vols_map,
        "zz": zz,
        "filled": filled,
        "plans2": plans2,
        "plans": plans,
    }
    return {sid: _judge_ctx(ctx, sid) for sid in ids}