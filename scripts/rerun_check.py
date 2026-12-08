# -*- coding: utf-8 -*-
"""重跑一致性检查（阶段一成功标准③ / R-YX-02）：同一快照跑两次，逐行比对。

用法（工程根目录）：
    & ".venv\\Scripts\\python.exe" scripts\\rerun_check.py

做法：把 data\\zk_sim.db 复制两份到临时目录，各跑一次 run_engine，比对
录取明细、投档日志、结转流水、汇总视图。差别逐条打印，退出码 1 表示不一致。
"""
from __future__ import annotations

import pathlib
import shutil
import sqlite3
import sys
try:                       # GBK 控制台下特殊字符不应让程序崩掉
    sys.stdout.reconfigure(errors="replace")
except Exception:          # 已重定向或老版本解释器时忽略
    pass

import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.batch import run_engine

DB_PATH = ROOT / "data" / "zk_sim.db"
PARTS = ("admission", "bid_log", "transfer_log", "summary")


def snapshot(con, run_id: int) -> dict:
    def rows(sql, params=()):
        return [tuple(r) for r in con.execute(sql, params).fetchall()]

    return dict(
        admission=rows(
            "SELECT student_id, plan_id, batch, grad_no, vol_no, seq_no, total_score, tie_no"
            "  FROM admission WHERE run_id=? ORDER BY student_id", (run_id,)),
        bid_log=rows(
            "SELECT batch, grad_no, vol_no, plan_id, IFNULL(student_id,''), action,"
            "       IFNULL(reason_code,''), quota_before, quota_after, IFNULL(seq_no,-1)"
            "  FROM bid_log WHERE run_id=? ORDER BY log_id", (run_id,)),
        transfer_log=rows(
            "SELECT from_plan_id, to_plan_id, amount, seq_no, from_remain"
            "  FROM transfer_log WHERE run_id=? ORDER BY from_plan_id", (run_id,)),
        summary=rows(
            "SELECT school_id, batch, plan_cnt, eff_quota, admitted, remain,"
            "       IFNULL(min_score,-1), IFNULL(last_student,''), IFNULL(last_score,-1)"
            "  FROM v_result_summary ORDER BY school_id, batch"),
    )


def main() -> int:
    if not DB_PATH.exists():
        print(f"[err ] 找不到数据库 {DB_PATH}")
        return 1

    with tempfile.TemporaryDirectory() as tmp:
        results = []
        for tag in ("A", "B"):
            db = pathlib.Path(tmp) / f"run_{tag}.db"
            shutil.copyfile(DB_PATH, db)
            con = sqlite3.connect(db)
            con.execute("PRAGMA foreign_keys = ON")
            try:
                for t in ("admission", "bid_log", "transfer_log", "sim_run"):
                    con.execute(f"DELETE FROM {t}")
                con.commit()
                res = run_engine(con, year=2027, ver=1, run_code=f"RERUN-{tag}")
                con.commit()
                snap = snapshot(con, res["run_id"])
            finally:
                con.close()
            results.append((res, snap))

    (res_a, snap_a), (res_b, snap_b) = results
    print(f"[info] 第一次：轮次 {res_a['rounds']} 录取 {res_a['admitted']}")
    print(f"[info] 第二次：轮次 {res_b['rounds']} 录取 {res_b['admitted']}\n")

    bad = 0
    for part in PARTS:
        if snap_a[part] == snap_b[part]:
            print(f"[OK  ] {part:<13} {len(snap_a[part])} 行逐条一致")
            continue
        bad += 1
        only_a = [r for r in snap_a[part] if r not in snap_b[part]]
        only_b = [r for r in snap_b[part] if r not in snap_a[part]]
        print(f"[FAIL] {part:<13} 不一致：仅第一次 {only_a[:3]}；仅第二次 {only_b[:3]}")

    if bad:
        print(f"\n{bad} 类结果两次运行不一致，违反 R-YX-02。")
        return 1
    print("\n[PASS] 同一快照重跑，四类结果逐条一致。")
    return 0


if __name__ == "__main__":
    sys.exit(main())