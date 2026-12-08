# -*- coding: utf-8 -*-
"""投档主循环（对应说明书 4.3—4.7）：一批 → 二批 → 结转 → 三批 → 四批。

每一轮 =（批次, 梯度档, 志愿序号, 计划）。轮内按候选集顺序逐个试投：
余额 > 0 则录一人、写 admission、余额减一；余额为 0 记 N-06 并跳过该人。
"""
from __future__ import annotations

import json
import pathlib
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.candidate import fetch_candidates            # noqa: E402
from engine.quota import QuotaBook                        # noqa: E402
from engine.transfer import run_transfer                  # noqa: E402

DB_PATH = ROOT / "data" / "zk_sim.db"
BATCH_CAP = {1: 1, 2: 3, 3: 6, 4: 6}
def grad_of(score: int, base_l: int, base_g1: int, step: int):
    """分数的梯度档：>= G1 为 1 档，此后每 step 分一档；低于 L 返回 None。"""
    if score < base_l:
        return None
    if score >= base_g1:
        return 1
    return (base_g1 - score + step - 1) // step + 1

ZZ_SQL = """
SELECT s.student_id, s.total_score, s.tie_no
  FROM zz_qualification z
  JOIN student  s ON s.student_id = z.student_id
  JOIN volunteer v ON v.student_id = s.student_id AND v.batch = 1 AND v.vol_no = 1
 WHERE z.school_id = :school_id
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
    return dict(L=r[0], G1=r[1], STEP=r[2], K=r[3],
                CTRL={1: r[4], 2: r[5], 3: r[6], 4: r[7]})


def load_plans(con, year, ver):
    cols = ("plan_id", "school_id", "batch", "category", "junior_id", "init_quota", "ctrl_line")
    return [dict(zip(cols, row)) for row in con.execute(
        f"SELECT {', '.join(cols)} FROM plan WHERE year=? AND ver=? AND status=1 ORDER BY plan_id",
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


def run_engine(con, *, year, ver, run_code, oper="阶段二推演"):
    p = load_params(con, year, ver)
    L, G1, STEP, CTRL = p["L"], p["G1"], p["STEP"], p["CTRL"]
    bands = p["K"] + 1
    plans = load_plans(con, year, ver)
    by_batch = {b: [x for x in plans if x["batch"] == b] for b in (1, 2, 3, 4)}

    cur = con.execute(
        "INSERT INTO sim_run (run_code, year, ver, scope_batch, param_json, mode,"
        " status, oper, started_at) VALUES (?,?,?,0,?,1,1,?,datetime('now','localtime'))",
        (run_code, year, ver, json.dumps(p, ensure_ascii=False), oper))
    run_id = cur.lastrowid

    book = QuotaBook()
    for pl in plans:
        book.add_plan(pl["plan_id"], pl["init_quota"])
    seq_map = {}
    rounds = 0
    admitted = 0

    # ---------------- 第一批：自主招生，按校内考核排名取人 ----------------
    for pl in by_batch[1]:
        rows = con.execute(ZZ_SQL, dict(school_id=pl["school_id"],
                                        floor_line=max(CTRL[1], L))).fetchall()
        cands = [dict(student_id=r[0], total_score=r[1], tie_no=r[2]) for r in rows]
        if not cands:
            continue
        rounds += 1
        before = book.remain(pl["plan_id"])
        for c in cands:
            g = grad_of(c["total_score"], L, G1, STEP)
            if not book.take(pl["plan_id"]):
                _log(con, run_id, 1, g, 1, pl["plan_id"], c["student_id"],
                     "REJECT", "N-08", book.remain(pl["plan_id"]), book.remain(pl["plan_id"]))
                continue
            seq_map[pl["plan_id"]] = seq_map.get(pl["plan_id"], 0) + 1
            n = seq_map[pl["plan_id"]]
            _admit(con, run_id, pl, c, 1, g, 1, n)
            _log(con, run_id, 1, g, 1, pl["plan_id"], c["student_id"],
                 "ADMIT", None, before, book.remain(pl["plan_id"]), n)
            admitted += 1

    # ---------------- 第二、三、四批：梯度 → 志愿 → 计划 ----------------
    def run_batches(batches):
        nonlocal rounds, admitted
        for b in batches:
            for g in range(1, bands + 1):
                for k in range(1, BATCH_CAP[b] + 1):
                    for pl in by_batch[b]:
                        cands = fetch_candidates(
                            con, run_id=run_id, batch=b, grad_no=g, vol_no=k,
                            school_id=pl["school_id"], ctrl_line=pl["ctrl_line"],
                            base_l=L, base_g1=G1, step=STEP, junior_id=pl["junior_id"])
                        if not cands:
                            continue
                        if book.remain(pl["plan_id"]) <= 0:
                            # 进轮时余额已是 0：名额在更低志愿序号的轮次就被用光（N-07，不计轮次）
                            for c in cands:
                                _log(con, run_id, b, g, k, pl["plan_id"], c["student_id"],
                                     "REJECT", "N-07", 0, 0)
                            continue
                        rounds += 1
                        before = book.remain(pl["plan_id"])
                        for c in cands:
                            if not book.take(pl["plan_id"]):
                                # 本轮前面的候选已把余额用光：同轮次排序靠后（N-08）
                                _log(con, run_id, b, g, k, pl["plan_id"], c["student_id"],
                                     "REJECT", "N-08",
                                     book.remain(pl["plan_id"]), book.remain(pl["plan_id"]))
                                continue
                            seq_map[pl["plan_id"]] = seq_map.get(pl["plan_id"], 0) + 1
                            n = seq_map[pl["plan_id"]]
                            _admit(con, run_id, pl, c, b, g, k, n)
                            _log(con, run_id, b, g, k, pl["plan_id"], c["student_id"],
                                 "ADMIT", None, before, book.remain(pl["plan_id"]), n)
                            admitted += 1

    run_batches([2])
    transfers = run_transfer(con, run_id, book, plans)   # 批二结束、批三开始前，只转一次
    run_batches([3, 4])

    con.execute("UPDATE sim_run SET status=2, finished_at=datetime('now','localtime')"
                " WHERE run_id=?", (run_id,))
    return dict(run_id=run_id, rounds=rounds, admitted=admitted,
                transfers=transfers, totals=book.totals())


def main():
    if not DB_PATH.exists():
        print(f"[err ] 找不到数据库 {DB_PATH}")
        return 1
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA foreign_keys = ON")
    try:
        for t in ("admission", "bid_log", "transfer_log", "sim_run"):
            con.execute(f"DELETE FROM {t}")
        res = run_engine(con, year=2027, ver=1, run_code="2027-V1-R01")
        con.commit()

        t = res["totals"]
        print(f"[ok  ] run_id={res['run_id']} 轮次={res['rounds']} "
              f"录取={res['admitted']} 结转={len(res['transfers'])} 笔/"
              f"{sum(x['amount'] for x in res['transfers'])} 个名额")
        print(f"[ok  ] 初始 {t['init']} 转入 {t['tin']} 有效 {t['eff']} "
              f"已录 {t['admitted']} 账面余 {t['remain']}")

        print("\n计划                     初  转  有  录  余")
        for row in con.execute(
            "SELECT p.school_id, p.batch, p.category, IFNULL(p.junior_id,'-'), p.init_quota,"
            " IFNULL((SELECT SUM(amount) FROM transfer_log t WHERE t.to_plan_id=p.plan_id),0),"
            " IFNULL((SELECT COUNT(*) FROM admission a WHERE a.plan_id=p.plan_id),0)"
            "  FROM plan p ORDER BY p.batch, p.school_id, p.plan_id"):
            sid, batch, cat, jr, init, tin, adm = row
            label = f"{sid}-B{batch}-{cat}-{jr}"
            print(f"{label:<24} {init:>2}  {tin:>2}  {init+tin:>2}  {adm:>2}  {init+tin-adm:>2}")

        print("\n未录取：")
        for row in con.execute(
            "SELECT s.student_id, s.total_score FROM student s"
            " WHERE NOT EXISTS (SELECT 1 FROM admission a WHERE a.student_id=s.student_id)"
            " ORDER BY s.student_id"):
            why = "N-01 低于最低控制线" if row[1] < 600 else "N-10 志愿用尽"
            print(f"  {row[0]} {row[1]}  {why}")
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
