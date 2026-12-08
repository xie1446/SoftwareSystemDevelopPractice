# -*- coding: utf-8 -*-
"""把运行结果和人工预期逐格对比（对应说明书 5.13）。

用法（工程根目录，先跑过 engine\\batch.py）：
    & ".venv\\Scripts\\python.exe" scripts\\compare_expect.py

默认只认 tests\\expect\\manual_expect_v1.json；专项小例可以传文件名当参数：
    & ".venv\\Scripts\\python.exe" scripts\\compare_expect.py manual_expect_s02.json

对比逻辑在 compare() 里，pytest 直接复用同一个函数，保证命令行与 CI 口径一致。
差异逐条返回，空列表即无差异。
"""
from __future__ import annotations

import json
import pathlib
import sqlite3
import sys

try:                       # GBK 控制台下特殊字符不应让程序崩掉
    sys.stdout.reconfigure(errors="replace")
except Exception:          # 已重定向或老版本解释器时忽略
    pass

ROOT = pathlib.Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "zk_sim.db"
EXPECT_DIR = ROOT / "tests" / "expect"
EXPECT_PATH = EXPECT_DIR / "manual_expect_v1.json"
CAT_NAME = {"ZZ": "自招", "MB": "名额分配", "TK": "统招"}


def plan_name(school_id: str, batch: int, category: str, junior_id: str | None) -> str:
    name = f"{school_id}-{batch}-{CAT_NAME.get(category, category)}"
    return f"{name}-{junior_id}" if junior_id else name


def compare(con: sqlite3.Connection, run_id: int, expect: dict) -> list[str]:
    """逐格对比：参数 -> 计划级 -> 录取明细 -> 结转 -> 总量与未录取。返回差异列表。"""
    exp = expect["expected"]
    diff: list[str] = []
    year, ver = con.execute(
        "SELECT year, ver FROM sim_run WHERE run_id=?", (run_id,)).fetchone()

    # ---------- 0. 参数 ----------
    sp = con.execute(
        "SELECT base_l, base_g1, grad_step, grad_cnt, ctrl_b1, ctrl_b2, ctrl_b3, ctrl_b4"
        "  FROM sys_version WHERE year=? AND ver=?", (year, ver)).fetchone()
    p = expect["params"]
    got = dict(L=sp[0], G1=sp[1], STEP=sp[2], K=sp[3],
               ctrl={1: sp[4], 2: sp[5], 3: sp[6], 4: sp[7]})
    for key, want in (("L", p["L"]), ("G1", p["G1"]), ("STEP", p["delta"]), ("K", p["grad_cnt"])):
        if got[key] != want:
            diff.append(f"参数 {key}: 预期 {want} / 实际 {got[key]}")
    for b in ("1", "2", "3", "4"):
        if got["ctrl"][int(b)] != p["ctrl"][b]:
            diff.append(f"控制线 第{b}批: 预期 {p['ctrl'][b]} / 实际 {got['ctrl'][int(b)]}")

    # ---------- 1. 计划级 ----------
    actual_plans = {}
    for pid, sid, batch, cat, jr, init in con.execute(
            "SELECT plan_id, school_id, batch, category, junior_id, init_quota"
            "  FROM plan ORDER BY plan_id"):
        tin = con.execute(
            "SELECT IFNULL(SUM(amount),0) FROM transfer_log WHERE to_plan_id=? AND run_id=?",
            (pid, run_id)).fetchone()[0]
        cnt, mins = con.execute(
            "SELECT COUNT(*), MIN(total_score) FROM admission WHERE plan_id=? AND run_id=?",
            (pid, run_id)).fetchone()
        last = con.execute(
            "SELECT student_id, total_score, vol_no, seq_no FROM admission"
            " WHERE plan_id=? AND run_id=? ORDER BY seq_no DESC LIMIT 1", (pid, run_id)).fetchone()
        actual_plans[plan_name(sid, batch, cat, jr)] = dict(
            init=init, **{"in": tin}, eff=init + tin, admitted=cnt,
            remain=init + tin - cnt, min_score=mins if cnt else None,
            last=None if last is None else dict(
                student_id=last[0], score=last[1], vol=last[2], seq=last[3]))

    exp_plan_names = {q["plan"] for q in exp["plans"]}
    for q in exp["plans"]:
        name = q["plan"]
        act = actual_plans.get(name)
        if act is None:
            diff.append(f"计划 {name}: 预期存在 / 实际不存在")
            continue
        for k in ("init", "in", "eff", "admitted", "remain", "min_score"):
            if q[k] != act[k]:
                diff.append(f"计划 {name}.{k}: 预期 {q[k]} / 实际 {act[k]}")
        if (q["last"] or None) != (act["last"] or None):
            diff.append(f"计划 {name}.末位考生: 预期 {q['last']} / 实际 {act['last']}")
    for name in sorted(set(actual_plans) - exp_plan_names):
        diff.append(f"计划 {name}: 预期不存在 / 实际存在")

    # ---------- 2. 录取明细 ----------
    def key(d):
        return (d["student_id"], d["plan"], d["batch"], d["vol"], d["seq"])

    actual_adm = {
        key(dict(student_id=r[0], plan=plan_name(r[1], r[2], r[3], r[4]),
                 batch=r[2], vol=r[5], seq=r[6]))
        for r in con.execute(
            "SELECT a.student_id, p.school_id, p.batch, p.category, p.junior_id,"
            "       a.vol_no, a.seq_no"
            "  FROM admission a JOIN plan p ON p.plan_id = a.plan_id"
            " WHERE a.run_id=?", (run_id,))
    }
    exp_adm = {key(d) for d in exp["admissions"]}
    for d in sorted(exp_adm - actual_adm):
        diff.append(f"录取明细缺失: {d}")
    for d in sorted(actual_adm - exp_adm):
        diff.append(f"录取明细多余: {d}")

    # ---------- 3. 结转 ----------
    actual_tr = set()
    for r in con.execute(
            "SELECT t.amount, t.school_id, f.school_id, f.batch, f.category, f.junior_id,"
            "       o.school_id, o.batch, o.category, o.junior_id"
            "  FROM transfer_log t"
            "  JOIN plan f ON f.plan_id = t.from_plan_id"
            "  JOIN plan o ON o.plan_id = t.to_plan_id"
            " WHERE t.run_id=?", (run_id,)):
        actual_tr.add((r[1], plan_name(r[2], r[3], r[4], r[5]),
                       plan_name(r[6], r[7], r[8], r[9]), r[0]))
    exp_tr = {(d["school"], d["from"], d["to"], d["amount"]) for d in exp["transfers"]}
    for d in sorted(exp_tr - actual_tr):
        diff.append(f"结转缺失: {d}")
    for d in sorted(actual_tr - exp_tr):
        diff.append(f"结转多余: {d}")

    # ---------- 4. 总量与未录取 ----------
    adm_n = len(actual_adm)
    if adm_n != exp["admitted_count"]:
        diff.append(f"录取人数: 预期 {exp['admitted_count']} / 实际 {adm_n}")

    left = []
    for sid, score in con.execute(
            "SELECT s.student_id, s.total_score FROM student s"
            " WHERE NOT EXISTS (SELECT 1 FROM admission a"
            "                    WHERE a.student_id=s.student_id AND a.run_id=?)"
            " ORDER BY s.student_id", (run_id,)):
        # 原因码优先取投档日志里最早一条 REJECT（说明书：主原因取最早一条）
        hit = con.execute(
            "SELECT reason_code FROM bid_log WHERE run_id=? AND student_id=?"
            "   AND action='REJECT' AND reason_code IS NOT NULL ORDER BY log_id LIMIT 1",
            (run_id, sid)).fetchone()
        if hit:
            reason = hit[0]
        else:
            reason = "N-01" if score < got["L"] else "N-10"
        left.append(dict(student_id=sid, reason=reason))
    exp_left = sorted(exp["unrecruited"], key=lambda d: d["student_id"])
    if left != exp_left:
        diff.append(f"未录取: 预期 {exp_left} / 实际 {left}")
    return diff


def main(argv: list[str] | None = None) -> int:
    # pytest 会往 sys.argv 里塞 -q 之类的参数，所以只认以 .json 结尾的那个
    argv = sys.argv[1:] if argv is None else argv
    name = next((a for a in argv if a.endswith(".json")), EXPECT_PATH.name)
    expect_path = EXPECT_DIR / pathlib.Path(name).name
    if not expect_path.exists():
        print(f"[err ] 找不到人工预期文件 {expect_path}")
        return 1
    if not DB_PATH.exists():
        print(f"[err ] 找不到数据库 {DB_PATH}")
        return 1

    expect = json.loads(expect_path.read_text(encoding="utf-8"))
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA foreign_keys = ON")
    try:
        run = con.execute(
            "SELECT run_id, year, ver FROM sim_run ORDER BY run_id DESC LIMIT 1").fetchone()
        if run is None:
            print("[err ] 库里没有运行记录，先跑 engine\\batch.py")
            return 1
        run_id, year, ver = run
        diff = compare(con, run_id, expect)
    finally:
        con.close()

    exp = expect["expected"]
    print(f"[info] 对比运行 run_id={run_id}（{year}-V{ver}）与 {expect_path.name}")
    print(f"[info] 人工预期：录取 {exp['admitted_count']} 人、"
          f"{len(exp['plans'])} 个计划、{len(exp['transfers'])} 笔结转\n")
    if not diff:
        print("[PASS] 逐格对比无差异：计划级、录取明细、结转、未录取全部一致")
        return 0
    print(f"[FAIL] 发现 {len(diff)} 处差异：")
    for line in diff:
        print(f"  - {line}")
    return 1


if __name__ == "__main__":
    sys.exit(main())