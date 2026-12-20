# -*- coding: utf-8 -*-
"""大数据压测（任务书性能项）：分阶段计时，输出 docs/压测报告.md。

默认对 data/zk_big.db（15 万考生 / 150 高中 / 500 初中 / 约 115 万志愿）执行：
  1. 导入：打开库并统计五张业务表行数
  2. 预检：12 项
  3. 单批：scope=1（只跑一批）
  4. 二批 + 结转：scope=2
  5. 四批：scope=4
  6. 完整投档：scope=0（验收口径）
  7. 汇总与导出：check.verify + 生成汇总 CSV

单批阶段只用于拆分耗时，部分运行的 C 断言可能不成立，不参与验收结论。
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import pathlib
import sqlite3
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine import check as check_mod          # noqa: E402
from engine import precheck                     # noqa: E402
from engine.batch import run_engine             # noqa: E402

BUDGET = 600
TARGET = 300


def clear(con):
    con.execute("UPDATE sim_run SET rerun_of=NULL")
    for t in ("transfer_log", "bid_log", "admission", "sim_run"):
        con.execute(f"DELETE FROM {t}")
    con.commit()


def phase(con, name, scope, code):
    clear(con)
    t0 = time.perf_counter()
    res = run_engine(con, year=2027, ver=1, run_code=code, oper=f"压测-{name}", scope=scope)
    con.commit()
    dt = time.perf_counter() - t0
    return {"phase": name, "scope": scope, "seconds": round(dt, 1),
            "ok": res["ok"], "rounds": res["rounds"], "admitted": res["admitted"],
            "status": "PASS" if res["ok"] else "FAIL（部分运行断言不成立）"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "data" / "zk_big.db"))
    ap.add_argument("--out", default=str(ROOT / "docs" / "压测报告.md"))
    ap.add_argument("--skip-phases", action="store_true")
    a = ap.parse_args(argv)
    db = pathlib.Path(a.db)
    if not db.exists():
        print(json.dumps({"ok": False, "msg": f"{db} 不存在，先跑 scripts/gen_bigdata.py"},
                         ensure_ascii=False))
        return 2

    con = sqlite3.connect(db)
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA busy_timeout=5000")

    rows = []
    t0 = time.perf_counter()
    counts = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("school", "student", "plan", "volunteer", "zz_qualification")}
    counts["highs"] = con.execute("SELECT COUNT(*) FROM school WHERE school_type='H'").fetchone()[0]
    counts["juniors"] = con.execute("SELECT COUNT(*) FROM school WHERE school_type='J'").fetchone()[0]
    rows.append({"phase": "导入（打开库 + 统计行数）", "scope": "-",
                 "seconds": round(time.perf_counter() - t0, 1), "ok": True,
                 "rounds": "-", "admitted": "-", "status": "PASS"})

    clear(con)
    t0 = time.perf_counter()
    items = precheck.run(con, year=2027, ver=1, run_id=-1)
    blocking = sum(1 for i in items if i.level == "阻塞" and not i.ok)
    rows.append({"phase": "预检（12 项）", "scope": "-",
                 "seconds": round(time.perf_counter() - t0, 1),
                 "ok": blocking == 0, "rounds": "-", "admitted": "-",
                 "status": "PASS" if blocking == 0 else "BLOCK"})
    t0 = time.perf_counter()
    hash_value = precheck.data_hash(con, year=2027, ver=1)
    hash_seconds = time.perf_counter() - t0
    rows.append({"phase": "data_hash（SHA-256）", "scope": "-",
                 "seconds": round(hash_seconds, 2), "ok": True, "rounds": "-",
                 "admitted": "-", "status": "PASS"})

    if not a.skip_phases:
        rows.append(phase(con, "单批（一批）", 1, "2027-V1-BIG-S1"))
        rows.append(phase(con, "二批 + 结转", 2, "2027-V1-BIG-S2"))
        rows.append(phase(con, "四批", 4, "2027-V1-BIG-S4"))

    clear(con)
    t0 = time.perf_counter()
    res = run_engine(con, year=2027, ver=1, run_code="2027-V1-BIG", oper="压测-完整")
    con.commit()
    full = time.perf_counter() - t0
    rows.append({"phase": "完整投档", "scope": 0, "seconds": round(full, 1),
                 "ok": res["ok"], "rounds": res["rounds"], "admitted": res["admitted"],
                 "status": "PASS" if res["ok"] else "FAIL"})

    t0 = time.perf_counter()
    checks = check_mod.verify(con, res["run_id"]) if res["ok"] else []
    t_verify = time.perf_counter() - t0
    t0 = time.perf_counter()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["year", "ver", "school_id", "batch", "plan_cnt", "eff_quota", "admitted",
                "remain", "min_score", "last_student", "last_score"])
    for r in con.execute("SELECT year,ver,school_id,batch,plan_cnt,eff_quota,admitted,remain,"
                         "min_score,last_student,last_score FROM v_result_summary"):
        w.writerow(list(r))
    export_seconds = time.perf_counter() - t0
    rows.append({"phase": "汇总断言 C1—C5", "scope": "-", "seconds": round(t_verify, 1),
                 "ok": all(c.ok for c in checks), "rounds": "-", "admitted": "-",
                 "status": "PASS" if checks and all(c.ok for c in checks) else "FAIL"})
    rows.append({"phase": "汇总视图导出 CSV（内存）", "scope": "-",
                 "seconds": round(export_seconds, 1), "ok": True, "rounds": "-",
                 "admitted": "-", "status": "PASS"})

    # 压测产物清理：仅保留测量结果，不在压测主库遗留运行明细，保证随后 P-01—P-12 预检阻塞 0
    clear(con)

    verdict = ("PASS" if res["ok"] and full <= BUDGET else "OVER BUDGET")
    lines = ["# 大数据压测报告", "",
             f"- 数据集：`{db.name}`，高中 {counts['highs']} 所、初中 {counts['juniors']} 所、"
             f"考生 {counts['student']} 人、计划 {counts['plan']} 条、志愿 {counts['volunteer']} 条、"
             f"自招资格 {counts['zz_qualification']} 条",
             f"- 数据哈希（`data_hash`）：`{hash_value}`",
             f"- 预算：完整投档 ≤ {BUDGET} s（目标 {TARGET} s）；实测 **{full:.1f} s** → **{verdict}**",
             f"- 环境：Windows 本地，Python {sys.version_info.major}.{sys.version_info.minor}，"
             f"SQLite {sqlite3.sqlite_version}，单进程单连接", "",
             "| 阶段 | scope | 耗时(s) | 结果 | 轮次 | 录取 | 判定 |",
             "| :-- | --: | --: | :-- | --: | --: | :-- |"]
    for r in rows:
        lines.append(f"| {r['phase']} | {r['scope']} | {r['seconds']} | {'ok' if r['ok'] else 'fail'} | "
                     f"{r['rounds']} | {r['admitted']} | {r['status']} |")
    lines += ["", "## 结论", "",
              f"- 完整投档 {full:.1f} s，录取 {res['admitted']} 人、轮次 {res['rounds']}，"
              f"C1—C5 {sum(1 for c in checks if c.ok)}/{len(checks)} PASS。",
              "- 单批阶段使用独立 scope 运行，只用于拆分耗时；其部分运行断言不成立，不纳入验收。",
              "- 压测结束清理主库临时运行明细（sim_run/admission/bid_log/transfer_log），保证压测主库随后 P-01—P-12 预检阻塞 0。",
              "- 超 10 分钟时只输出 PostgreSQL 迁移评估，不改库、不换栈；本次未触发。", ""]
    pathlib.Path(a.out).write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    con.close()
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())