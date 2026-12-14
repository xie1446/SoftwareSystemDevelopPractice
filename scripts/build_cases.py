# -*- coding: utf-8 -*-
"""构造两个高分滑档案例（任务书必做功能 5），并逐条核对人工预期。

案例集不是运行库：写到 data/case_slide.db，schema 仍执行 sql/schema.sql。
规模：2 所初中 / 3 所高中 / 20 名考生。只构造统招批次（三批、四批），
不设名额分配子计划，目的是把“同梯度内志愿顺序”单独暴露出来；
因此本库只用于案例演示，不作为计划切分验收数据（P-11 会给出警告）。

人工预期（先写死，再跑系统比对）：
  E1 批次滑档后仍被录取：S05 715，三批 v1 报 A、v2 报 B，两个计划都已满（N-07），
     四批 v1 报 C 被录取。
  E2 同梯度低分先录、高分后落：S06 710 三批 v1 报 B 被录取；S05 715 三批 v2 报 B 落选。
  E3 全批次未录取：S03 725 只填 A 一个志愿，A 仅 1 个名额被 S01 735 占满，N-08，无保底。
"""
from __future__ import annotations

import json
import pathlib
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.batch import run_engine  # noqa: E402
from engine.reason import judge  # noqa: E402

DB = ROOT / "data" / "case_slide.db"

# student_id: (score, junior, tie_no, volunteers[(batch, vol_no, school)])
STUDENTS = {
    "S01": (735, "J1", 1, [(3, 1, "A")]),
    "S02": (730, "J2", 1, [(3, 1, "B")]),
    "S03": (725, "J1", 1, [(3, 1, "A")]),
    "S04": (720, "J2", 1, [(3, 1, "B")]),
    "S05": (715, "J1", 1, [(3, 1, "A"), (3, 2, "B"), (4, 1, "C")]),
    "S06": (710, "J2", 1, [(3, 1, "B")]),
    "S07": (705, "J1", 1, [(3, 1, "B")]),
    "S08": (700, "J2", 1, [(3, 1, "B")]),
    "S09": (695, "J1", 1, [(3, 1, "B")]),
    "S10": (690, "J2", 1, [(3, 1, "B"), (4, 1, "C")]),
    "S11": (685, "J1", 1, [(4, 1, "C")]),
    "S12": (680, "J2", 2, [(4, 1, "C")]),
    "S13": (675, "J1", 1, [(4, 1, "C")]),
    "S14": (670, "J2", 1, [(4, 1, "C")]),
    "S15": (665, "J1", 1, [(4, 1, "C")]),
    "S16": (660, "J2", 1, [(4, 1, "C")]),
    "S17": (700, "J1", 2, [(4, 1, "C")]),
    "S18": (695, "J2", 2, [(4, 1, "C")]),
    "S19": (685, "J2", 2, [(4, 1, "C")]),
    "S20": (680, "J1", 1, [(4, 1, "C")]),
}

# 人工预期：录取 = {考生: (计划号, 顺序号)}；计划号按插入顺序 A=1,B=2,C=3
EXPECT_ADMIT = {
    "S01": (1, 1),
    "S02": (2, 1), "S04": (2, 2), "S06": (2, 3), "S07": (2, 4), "S08": (2, 5), "S09": (2, 6),
    "S05": (3, 1), "S17": (3, 2), "S18": (3, 3), "S10": (3, 4), "S11": (3, 5), "S19": (3, 6),
}
EXPECT_REASON = {
    "S03": "N-08", "S12": "N-08", "S20": "N-08",
    "S13": "N-07", "S14": "N-07", "S15": "N-07", "S16": "N-07",
}


def build() -> None:
    DB.parent.mkdir(parents=True, exist_ok=True)
    if DB.exists():
        DB.unlink()
    con = sqlite3.connect(DB)
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript((ROOT / "sql" / "schema.sql").read_text(encoding="utf-8"))
    con.execute(
        "INSERT INTO sys_version (year, ver, base_l, base_g1, grad_step, grad_cnt,"
        " ctrl_b1, ctrl_b2, ctrl_b3, ctrl_b4, zz_rate, p2_rate, seed, scale_cfg, status, remark)"
        " VALUES (2027,1,600,720,40,3,650,620,600,600,10,50,2027,?,1,?)",
        (json.dumps({"students": 20, "high": 3, "juniors": 2}, ensure_ascii=False), "滑档案例集"))
    con.executemany(
        "INSERT INTO school (school_id, school_name, school_type, district, status)"
        " VALUES (?,?, 'J', '案例区', 1)", [("J1", "案例初中一"), ("J2", "案例初中二")])
    con.executemany(
        "INSERT INTO school (school_id, school_name, school_type, district, recv_batch,"
        " zz_flag, total_quota, status) VALUES (?,?, 'H', '案例区', ?, 0, ?, 1)",
        [("A", "甲高中", 3, 1), ("B", "乙高中", 3, 6), ("C", "丙高中", 4, 6)])
    con.executemany(
        "INSERT INTO plan (year, ver, school_id, batch, category, junior_id, init_quota, ctrl_line)"
        " VALUES (2027,1,?,?, 'TK', NULL, ?, ?)",
        [("A", 3, 1, 720), ("B", 3, 6, 600), ("C", 4, 6, 600)])
    con.executemany(
        "INSERT INTO student (student_id, name, junior_id, total_score, tie_no, year, ver, status)"
        " VALUES (?,?,?,?,?,2027,1,1)",
        [(sid, f"案例生{sid}", j, score, tie) for sid, (score, j, tie, _v) in STUDENTS.items()])
    con.executemany(
        "INSERT INTO volunteer (student_id, batch, vol_no, school_id, valid_flag)"
        " VALUES (?,?,?,?,1)",
        [(sid, b, v, s) for sid, (_sc, _j, _t, vols) in STUDENTS.items() for b, v, s in vols])
    con.commit()
    con.close()


def verify() -> dict:
    con = sqlite3.connect(DB)
    con.execute("PRAGMA foreign_keys=ON")
    con.row_factory = sqlite3.Row
    for t in ("admission", "bid_log", "transfer_log", "sim_run"):
        con.execute(f"DELETE FROM {t}")
    res = run_engine(con, year=2027, ver=1, run_code="2027-V1-CASE", oper="滑档案例")
    con.commit()
    assert res["ok"], res.get("precheck")

    admit = {r["student_id"]: (r["plan_id"], r["seq_no"]) for r in con.execute(
        "SELECT student_id, plan_id, seq_no FROM admission WHERE run_id=?", (res["run_id"],))}
    reasons = {}
    for sid in STUDENTS:
        if sid not in admit:
            reasons[sid] = judge(con, res["run_id"], sid)

    lines = ["# 高分滑档案例（E1 / E2 / E3）", "",
             "数据：`data/case_slide.db`，2 所初中 / 3 所高中 / 20 名考生，"
             "2027-V1，L=600、G1=720、Δ=40。", "",
             "## 人工预期 vs 系统结果", "",
             "| 案例 | 考生 | 分数 | 预期 | 系统结果 | 判定 |", "| :-- | :-- | --: | :-- | :-- | :-- |"]
    checks = []

    def add(case, sid, expect_text, actual_text, ok):
        lines.append(f"| {case} | {sid} | {STUDENTS[sid][0]} | {expect_text} | {actual_text} | "
                     f"{'PASS' if ok else 'FAIL'} |")
        checks.append(ok)

    a = admit.get("S05")
    add("E1 批次滑档后录取", "S05", "三批落选、四批 C 录取",
        f"计划 {a[0]} 顺序号 {a[1]}" if a else "未录取", a == (3, 1))
    b = admit.get("S06")
    add("E2 低分先录", "S06", "三批 B 录取", f"计划 {b[0]} 顺序号 {b[1]}" if b else "未录取",
        b == (2, 3))
    add("E2 高分后落", "S05", "三批 B 落选", "三批无录取" if "S05" in reasons or a and a[0] == 3 else "异常",
        a is not None and a[0] == 3)
    add("E3 全批滑档", "S03", "未录取，主原因 N-08",
        f"未录取，{reasons.get('S03')}" if "S03" in reasons else "已录取",
        reasons.get("S03") == "N-08")

    for sid, code in EXPECT_REASON.items():
        add("原因码", sid, code, reasons.get(sid, "已录取"), reasons.get(sid) == code)
    for sid, want in EXPECT_ADMIT.items():
        got = admit.get(sid)
        add("录取明细", sid, f"计划 {want[0]} 顺序号 {want[1]}",
            f"计划 {got[0]} 顺序号 {got[1]}" if got else "未录取", got == want)

    lines += ["", "## 关键结论", "",
              "- E2：同一梯度（680—719）内，S06（710，三批志愿 1 报 B）先占名额，"
              "S05（715，三批志愿 2 报 B）在志愿 2 轮次面对已满的 B，记 N-07。",
              "- E1：S05 三批两个志愿都因目标计划在前序轮次已满记 N-07，四批 C 志愿 1 录取。",
              "- E3：S03（725）只填 A 一个志愿，A 仅 1 个名额且被 S01（735）同轮次先占，记 N-08，"
              "四批无保底志愿，全部批次结束仍未录取。", "",
              f"系统汇总：录取 {res['admitted']} 人 / 计划 {res['totals']['plans']} 条 / "
              f"有效名额 {res['totals']['eff']} / 余额 {res['totals']['remain']}；"
              f"断言 {sum(1 for c in res['checks'] if c['ok'])}/{len(res['checks'])} PASS。"]
    (ROOT / "docs" / "滑档案例.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("\n".join(lines))
    con.close()
    return {"ok": all(checks), "admitted": res["admitted"], "checks": len(checks)}


if __name__ == "__main__":
    build()
    out = verify()
    print(json.dumps({"all_pass": out["ok"], "admitted": out["admitted"],
                      "cases": out["checks"]}, ensure_ascii=False))
    sys.exit(0 if out["ok"] else 1)