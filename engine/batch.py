# -*- coding: utf-8 -*-
"""投档主循环（对应说明书 4.3—4.7）：一批 -> 二批 -> 结转 -> 三批 -> 四批。

每一轮 =（批次, 梯度档, 志愿序号, 计划）。轮内按候选集顺序逐个试投：
余额 > 0 则录一人、写 admission、余额减一；余额为 0 记 N-06 并跳过该人。
"""
from __future__ import annotations

import json
import logging
import pathlib
import sqlite3
import sys

try:                       # GBK 控制台下特殊字符不应让程序崩掉
    sys.stdout.reconfigure(errors="replace")
except (AttributeError, OSError, ValueError):  # 已重定向或老版本解释器时忽略
    pass

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine import check as check_mod                 # noqa: E402
from engine import precheck, reason                   # noqa: E402
from engine.candidate import fetch_school_candidates, grad_of, validate_params  # noqa: E402
from engine.quota import QuotaBook                        # noqa: E402
from engine.transfer import run_transfer                  # noqa: E402

DB_PATH = ROOT / "data" / "zk_sim.db"
BATCH_CAP = {1: 1, 2: 3, 3: 6, 4: 6}

ZZ_SQL = """
SELECT s.student_id, s.total_score, s.tie_no
  FROM zz_qualification z
  JOIN student  s ON s.student_id = z.student_id
  JOIN volunteer v ON v.student_id = s.student_id AND v.batch = 1 AND v.vol_no = 1
 WHERE z.school_id = :school_id
   AND s.year = :year AND s.ver = :ver
   AND s.status = 1
   AND z.qual_status = 1
   AND v.valid_flag = 1
   AND v.school_id = :school_id
   AND s.total_score >= :floor_line
 ORDER BY z.rank_no ASC
"""


def load_params(con, year, ver):
    r = con.execute(
        "SELECT base_l, base_g1, grad_step, grad_cnt, ctrl_b1, ctrl_b2, ctrl_b3, ctrl_b4"
        "  FROM sys_version WHERE year=? AND ver=?", (year, ver)).fetchone()
    if r is None:
        raise LookupError(f"找不到数据版本 {year}-V{ver}")
    validate_params(r[0], r[1], r[2], r[3])
    # ctrl_b1..b4 仅作为历史兼容字段保留在参数快照中，引擎不再用它们抬高计划门槛。
    return dict(L=r[0], G1=r[1], STEP=r[2], K=r[3],
                CTRL={1: r[4], 2: r[5], 3: r[6], 4: r[7]})


def effective_ctrl(batch: int, plan_ctrl_line, base_l: int) -> int:
    """R-PL-07 / R-GR-05：一批、二批以计划控制线为门槛（未设置取 L）；三、四批仅以 L 为门槛。"""
    if batch in (1, 2):
        line = base_l if plan_ctrl_line is None else plan_ctrl_line
        return max(base_l, line)
    return base_l


def _emit(progress, **payload):
    if progress is not None:
        progress(payload)


def load_plans(con, year, ver):
    """本次运行有效计划：plan.status=1 且所属高中与（二批）初中均为启用状态。"""
    cols = ("plan_id", "school_id", "batch", "category", "junior_id", "init_quota", "ctrl_line")
    return [dict(zip(cols, row)) for row in con.execute(
        "SELECT p.plan_id, p.school_id, p.batch, p.category, p.junior_id, p.init_quota, p.ctrl_line"
        " FROM plan p"
        " JOIN school s ON s.school_id=p.school_id AND s.status=1 AND s.school_type='H'"
        " LEFT JOIN school j ON j.school_id=p.junior_id"
        " WHERE p.year=? AND p.ver=? AND p.status=1"
        "   AND (p.junior_id IS NULL OR j.status=1)"
        " ORDER BY p.plan_id",
        (year, ver))]


def _admit(con, run_id, plan, cand, batch, grad_no, vol_no, seq_no):
    con.execute(
        "INSERT INTO admission (run_id, student_id, plan_id, batch, grad_no, vol_no,"
        " seq_no, total_score, tie_no) VALUES (?,?,?,?,?,?,?,?,?)",
        (run_id, cand["student_id"], plan["plan_id"], batch, grad_no, vol_no,
         seq_no, cand["total_score"], cand["tie_no"]))


def _log(con, run_id, batch, grad_no, vol_no, plan_id, student_id,
         action, reason, before, after, seq_no=None):
    con.execute(
        "INSERT INTO bid_log (run_id, batch, grad_no, vol_no, plan_id, student_id,"
        " action, reason_code, quota_before, quota_after, seq_no)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (run_id, batch, grad_no, vol_no, plan_id, student_id,
         action, reason, before, after, seq_no))


def new_run(con, *, year, ver, run_code, oper="阶段二推演", mode=1, rerun_of=None,
            param_json=None, scope=0):
    """按 4.1 建一条 status=0 的运行（不执行）。参数快照默认取自 sys_version 当前值。

    scope：0 完整运行；1—4 只跑指定批次（对应 4.1 伪代码的“运行范围”）。
    默认 0，与阶段二行为一致；单批范围仅影响本次执行哪些批，不改规则。
    """
    if scope not in (0, 1, 2, 3, 4):
        raise ValueError(f"运行范围只能是 0—4，收到 {scope}")
    params = param_json or json.dumps(load_params(con, year, ver), ensure_ascii=False)
    cur = con.execute(
        "INSERT INTO sim_run (run_code, year, ver, scope_batch, param_json, mode, rerun_of,"
        " status, oper) VALUES (?,?,?,?,?,?,?,0,?)",
        (run_code, year, ver, scope, params, mode, rerun_of, oper))
    return cur.lastrowid


def _completed_batches_from_run(scope: int, param_json: str | None) -> list[int]:
    """解析一次运行已覆盖的批次列表。"""
    if param_json:
        try:
            obj = json.loads(param_json)
            if isinstance(obj, dict) and isinstance(obj.get("completed_batches"), list):
                vals = [int(x) for x in obj["completed_batches"] if x in (1, 2, 3, 4)]
                if vals:
                    return sorted(set(vals))
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            logging.getLogger("engine.batch").warning(
                "历史运行 param_json 解析失败，按无已完成批次处理：%s", exc)
    if scope == 0:
        return [1, 2, 3, 4]
    if scope in (1, 2, 3, 4):
        return [scope]
    return []


def _run_scope_loop(con, run_id, *, year, ver, p, plans, by_batch, book, seq_map, scope, progress=None):
    """按指定 scope（0 完整；1-4 单批）推进投档与结转，返回 (本步轮次, 本步新增录取, 本步结转列表)。"""
    L, G1, STEP = p["L"], p["G1"], p["STEP"]
    bands = p["K"] + 1
    rounds = 0
    admitted = 0

    def _round_progress(batch, grad_no, vol_no, plan_id, action=None,
                        student_id=None, quota_before=None, quota_after=None, stage="round"):
        _emit(progress, stage=stage, batch=batch, grad_no=grad_no, vol_no=vol_no,
              plan_id=plan_id, action=action, student_id=student_id,
              quota_before=quota_before, quota_after=quota_after,
              admitted=admitted, rounds=rounds)

    # ---------------- 第一批：自主招生，按校内考核排名取人 ----------------
    # 门槛 = max(L, 计划控制线)；不再使用通用批次控制线 CTRL[1..4] 隐式抬高门槛。
    if scope in (0, 1):
        _emit(progress, stage="batch_start", batch=1, grad_no=0, vol_no=0,
              plan_id=None, admitted=admitted, rounds=rounds)
        for pl in by_batch[1]:
            floor_line = effective_ctrl(1, pl["ctrl_line"], L)
            rows = con.execute(ZZ_SQL, dict(school_id=pl["school_id"],
                                            floor_line=floor_line,
                                            year=year, ver=ver)).fetchall()
            cands = [dict(student_id=r[0], total_score=r[1], tie_no=r[2]) for r in rows]
            if not cands:
                continue
            rounds += 1
            for c in cands:
                before = book.remain(pl["plan_id"])
                g = grad_of(c["total_score"], L, G1, STEP)
                if not book.take(pl["plan_id"]):
                    after = book.remain(pl["plan_id"])
                    _log(con, run_id, 1, g, 1, pl["plan_id"], c["student_id"],
                         "REJECT", "N-08", before, after)
                    _round_progress(1, g, 1, pl["plan_id"], "REJECT", c["student_id"],
                                    before, after)
                    continue
                seq_map[pl["plan_id"]] = seq_map.get(pl["plan_id"], 0) + 1
                n = seq_map[pl["plan_id"]]
                after = book.remain(pl["plan_id"])
                _admit(con, run_id, pl, c, 1, g, 1, n)
                _log(con, run_id, 1, g, 1, pl["plan_id"], c["student_id"],
                     "ADMIT", None, before, after, n)
                admitted += 1
                _round_progress(1, g, 1, pl["plan_id"], "ADMIT", c["student_id"],
                                before, after)
        _emit(progress, stage="batch_end", batch=1, grad_no=0, vol_no=0,
              plan_id=None, admitted=admitted, rounds=rounds)

    # ---------------- 第二、三、四批：梯度 -> 志愿 -> 计划 ----------------
    def run_batches(batches):
        nonlocal rounds, admitted
        for b in batches:
            _emit(progress, stage="batch_start", batch=b, grad_no=0, vol_no=0,
                  plan_id=None, admitted=admitted, rounds=rounds)
            school_plans: dict[str, list[dict]] = {}
            for pl in by_batch[b]:
                school_plans.setdefault(pl["school_id"], []).append(pl)
            for g in range(1, bands + 1):
                for k in range(1, BATCH_CAP[b] + 1):
                    cands_by_plan: dict[int, list[dict]] = {}
                    for school_id, splans in school_plans.items():
                        raw = fetch_school_candidates(
                            con, run_id=run_id, year=year, ver=ver, batch=b,
                            grad_no=g, vol_no=k, school_id=school_id,
                            base_l=L, base_g1=G1, step=STEP)
                        if not raw:
                            continue
                        if b == 2:
                            jr_map = {pl["junior_id"]: pl for pl in splans}
                            for c in raw:
                                pl = jr_map.get(c["junior_id"])
                                if pl is None:
                                    continue
                                if c["total_score"] < effective_ctrl(2, pl["ctrl_line"], L):
                                    continue
                                cands_by_plan.setdefault(pl["plan_id"], []).append(c)
                        else:
                            pid = splans[0]["plan_id"]
                            cands_by_plan.setdefault(pid, raw)
                    for pl in by_batch[b]:
                        cands = cands_by_plan.get(pl["plan_id"])
                        if not cands:
                            continue
                        if book.remain(pl["plan_id"]) <= 0:
                            # 进轮时余额已是 0：名额在更低志愿序号的轮次就被用光（N-07，不计轮次）
                            for c in cands:
                                _log(con, run_id, b, g, k, pl["plan_id"], c["student_id"],
                                     "REJECT", "N-07", 0, 0)
                            _round_progress(b, g, k, pl["plan_id"], "REJECT", cands[-1]["student_id"],
                                            0, 0)
                            continue
                        rounds += 1
                        for c in cands:
                            before = book.remain(pl["plan_id"])
                            if not book.take(pl["plan_id"]):
                                # 本轮前面的候选已把余额用光：同轮次排序靠后（N-08）
                                after = book.remain(pl["plan_id"])
                                _log(con, run_id, b, g, k, pl["plan_id"], c["student_id"],
                                     "REJECT", "N-08", before, after)
                                _round_progress(b, g, k, pl["plan_id"], "REJECT",
                                                c["student_id"], before, after)
                                continue
                            seq_map[pl["plan_id"]] = seq_map.get(pl["plan_id"], 0) + 1
                            n = seq_map[pl["plan_id"]]
                            after = book.remain(pl["plan_id"])
                            _admit(con, run_id, pl, c, b, g, k, n)
                            _log(con, run_id, b, g, k, pl["plan_id"], c["student_id"],
                                 "ADMIT", None, before, after, n)
                            admitted += 1
                            _round_progress(b, g, k, pl["plan_id"], "ADMIT",
                                            c["student_id"], before, after)
            _emit(progress, stage="batch_end", batch=b, grad_no=0, vol_no=0,
                  plan_id=None, admitted=admitted, rounds=rounds)

    # 4.1 的范围分支：0 完整；1 一批；2 二批+结转；3 结转(幂等)+三批；4 四批
    if scope in (0, 2):
        run_batches([2])
    transfers = []
    if scope in (0, 2, 3):
        transfers = run_transfer(con, run_id, book, plans)   # 批二结束、批三开始前，只转一次
        _emit(progress, stage="transfer_done", batch=2, grad_no=0, vol_no=0,
              plan_id=None, admitted=admitted, rounds=rounds,
              transfer_cnt=len(transfers))
    if scope == 0:
        run_batches([3, 4])
    elif scope == 3:
        run_batches([3])
    elif scope == 4:
        run_batches([4])

    return rounds, admitted, transfers


def execute(con, run_id, progress=None, prestarted=False):
    """按 4.1 执行一条已建好的运行：断言 status=0（或已预提交为运行中的 status=1）→ 预检 → 按范围跑批 → 结转 → 守恒 → 汇总。"""
    row = con.execute(
        "SELECT status, year, ver, IFNULL(scope_batch, 0), param_json FROM sim_run WHERE run_id=?",
        (run_id,)).fetchone()
    if row is None:
        raise LookupError(f"找不到运行 {run_id}")
    if prestarted:
        if row[0] != 1:
            raise RuntimeError("该运行状态不是运行中，不得以预启动方式执行")
    elif row[0] != 0:
        raise RuntimeError("该运行已执行，不得重复执行")
    year, ver, scope, param_json = row[1], row[2], row[3], row[4]
    completed_batches = _completed_batches_from_run(scope, param_json)

    if not prestarted:
        con.execute("UPDATE sim_run SET status=1, started_at=datetime('now','localtime')"
                    " WHERE run_id=?", (run_id,))
    _emit(progress, stage="precheck", batch=0, grad_no=0, vol_no=0,
          plan_id=None, admitted=0, rounds=0)

    # 4.2 运行预检：12 项，任一阻塞项命中就中止，不产生任何录取数据
    items = precheck.run(con, year=year, ver=ver, run_id=run_id)
    bad = precheck.blocking(items)
    if bad:
        con.execute("UPDATE sim_run SET status=3, remark=?,"
                    " finished_at=datetime('now','localtime') WHERE run_id=?",
                    (precheck.remark(items), run_id))
        _emit(progress, stage="precheck_failed", batch=0, grad_no=0, vol_no=0,
              plan_id=None, admitted=0, rounds=0)
        return dict(run_id=run_id, ok=False, rounds=0, admitted=0, transfers=[], totals={},
                    precheck=[i.as_dict() for i in items], checks=[])

    p = load_params(con, year, ver)
    plans = load_plans(con, year, ver)
    by_batch = {b: [x for x in plans if x["batch"] == b] for b in (1, 2, 3, 4)}

    book = QuotaBook()
    for pl in plans:
        book.add_plan(pl["plan_id"], pl["init_quota"])
    seq_map = {}

    if scope != 0 and len(completed_batches) > 1:
        # 重跑由分批续跑产生的历史运行：按原覆盖批次顺序完整重演
        rounds, admitted, transfers = 0, 0, []
        for b in completed_batches:
            r_b, a_b, t_b = _run_scope_loop(
                con, run_id, year=year, ver=ver, p=p, plans=plans, by_batch=by_batch,
                book=book, seq_map=seq_map, scope=b, progress=progress,
            )
            rounds += r_b
            admitted += a_b
            transfers.extend(t_b)
    else:
        rounds, admitted, transfers = _run_scope_loop(
            con, run_id, year=year, ver=ver, p=p, plans=plans, by_batch=by_batch,
            book=book, seq_map=seq_map, scope=scope, progress=progress,
        )

    # 4.1 收尾：守恒不成立就回滚本次运行的录取/日志/流水，并把运行标成失败
    results = check_mod.verify(con, run_id)
    failed = [r for r in results if not r.ok]
    if failed:
        for t in ("admission", "bid_log", "transfer_log"):
            con.execute(f"DELETE FROM {t} WHERE run_id=?", (run_id,))
        con.execute(
            "UPDATE sim_run SET status=3, remark=?,"
            " finished_at=datetime('now','localtime') WHERE run_id=?",
            ("断言失败：" + "、".join(r.code for r in failed) + "（已回滚本次运行的明细）", run_id))
        _emit(progress, stage="checks_failed", batch=0, grad_no=0, vol_no=0,
              plan_id=None, admitted=0, rounds=rounds)
        return dict(run_id=run_id, ok=False, rounds=rounds, admitted=0, transfers=[],
                    totals=book.totals(), precheck=[i.as_dict() for i in items],
                    checks=[dict(code=r.code, title=r.title, ok=r.ok, detail=r.detail)
                            for r in results])

    con.execute("UPDATE sim_run SET status=2, remark=?,"
                " finished_at=datetime('now','localtime') WHERE run_id=?",
                (precheck.summary(items), run_id))
    _emit(progress, stage="finished", batch=4, grad_no=0, vol_no=0,
          plan_id=None, admitted=admitted, rounds=rounds,
          totals=book.totals())
    return dict(run_id=run_id, ok=True, rounds=rounds, admitted=admitted,
                transfers=transfers, totals=book.totals(),
                completed_batches=completed_batches,
                precheck=[i.as_dict() for i in items],
                checks=[dict(code=r.code, title=r.title, ok=r.ok, detail=r.detail)
                        for r in results])


def continue_param_snapshot(con, *, year, ver, prev_run_id, scope):
    """构造续跑运行的参数快照（供服务层在保存输入快照前预建运行占位行使用）。"""
    if scope not in (2, 3, 4):
        raise RuntimeError(f"续跑目标批次只能是 2、3、4，收到 {scope}")
    prev = con.execute(
        "SELECT IFNULL(scope_batch, 0), param_json, year, ver, status FROM sim_run WHERE run_id=?",
        (prev_run_id,)).fetchone()
    if prev is None:
        raise LookupError(f"找不到前序运行 {prev_run_id}")
    if prev[4] != 2:
        raise RuntimeError(f"前序运行 R{prev_run_id} 未完成，不能续跑")
    if (prev[2], prev[3]) != (year, ver):
        raise RuntimeError(f"前序运行版本 {prev[2]}-V{prev[3]} 与当前版本 {year}-V{ver} 不一致")
    prev_batches = _completed_batches_from_run(prev[0], prev[1])
    if not prev_batches or max(prev_batches) != scope - 1:
        nxt = max(prev_batches) + 1 if prev_batches else 1
        raise RuntimeError(
            f"批次衔接不合法：前序已完成批次 {prev_batches}，下一步只能衔接第 {nxt} 批，"
            f"不能直接跑第 {scope} 批")
    param_obj = load_params(con, year, ver)
    param_obj["continue_from"] = prev_run_id
    param_obj["completed_batches"] = prev_batches + [scope]
    return json.dumps(param_obj, ensure_ascii=False)


def continue_run(con, *, year, ver, run_code, scope, prev_run_id,
                 prev_con=None, oper="分批续跑", progress=None,
                 prestarted_run_id=None):
    """基于前序分批运行继续执行下一批（1 -> 2+结转 -> 3 -> 4）。

    从 prev_con（默认为 con）继承 prev_run_id 的录取明细、结转流水与投档日志，
    在清空当前明细表并通过 12 项预检后，恢复名额账本并无缝衔接执行 scope 批。

    prestarted_run_id（可选）：服务层已提前提交 status=1 的占位运行并保存了与该
    run_id 绑定的输入快照，此时复用该运行行而不是另建新行。
    """
    if scope not in (2, 3, 4):
        raise ValueError(f"续跑目标批次只能是 2、3、4，收到 {scope}")
    src = prev_con or con
    prev = src.execute(
        "SELECT year, ver, IFNULL(scope_batch, 0), status, param_json"
        "  FROM sim_run WHERE run_id=?", (prev_run_id,)).fetchone()
    if prev is None:
        raise LookupError(f"找不到前序运行 {prev_run_id}")
    p_year, p_ver, p_scope, p_status, p_param = prev
    if p_status != 2:
        raise RuntimeError(f"前序运行 R{prev_run_id} 未完成，不能续跑")
    if (p_year, p_ver) != (year, ver):
        raise RuntimeError(f"前序运行版本 {p_year}-V{p_ver} 与当前版本 {year}-V{ver} 不一致")

    prev_batches = _completed_batches_from_run(p_scope, p_param)
    if not prev_batches or max(prev_batches) != scope - 1:
        raise RuntimeError(
            f"批次衔接不合法：前序已完成批次 {prev_batches}，下一步只能衔接第 {max(prev_batches) + 1 if prev_batches else 1} 批，不能直接跑第 {scope} 批"
        )

    # 先从前序运行读取明细（清主库明细前完成拷贝，避免丢失）
    prev_admissions = src.execute(
        "SELECT student_id, plan_id, batch, grad_no, vol_no, seq_no, total_score, tie_no, admitted_at"
        "  FROM admission WHERE run_id=? ORDER BY batch, plan_id, seq_no",
        (prev_run_id,)).fetchall()
    prev_transfers = src.execute(
        "SELECT from_plan_id, to_plan_id, school_id, from_remain, amount, seq_no, created_at"
        "  FROM transfer_log WHERE run_id=? ORDER BY seq_no, from_plan_id",
        (prev_run_id,)).fetchall()
    prev_logs = src.execute(
        "SELECT batch, grad_no, vol_no, plan_id, student_id, action, reason_code,"
        "       quota_before, quota_after, seq_no, created_at"
        "  FROM bid_log WHERE run_id=? ORDER BY log_id",
        (prev_run_id,)).fetchall()

    # 清掉当前明细表（保留 sim_run 历史），以通过 P-08 与视图单运行口径
    for t in ("transfer_log", "bid_log", "admission"):
        con.execute(f"DELETE FROM {t}")

    completed_batches = prev_batches + [scope]
    param_obj = load_params(con, year, ver)
    param_obj["continue_from"] = prev_run_id
    param_obj["completed_batches"] = completed_batches
    param_json = json.dumps(param_obj, ensure_ascii=False)

    if prestarted_run_id is not None:
        run_id = prestarted_run_id
        row = con.execute(
            "SELECT status, year, ver, scope_batch FROM sim_run WHERE run_id=?",
            (run_id,)).fetchone()
        if row is None:
            raise RuntimeError(f"预启动运行 {run_id} 不存在")
        if row[0] != 1 or row[1] != year or row[2] != ver or (row[3] or 0) != scope:
            raise RuntimeError(f"预启动运行 {run_id} 状态或版本与续跑参数不一致")
        con.execute(
            "UPDATE sim_run SET param_json=?, rerun_of=?, oper=?, run_code=? WHERE run_id=?",
            (param_json, prev_run_id, oper, run_code, run_id))
    else:
        run_id = new_run(
            con, year=year, ver=ver, run_code=run_code, oper=oper,
            mode=1, rerun_of=prev_run_id, param_json=param_json, scope=scope,
        )
        con.execute("UPDATE sim_run SET status=1, started_at=datetime('now','localtime')"
                    " WHERE run_id=?", (run_id,))

    # 12 项预检
    items = precheck.run(con, year=year, ver=ver, run_id=run_id)
    bad = precheck.blocking(items)
    if bad:
        con.execute("UPDATE sim_run SET status=3, remark=?,"
                    " finished_at=datetime('now','localtime') WHERE run_id=?",
                    (precheck.remark(items), run_id))
        return dict(run_id=run_id, ok=False, rounds=0, admitted=0, batch_admitted=0,
                    transfers=[], totals={}, continue_from=prev_run_id,
                    completed_batches=prev_batches,
                    precheck=[i.as_dict() for i in items], checks=[])

    # 继承前序批次明细到新 run_id
    if prev_admissions:
        con.executemany(
            "INSERT INTO admission (run_id, student_id, plan_id, batch, grad_no, vol_no,"
            " seq_no, total_score, tie_no, admitted_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            [(run_id, *r) for r in prev_admissions],
        )
    if prev_transfers:
        con.executemany(
            "INSERT INTO transfer_log (run_id, from_plan_id, to_plan_id, school_id,"
            " from_remain, amount, seq_no, created_at) VALUES (?,?,?,?,?,?,?,?)",
            [(run_id, *r) for r in prev_transfers],
        )
    if prev_logs:
        con.executemany(
            "INSERT INTO bid_log (run_id, batch, grad_no, vol_no, plan_id, student_id,"
            " action, reason_code, quota_before, quota_after, seq_no, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            [(run_id, *r) for r in prev_logs],
        )

    p = load_params(con, year, ver)
    plans = load_plans(con, year, ver)
    by_batch = {b: [x for x in plans if x["batch"] == b] for b in (1, 2, 3, 4)}

    # 基于继承后的明细恢复名额账本与计划顺序号
    book = QuotaBook()
    tin_map = {pid: amt for pid, amt in con.execute(
        "SELECT to_plan_id, SUM(amount) FROM transfer_log WHERE run_id=? GROUP BY to_plan_id",
        (run_id,))}
    tout_map = {pid: amt for pid, amt in con.execute(
        "SELECT from_plan_id, SUM(amount) FROM transfer_log WHERE run_id=? GROUP BY from_plan_id",
        (run_id,))}
    adm_map = {pid: cnt for pid, cnt in con.execute(
        "SELECT plan_id, COUNT(*) FROM admission WHERE run_id=? GROUP BY plan_id",
        (run_id,))}
    for pl in plans:
        pid = pl["plan_id"]
        book.add_plan(pid, pl["init_quota"], tin_map.get(pid, 0), tout_map.get(pid, 0))
        book.get(pid).admitted = adm_map.get(pid, 0)

    seq_map = {pid: mx for pid, mx in con.execute(
        "SELECT plan_id, MAX(seq_no) FROM admission WHERE run_id=? GROUP BY plan_id",
        (run_id,))}

    rounds, batch_admitted, transfers = _run_scope_loop(
        con, run_id, year=year, ver=ver, p=p, plans=plans, by_batch=by_batch,
        book=book, seq_map=seq_map, scope=scope, progress=progress,
    )

    # C1—C5 守恒断言
    results = check_mod.verify(con, run_id)
    failed = [r for r in results if not r.ok]
    if failed:
        for t in ("admission", "bid_log", "transfer_log"):
            con.execute(f"DELETE FROM {t} WHERE run_id=?", (run_id,))
        con.execute(
            "UPDATE sim_run SET status=3, remark=?,"
            " finished_at=datetime('now','localtime') WHERE run_id=?",
            ("断言失败：" + "、".join(r.code for r in failed) + "（已回滚本次运行的明细）", run_id))
        return dict(run_id=run_id, ok=False, rounds=rounds, admitted=0, batch_admitted=0,
                    transfers=[], totals=book.totals(), continue_from=prev_run_id,
                    completed_batches=prev_batches,
                    precheck=[i.as_dict() for i in items],
                    checks=[dict(code=r.code, title=r.title, ok=r.ok, detail=r.detail)
                            for r in results])

    con.execute("UPDATE sim_run SET status=2, remark=?,"
                " finished_at=datetime('now','localtime') WHERE run_id=?",
                (precheck.summary(items), run_id))
    totals = book.totals()
    return dict(run_id=run_id, ok=True, rounds=rounds, admitted=totals["admitted"],
                batch_admitted=batch_admitted, transfers=transfers, totals=totals,
                continue_from=prev_run_id, completed_batches=completed_batches,
                precheck=[i.as_dict() for i in items],
                checks=[dict(code=r.code, title=r.title, ok=r.ok, detail=r.detail)
                        for r in results])


def run_engine(con, *, year, ver, run_code, oper="阶段二推演", scope=0, progress=None):
    """建运行 + 执行，一次到位（4.1 的主入口）。scope=0 为完整运行。"""
    return execute(con, new_run(con, year=year, ver=ver, run_code=run_code,
                                oper=oper, scope=scope), progress=progress)


def rerun(con, orig_run_id, run_code=None, progress=None):
    """4.8 重跑：只允许重跑已完成的运行，新运行 mode=2、rerun_of=原运行号、参数快照照抄。

    重跑前强制校验当前连接上的数据哈希与原版本记录一致；不一致时明确拒绝，不得只警告后继续。
    阶段二口径下重跑前清掉三张明细表；sim_run 保留原运行记录。
    """
    orig = con.execute(
        "SELECT year, ver, param_json, status, IFNULL(scope_batch, 0)"
        "  FROM sim_run WHERE run_id=?", (orig_run_id,)).fetchone()
    if orig is None:
        raise LookupError(f"找不到运行 {orig_run_id}")
    if orig[3] != 2:
        raise RuntimeError("只能重跑已完成的运行")
    ver_row = con.execute("SELECT status, data_hash FROM sys_version WHERE year=? AND ver=?",
                          (orig[0], orig[1])).fetchone()
    if not ver_row or ver_row[0] != 1:
        raise RuntimeError("原运行引用的版本已不生效，不能重跑（R-YX-02）")
    stored_hash = ver_row[1]
    if not stored_hash:
        raise RuntimeError(
            "数据版本缺少 data_hash 记录，无法确认输入与原运行一致，拒绝重跑")
    now_hash = precheck.data_hash(con, orig[0], orig[1])
    if stored_hash != now_hash:
        raise RuntimeError(
            "数据哈希不一致，拒绝重跑：当前输入已不同于原运行冻结的输入快照；"
            "请使用原运行输入快照重跑，或新建数据版本后重新运行")

    for t in ("admission", "bid_log", "transfer_log"):
        con.execute(f"DELETE FROM {t}")
    code = run_code or f"{orig[0]}-V{orig[1]}-R{orig_run_id:02d}-RE"
    run_id = new_run(con, year=orig[0], ver=orig[1], run_code=code,
                     oper=f"重跑自 R{orig_run_id:02d}", mode=2, rerun_of=orig_run_id,
                     param_json=orig[2], scope=orig[4])
    res = execute(con, run_id, progress=progress)
    res["orig_run_id"] = orig_run_id
    return res


def compare_runs(con, a, b):
    """4.8 重跑比对：逐考生比录取计划与顺序号，逐计划比余额，返回差异清单（期望为空）。"""
    diffs = []
    rows = con.execute(
        "SELECT s.student_id, a.plan_id, a.seq_no, b.plan_id, b.seq_no"
        "  FROM student s"
        "  LEFT JOIN admission a ON a.student_id=s.student_id AND a.run_id=?"
        "  LEFT JOIN admission b ON b.student_id=s.student_id AND b.run_id=?"
        " ORDER BY s.student_id", (a, b)).fetchall()
    for sid, pa, sa, pb, sb_ in rows:
        if (pa is None) != (pb is None):
            diffs.append(("录取状态", sid))
        elif pa != pb or sa != sb_:
            diffs.append(("录取明细", sid))
    for plan_id, qa, qb in con.execute(
            "SELECT p.plan_id,"
            " p.init_quota + IFNULL((SELECT SUM(amount) FROM transfer_log WHERE to_plan_id=p.plan_id AND run_id=?),0)"
            " - IFNULL((SELECT SUM(amount) FROM transfer_log WHERE from_plan_id=p.plan_id AND run_id=?),0)"
            " - IFNULL((SELECT COUNT(*) FROM admission WHERE plan_id=p.plan_id AND run_id=?),0),"
            " p.init_quota + IFNULL((SELECT SUM(amount) FROM transfer_log WHERE to_plan_id=p.plan_id AND run_id=?),0)"
            " - IFNULL((SELECT SUM(amount) FROM transfer_log WHERE from_plan_id=p.plan_id AND run_id=?),0)"
            " - IFNULL((SELECT COUNT(*) FROM admission WHERE plan_id=p.plan_id AND run_id=?),0)"
            " FROM plan p ORDER BY p.plan_id", (a, a, a, b, b, b)):
        if qa != qb:
            diffs.append(("余额", plan_id))
    return diffs


def main(argv: list[str] | None = None):
    args = [] if argv is None else list(argv)
    db_path = DB_PATH
    run_code = None
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--db":
            if i + 1 >= len(args):
                print("[err ] --db 缺少数据库路径")
                return 2
            db_path = ROOT / args[i + 1] if not pathlib.Path(args[i + 1]).is_absolute() \
                else pathlib.Path(args[i + 1])
            i += 2
        elif a.startswith("--db="):
            raw = a.split("=", 1)[1]
            db_path = ROOT / raw if not pathlib.Path(raw).is_absolute() else pathlib.Path(raw)
            i += 1
        elif a.startswith("--"):
            print(f"[err ] 未知参数 {a}；用法：engine/batch.py [run_code] [--db PATH]")
            return 2
        else:
            if run_code is not None:
                print("[err ] 只能指定一个 run_code")
                return 2
            run_code = a
            i += 1
    run_code = run_code or "2027-V1-R01"
    if not db_path.exists():
        print(f"[err ] 找不到数据库 {db_path}")
        return 1
    con = sqlite3.connect(db_path)
    con.execute("PRAGMA foreign_keys = ON")
    try:
        for t in ("admission", "bid_log", "transfer_log", "sim_run"):
            con.execute(f"DELETE FROM {t}")
        res = run_engine(con, year=2027, ver=1, run_code=run_code)
        con.commit()

        if not res["ok"]:
            bad = [i for i in res["precheck"] if i["level"] == "阻塞" and not i["ok"]]
            print(f"[fail] 预检不通过，运行已中止（status=3）：")
            for i in bad:
                print(f"  [NG] {i['code']} {i['name']} 命中 {i['rows']} 行 {i['sample'][:3]}")
            return 1

        t = res["totals"]
        print(f"[ok  ] run_id={res['run_id']} 轮次={res['rounds']} "
              f"录取={res['admitted']} 结转={len(res['transfers'])} 笔/"
              f"{sum(x['amount'] for x in res['transfers'])} 个名额")
        print(f"[ok  ] 初始 {t['init']} 调入 {t['tin']} 净有效 {t['eff']} "
              f"已录 {t['admitted']} 净余 {t['remain']}")

        print("\n计划                     初  调  出  录  净余")
        for row in con.execute(
            "SELECT p.school_id, p.batch, p.category, IFNULL(p.junior_id,'-'), p.init_quota,"
            " IFNULL((SELECT SUM(amount) FROM transfer_log t WHERE t.to_plan_id=p.plan_id),0),"
            " IFNULL((SELECT SUM(amount) FROM transfer_log t WHERE t.from_plan_id=p.plan_id),0),"
            " IFNULL((SELECT COUNT(*) FROM admission a WHERE a.plan_id=p.plan_id),0)"
            "  FROM plan p ORDER BY p.batch, p.school_id, p.plan_id"):
            sid, batch, cat, jr, init, tin, tout, adm = row
            label = f"{sid}-B{batch}-{cat}-{jr}"
            print(f"{label:<24} {init:>2}  {tin:>2}  {tout:>2}  {adm:>2}  {init+tin-tout-adm:>2}")

        print("\n未录取：")
        for row in con.execute(
            "SELECT s.student_id, s.total_score FROM student s"
            " WHERE NOT EXISTS (SELECT 1 FROM admission a WHERE a.student_id=s.student_id"
            "                    AND a.run_id=?)"
            " ORDER BY s.student_id", (res["run_id"],)):
            code = reason.judge(con, res["run_id"], row[0])
            print(f"  {row[0]} {row[1]}  {code}")

        print("\n断言：")
        for c in res["checks"]:
            print(f"  [{'PASS' if c['ok'] else 'FAIL'}] {c['code']:<8} {c['detail']}")
        bad = [c for c in res["checks"] if not c["ok"]]
        if bad:
            print(f"[fail] {len(bad)} 条断言未通过，sim_run.status 已置 3")
        else:
            print(f"[ok  ] C1—C5 共 {len(res['checks'])} 条断言全部通过")
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
