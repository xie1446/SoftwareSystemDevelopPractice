# -*- coding: utf-8 -*-
"""构造两个高分滑档案例（任务书必做功能 5），并逐条核对人工预期。

案例集不是运行库：写到 data/case_slide.db，schema 仍执行 sql/schema.sql。
规模：2 所初中 / 3 所高中 / 20 名考生。只构造统招批次（三批、四批），
不设名额分配子计划，目的是把“同梯度内志愿顺序”单独暴露出来；
因此本库只用于案例演示，不作为计划切分验收数据（P-11 会给出非阻塞警告）。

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
from engine.precheck import data_hash  # noqa: E402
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


def build(db_path: pathlib.Path | str | None = None) -> None:
    target = pathlib.Path(db_path) if db_path is not None else DB
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        target.unlink()
    con = sqlite3.connect(target)
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript((ROOT / "sql" / "schema.sql").read_text(encoding="utf-8"))
    con.execute(
        "INSERT INTO sys_version (year, ver, base_l, base_g1, grad_step, grad_cnt,"
        " ctrl_b1, ctrl_b2, ctrl_b3, ctrl_b4, zz_rate, p2_rate, seed, scale_cfg, status, remark)"
        " VALUES (2027,1,600,720,40,3,600,600,600,600,10,50,2027,?,1,?)",
        (None, "滑档案例集"))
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
        [("A", 3, 1, 600), ("B", 3, 6, 600), ("C", 4, 6, 600)])
    con.executemany(
        "INSERT INTO student (student_id, name, junior_id, total_score, tie_no, year, ver, status)"
        " VALUES (?,?,?,?,?,2027,1,1)",
        [(sid, f"案例生{sid}", j, score, tie) for sid, (score, j, tie, _v) in STUDENTS.items()])
    con.executemany(
        "INSERT INTO volunteer (student_id, batch, vol_no, school_id, valid_flag)"
        " VALUES (?,?,?,?,1)",
        [(sid, b, v, s) for sid, (_sc, _j, _t, vols) in STUDENTS.items() for b, v, s in vols])
    con.execute(
        "UPDATE sys_version SET data_hash=? WHERE year=2027 AND ver=1",
        (data_hash(con, 2027, 1),))
    con.commit()
    con.close()


# 两组对照实验定义：仅调整目标考生志愿，其余考生分数、志愿与计划完全不变
CONTRAST_CASES = [
    {
        "id": "S05_ADJUST",
        "title": "对照实验 1：S05（715 分）将 B 校调整为第三批第一志愿",
        "student_id": "S05",
        "desc": "原志愿三批 v1=A、v2=B、四批 v1=C，在第二梯度因志愿序落后于 S06(710) 而滑档至四批 C 校；调整后三批 v1=B、v2=A、四批 v1=C。",
        "new_volunteers": [(3, 1, "B"), (3, 2, "A"), (4, 1, "C")],
        "expect_school": "B",
        "expect_batch": 3,
        "expect_vol": 1,
    },
    {
        "id": "S03_RESCUE",
        "title": "对照实验 2：S03（725 分）增加 B 校作为第三批第二志愿",
        "student_id": "S03",
        "desc": "原志愿仅填三批 v1=A，因同轮次不敌 S01(735) 记 N-08 且无保底志愿导致全批落选；调整后三批 v1=A、v2=B，凭借第一梯度(≥720)优先于第二梯度录取 B 校。",
        "new_volunteers": [(3, 1, "A"), (3, 2, "B")],
        "expect_school": "B",
        "expect_batch": 3,
        "expect_vol": 2,
    },
]


def _snapshot_state(con: sqlite3.Connection, run_id: int) -> tuple[dict, dict, dict]:
    admit = {
        r["student_id"]: dict(r)
        for r in con.execute(
            "SELECT a.student_id, s.total_score, a.plan_id, p.school_id, sc.school_name,"
            " a.batch, a.grad_no, a.vol_no, a.seq_no"
            " FROM admission a"
            " JOIN student s ON s.student_id=a.student_id"
            " JOIN plan p ON p.plan_id=a.plan_id"
            " JOIN school sc ON sc.school_id=p.school_id"
            " WHERE a.run_id=?", (run_id,))
    }
    reasons = {
        sid: judge(con, run_id, sid)
        for sid in STUDENTS if sid not in admit
    }
    summary = {
        (r["school_id"], r["batch"]): dict(r)
        for r in con.execute(
            "SELECT school_id, batch, eff_quota, admitted, remain, min_score, last_student, last_score"
            " FROM v_result_summary ORDER BY school_id, batch")
    }
    return admit, reasons, summary


def run_contrast_experiment(case: dict) -> dict:
    """在内存副本上执行一次高分滑档对照实验，返回修改前后的完整比对报告（不改动主案例库）。"""
    src = sqlite3.connect(DB)
    mem = sqlite3.connect(":memory:")
    src.backup(mem)
    src.close()
    mem.execute("PRAGMA foreign_keys=ON")
    mem.row_factory = sqlite3.Row
    try:
        # 基准运行
        for t in ("admission", "bid_log", "transfer_log", "sim_run"):
            mem.execute(f"DELETE FROM {t}")
        base_res = run_engine(mem, year=2027, ver=1, run_code=f"BASE-{case['id']}", oper="对照基准")
        assert base_res["ok"], base_res.get("precheck")
        before_adm, before_reasons, before_sum = _snapshot_state(mem, base_res["run_id"])
        before_vols = [(r[0], r[1], r[2]) for r in mem.execute(
            "SELECT batch, vol_no, school_id FROM volunteer WHERE student_id=? ORDER BY batch, vol_no",
            (case["student_id"],))]

        # 仅改目标考生志愿后在同库清运行表重跑
        for t in ("admission", "bid_log", "transfer_log", "sim_run"):
            mem.execute(f"DELETE FROM {t}")
        mem.execute("DELETE FROM volunteer WHERE student_id=?", (case["student_id"],))
        mem.executemany(
            "INSERT INTO volunteer (student_id, batch, vol_no, school_id, valid_flag) VALUES (?,?,?,?,1)",
            [(case["student_id"], b, v, s) for b, v, s in case["new_volunteers"]],
        )
        exp_res = run_engine(mem, year=2027, ver=1, run_code=f"EXP-{case['id']}", oper=case["title"])
        assert exp_res["ok"], exp_res.get("precheck")
        after_adm, after_reasons, after_sum = _snapshot_state(mem, exp_res["run_id"])

        changed = []
        for sid in sorted(STUDENTS):
            b, a = before_adm.get(sid), after_adm.get(sid)
            if (b or {}).get("plan_id") != (a or {}).get("plan_id") or \
                    (b or {}).get("seq_no") != (a or {}).get("seq_no"):
                changed.append({
                    "student_id": sid,
                    "score": STUDENTS[sid][0],
                    "before": f"第{b['batch']}批 {b['school_id']} 校（志愿{b['vol_no']}，序{b['seq_no']}）" if b else f"未录取（{before_reasons[sid]}）",
                    "after": f"第{a['batch']}批 {a['school_id']} 校（志愿{a['vol_no']}，序{a['seq_no']}）" if a else f"未录取（{after_reasons[sid]}）",
                })

        sum_diff = []
        for key in sorted(set(before_sum) | set(after_sum)):
            bs, as_ = before_sum[key], after_sum[key]
            if (bs["admitted"], bs["min_score"], bs["last_student"], bs["last_score"]) != \
                    (as_["admitted"], as_["min_score"], as_["last_student"], as_["last_score"]):
                sum_diff.append({"school_id": key[0], "batch": key[1], "before": bs, "after": as_})

        target_after = after_adm.get(case["student_id"])
        ok = (
            target_after is not None
            and target_after["school_id"] == case["expect_school"]
            and target_after["batch"] == case["expect_batch"]
            and target_after["vol_no"] == case["expect_vol"]
            and all(c["ok"] for c in exp_res["checks"])
        )
        return {
            "case": case,
            "ok": ok,
            "before_vols": before_vols,
            "after_vols": case["new_volunteers"],
            "before_target": before_adm.get(case["student_id"]),
            "before_reason": before_reasons.get(case["student_id"]),
            "after_target": target_after,
            "after_reason": after_reasons.get(case["student_id"]),
            "changed_students": changed,
            "summary_diff": sum_diff,
            "checks": exp_res["checks"],
            "total_admitted": exp_res["admitted"],
        }
    finally:
        mem.close()


def _fmt_vols(vols: list[tuple[int, int, str]]) -> str:
    return "、".join(f"第{b}批志愿{v}→{s}校" for b, v, s in vols)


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

    lines = ["# 高分滑档案例与对照实验报告（E1 / E2 / E3）", "",
             "数据：`data/case_slide.db`，2 所初中 / 3 所高中（A 校 1 名额、B 校 6 名额、C 校 6 名额）/ 20 名考生，"
             "2027-V1，L=600、G1=720、Δ=40。", "",
             "## 一、基准投档：人工预期 vs 系统结果", "",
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

    lines += ["", "## 二、基准案例关键结论", "",
              "- E2：同一梯度（680—719）内，S06（710，三批志愿 1 报 B）先占名额，"
              "S05（715，三批志愿 2 报 B）在志愿 2 轮次面对已满的 B，记 N-07。",
              "- E1：S05 三批两个志愿都因目标计划在前序轮次已满记 N-07，四批 C 志愿 1 录取。",
              "- E3：S03（725）只填 A 一个志愿，A 仅 1 个名额且被 S01（735）同轮次先占，记 N-08，"
              "四批无保底志愿，全部批次结束仍未录取。", "",
              f"基准汇总：录取 {res['admitted']} 人 / 计划 {res['totals']['plans']} 条 / "
              f"有效名额 {res['totals']['eff']} / 余额 {res['totals']['remain']}；"
              f"断言 {sum(1 for c in res['checks'] if c['ok'])}/{len(res['checks'])} PASS。"]

    # 案例库交付状态：报告已生成，清空基准运行明细并刷新 data_hash，保证无 P-08/P-12 干扰
    for t in ("admission", "bid_log", "transfer_log", "sim_run"):
        con.execute(f"DELETE FROM {t}")
    con.execute(
        "UPDATE sys_version SET data_hash=? WHERE year=2027 AND ver=1",
        (data_hash(con, 2027, 1),))
    con.commit()
    con.close()

    # ---------- 三、调整志愿前后对照实验（仅修改单个考生志愿，重跑验证） ----------
    lines += ["", "## 三、调整志愿前后对照实验（系统实测）", "",
              "以下两组实验均在 `data/case_slide.db` 的独立副本上执行，只修改目标考生的志愿，"
              "其余 19 名考生成绩、志愿与学校计划完全保持不变。"]

    contrast_results = []
    for case in CONTRAST_CASES:
        cr = run_contrast_experiment(case)
        contrast_results.append(cr)
        checks.append(cr["ok"])
        bt = cr["before_target"]
        at = cr["after_target"]
        before_desc = (f"第 {bt['batch']} 批 {bt['school_id']} 校（志愿 {bt['vol_no']}，顺序号 {bt['seq_no']}）"
                       if bt else f"全部批次未录取（主原因 {cr['before_reason']}）")
        after_desc = (f"第 {at['batch']} 批 {at['school_id']} 校（志愿 {at['vol_no']}，顺序号 {at['seq_no']}，梯度 {at['grad_no']}）"
                      if at else f"全部批次未录取（主原因 {cr['after_reason']}）")
        pass_cnt = sum(1 for c in cr["checks"] if c["ok"])

        lines += [
            "",
            f"### {case['title']}",
            "",
            f"- **实验说明**：{case['desc']}",
            f"- **修改前志愿**：{_fmt_vols(cr['before_vols'])}",
            f"- **修改后志愿**：{_fmt_vols(cr['after_vols'])}",
            f"- **原录取结果**：{before_desc}",
            f"- **实验新结果**：{after_desc}（判定：**{'PASS' if cr['ok'] else 'FAIL'}**，C1—C5 断言 {pass_cnt}/{len(cr['checks'])} PASS）",
            "",
            "#### 受影响考生对照表（共 %d 人发生变化）" % len(cr["changed_students"]),
            "",
            "| 考生 | 分数 | 调整前去向 | 调整后去向 |",
            "| :-- | --: | :-- | :-- |",
        ]
        for ch in cr["changed_students"]:
            lines.append(f"| {ch['student_id']} | {ch['score']} | {ch['before']} | {ch['after']} |")

        if cr["summary_diff"]:
            lines += [
                "",
                "#### 学校 × 批次录取线与末位考生变化",
                "",
                "| 学校 | 批次 | 调整前（最低分 / 末位考生） | 调整后（最低分 / 末位考生） |",
                "| :-- | --: | :-- | :-- |",
            ]
            for sd in cr["summary_diff"]:
                bs, as_ = sd["before"], sd["after"]
                lines.append(
                    f"| {sd['school_id']} | 第{sd['batch']}批 | "
                    f"{bs['min_score']} / {bs['last_student']}({bs['last_score']}) | "
                    f"{as_['min_score']} / {as_['last_student']}({as_['last_score']}) |"
                )

    (ROOT / "docs" / "滑档案例.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("\n".join(lines))
    return {
        "ok": all(checks),
        "admitted": res["admitted"],
        "checks": len(checks),
        "contrasts": [{"id": c["case"]["id"], "ok": c["ok"], "changed": len(c["changed_students"])}
                      for c in contrast_results],
    }


if __name__ == "__main__":
    build()
    out = verify()
    print(json.dumps({"all_pass": out["ok"], "admitted": out["admitted"],
                      "cases": out["checks"]}, ensure_ascii=False))
    sys.exit(0 if out["ok"] else 1)