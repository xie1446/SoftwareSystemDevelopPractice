# -*- coding: utf-8 -*-
"""运行结果的五条守恒断言 C1—C5（对应说明书 5.6）。

用法（在工程根目录）：
    & ".venv\\Scripts\\python.exe" engine\\check.py

任何一条不成立，打印 FAIL 并以退出码 1 结束，方便挂进 CI。
"""
from __future__ import annotations

import pathlib
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "zk_sim.db"


def scalar(con: sqlite3.Connection, sql: str, params=()) -> int:
    return con.execute(sql, params).fetchone()[0] or 0


def main() -> int:
    if not DB_PATH.exists():
        print(f"[err ] 找不到数据库 {DB_PATH}")
        return 1

    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA foreign_keys = ON")
    results: list[tuple[str, str, bool, str]] = []
    try:
        run = con.execute(
            "SELECT run_id, run_code, status FROM sim_run ORDER BY run_id DESC LIMIT 1"
        ).fetchone()
        if run is None:
            print("[err ] 库里没有运行记录，先跑 engine\\batch.py")
            return 1
        run_id, run_code, status = run
        print(f"[info] 校验运行 {run_code}（run_id={run_id}，状态={status}）\n")

        def record(code: str, title: str, ok: bool, detail: str) -> None:
            results.append((code, title, ok, detail))

        # ---------- C1 一人一次 ----------
        rows = scalar(con, "SELECT COUNT(*) FROM admission WHERE run_id=?", (run_id,))
        people = scalar(con, "SELECT COUNT(DISTINCT student_id) FROM admission WHERE run_id=?", (run_id,))
        record("C1", "一人一次：同一考生最多一条录取",
               rows == people, f"明细 {rows} 条 = {people} 人")

        # ---------- C2 不超有效名额 ----------
        plans = con.execute(
            "SELECT p.plan_id, p.school_id, p.batch, p.init_quota,"
            "       IFNULL((SELECT SUM(t.amount) FROM transfer_log t"
            "                WHERE t.to_plan_id = p.plan_id AND t.run_id = :r), 0) AS tin,"
            "       IFNULL((SELECT COUNT(*) FROM admission a"
            "                WHERE a.plan_id = p.plan_id AND a.run_id = :r), 0) AS adm"
            "  FROM plan p ORDER BY p.plan_id",
            {"r": run_id},
        ).fetchall()
        over = [p for p in plans if p[5] > p[3] + p[4]]
        detail = f"{len(plans)} 个计划全部合规" if not over else \
                 "超额计划：" + "、".join(f"{p[1]}-B{p[2]}({p[5]}/{p[3] + p[4]})" for p in over)
        record("C2", "不超有效名额：录取数 ≤ 初始 + 转入", not over, detail)

        # ---------- C4a 计划级守恒 ----------
        init = scalar(con, "SELECT IFNULL(SUM(init_quota), 0) FROM plan")
        tin = scalar(con, "SELECT IFNULL(SUM(amount), 0) FROM transfer_log WHERE run_id=?", (run_id,))
        eff_v = scalar(con, "SELECT IFNULL(SUM(eff_quota), 0) FROM v_plan_quota")
        rem_v = scalar(con, "SELECT IFNULL(SUM(remain), 0) FROM v_plan_quota")
        ok = (eff_v == init + tin) and (init + tin == rows + rem_v)
        record("C4a", "计划级守恒：初始 + 转入 = 录取 + 剩余",
               ok, f"{init} + {tin} = {rows} + {rem_v}（视图有效名额合计 {eff_v}）")

        # ---------- C4b 校级守恒 ----------
        schools = {}
        for sid, init_q, tin_q, adm_q, rem_q in con.execute(
            "SELECT p.school_id, SUM(p.init_quota),"
            "       IFNULL((SELECT SUM(t.amount) FROM transfer_log t JOIN plan q ON q.plan_id = t.to_plan_id"
            "                WHERE q.school_id = p.school_id AND t.run_id = :r), 0),"
            "       IFNULL((SELECT COUNT(*) FROM admission a JOIN plan q ON q.plan_id = a.plan_id"
            "                WHERE q.school_id = p.school_id AND a.run_id = :r), 0),"
            "       SUM(p.init_quota)"
            "       + IFNULL((SELECT SUM(t.amount) FROM transfer_log t JOIN plan q ON q.plan_id = t.to_plan_id"
            "                WHERE q.school_id = p.school_id AND t.run_id = :r), 0)"
            "       - IFNULL((SELECT COUNT(*) FROM admission a JOIN plan q ON q.plan_id = a.plan_id"
            "                WHERE q.school_id = p.school_id AND a.run_id = :r), 0)"
            "  FROM plan p GROUP BY p.school_id ORDER BY p.school_id",
            {"r": run_id},
        ):
            tout_q = scalar(con, "SELECT IFNULL(SUM(amount), 0) FROM transfer_log"
                                 " WHERE school_id=? AND run_id=?", (sid, run_id))
            schools[sid] = dict(init=init_q, tin=tin_q, tout=tout_q, adm=adm_q, rem=rem_q)

        tout = scalar(con, "SELECT IFNULL(SUM(amount), 0) FROM transfer_log WHERE run_id=?", (run_id,))
        bad = {s: v for s, v in schools.items()
               if v["init"] + v["tin"] - v["tout"] != v["adm"] + v["rem"] - v["tout"]}
        # 转出只能来自本校、转入只能进本校三批：口径上由 transfer_log.school_id 保证
        cross = scalar(
            con,
            "SELECT COUNT(*) FROM transfer_log t"
            " JOIN plan f ON f.plan_id = t.from_plan_id"
            " JOIN plan o ON o.plan_id = t.to_plan_id"
            " WHERE t.run_id=? AND (f.school_id <> o.school_id OR o.batch <> 3"
            "                       OR f.batch NOT IN (1, 2))",
            (run_id,),
        )
        ok = (tout == tin) and not bad and cross == 0
        detail = (f"初始 {init} + 转入 {tin} − 转出 {tout} = 录取 {rows} + 转出后余 {rem_v - tout}"
                  if ok else f"异常：tout={tout} tin={tin} 跨校/错目标 {cross} 条 不平学校 {list(bad)}")
        record("C4b", "校级守恒：初始 + 转入 − 转出 = 录取 + 转出后余", ok, detail)

        # ---------- C5 汇总 = 明细 ----------
        sum_adm = scalar(con, "SELECT IFNULL(SUM(admitted), 0) FROM v_result_summary")
        sum_eff = scalar(con, "SELECT IFNULL(SUM(eff_quota), 0) FROM v_result_summary")
        ok = (sum_adm == rows) and (sum_eff == eff_v)
        record("C5", "汇总 = 明细：视图上卷人数 = 明细条数",
               ok, f"汇总录取 {sum_adm} 人 = 明细 {rows} 条；汇总有效 {sum_eff} = 计划级 {eff_v}")

    finally:
        con.close()

    print("断言                                                          结果")
    print("-" * 78)
    for code, title, ok, detail in results:
        mark = "PASS" if ok else "FAIL"
        print(f"[{mark}] {code:<4} {title:<34} {detail}")

    failed = [r for r in results if not r[2]]
    print("-" * 78)
    print(f"共 {len(results)} 条断言，通过 {len(results) - len(failed)}，失败 {len(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
