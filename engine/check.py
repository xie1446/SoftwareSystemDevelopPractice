# -*- coding: utf-8 -*-
"""运行结果的五条守恒断言 C1—C5（阶段一 5.6 定义，说明书 5.12 落地）。

C1 一人一次      同一考生在一次运行里最多一条录取
C2 不超有效名额  录取数 ≤ 初始 + 转入，且计划内顺序号从 1 连续
C3 录取合法      每条录取都能对上一条有效志愿，且分数、资格、初中、梯度档都合规
C4 名额守恒      计划级 / 校级 / 批次级三级对账，一侧取明细重算、一侧取视图与运行期快照
C5 汇总 = 明细   v_result_summary 逐格与明细重算一致

用法（工程根目录）：
    & ".venv\\Scripts\\python.exe" engine\\check.py
任何一条不成立，打印 FAIL 并以退出码 1 结束；engine/batch.py 在收尾时也会调 verify()，
失败就把 sim_run.status 置为 3（失败）。

对账口径（重要）：C4 的两侧必须来自相互独立的数据。
  - 一侧：明细重算 —— plan.init_quota、admission 条数、transfer_log 流水
  - 另一侧：v_plan_quota 视图，以及运行期账本留下的快照 transfer_log.from_remain
自己减自己的式子恒成立，不算校验，所以本文件不再出现「init+tin-tout == adm+remain-tout」
这类两边同源的写法。
"""
from __future__ import annotations

import pathlib
import sqlite3
import sys
try:                       # GBK 控制台下特殊字符不应让程序崩掉
    sys.stdout.reconfigure(errors="replace")
except Exception:          # 已重定向或老版本解释器时忽略
    pass

from dataclasses import dataclass

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.candidate import grad_of          # noqa: E402

DB_PATH = ROOT / "data" / "zk_sim.db"
BATCH_CAP = {1: 1, 2: 3, 3: 6, 4: 6}


@dataclass
class Result:
    code: str
    title: str
    ok: bool
    detail: str


def _q(con: sqlite3.Connection, sql: str, params=()) -> list[sqlite3.Row]:
    """按列名取行；用完把 row_factory 还原，免得污染调用方的连接。"""
    old = con.row_factory
    con.row_factory = sqlite3.Row
    try:
        return con.execute(sql, params).fetchall()
    finally:
        con.row_factory = old


def _one(con: sqlite3.Connection, sql: str, params=()):
    row = con.execute(sql, params).fetchone()
    return (row[0] if row else None) or 0


# ---------------------------------------------------------------- 账本
LEDGER_SQL = """
SELECT p.plan_id, p.school_id, p.batch, p.category, p.junior_id,
       p.init_quota, p.ctrl_line,
       IFNULL(tin.amt,  0) AS tin,
       IFNULL(tout.amt, 0) AS tout,
       IFNULL(adm.cnt,  0) AS adm
  FROM plan p
  JOIN sim_run r ON r.run_id=:r AND r.year=p.year AND r.ver=p.ver
  LEFT JOIN (SELECT to_plan_id   AS pid, SUM(amount) AS amt
               FROM transfer_log WHERE run_id = :r GROUP BY to_plan_id)   tin  ON tin.pid  = p.plan_id
  LEFT JOIN (SELECT from_plan_id AS pid, SUM(amount) AS amt
               FROM transfer_log WHERE run_id = :r GROUP BY from_plan_id) tout ON tout.pid = p.plan_id
  LEFT JOIN (SELECT plan_id      AS pid, COUNT(*)    AS cnt
               FROM admission    WHERE run_id = :r GROUP BY plan_id)      adm  ON adm.pid  = p.plan_id
 ORDER BY p.plan_id
"""


def _ledger(con, run_id) -> dict[int, dict]:
    out = {}
    for r in _q(con, LEDGER_SQL, {"r": run_id}):
        d = dict(r)
        d["eff"] = d["init_quota"] + d["tin"]
        d["booked"] = d["eff"] - d["adm"]              # 账面余（未扣转出）
        d["after"] = d["booked"] - d["tout"]           # 转出后余
        out[d["plan_id"]] = d
    return out


# ---------------------------------------------------------------- C1
def check_c1(con, run_id) -> Result:
    rows = _one(con, "SELECT COUNT(*) FROM admission WHERE run_id=?", (run_id,))
    people = _one(con, "SELECT COUNT(DISTINCT student_id) FROM admission WHERE run_id=?", (run_id,))
    return Result("C1", "一人一次：同一考生最多一条录取",
                  rows == people, f"明细 {rows} 条 = {people} 人")


# ---------------------------------------------------------------- C2
def check_c2(con, run_id, led) -> Result:
    over = [(p["school_id"], p["batch"], p["adm"], p["eff"])
            for p in led.values() if p["adm"] > p["eff"]]
    gaps = []
    for pid in led:
        seqs = [r[0] for r in _q(
            con, "SELECT seq_no FROM admission WHERE run_id=? AND plan_id=? ORDER BY seq_no",
            (run_id, pid))]
        if seqs != list(range(1, len(seqs) + 1)):
            gaps.append(f"计划 {pid} 顺序号 {seqs}")
    ok = not over and not gaps
    detail = (f"{len(led)} 个计划：录取数 ≤ 有效名额，顺序号连续 1…n" if ok else
              "超额：" + "、".join(f"{s}-B{b}({a}/{e})" for s, b, a, e in over) +
              "；断号：" + "；".join(gaps))
    return Result("C2", "不超有效名额：录取数 ≤ 初始 + 转入，顺序号连续", ok, detail)


# ---------------------------------------------------------------- C3
ADM_SQL = """
SELECT a.student_id, a.batch, a.vol_no, a.plan_id, a.grad_no,
       a.total_score, a.tie_no,
       r.year AS run_year, r.ver AS run_ver, s.year AS student_year, s.ver AS student_ver,
       p.year AS plan_year, p.ver AS plan_ver,
       p.school_id, p.category, p.junior_id, p.ctrl_line,
       s.total_score AS s_score, s.tie_no AS s_tie, s.junior_id AS s_junior,
       v.vol_no AS v_no, v.valid_flag,
       z.qual_status,
       sv.base_l, sv.base_g1, sv.grad_step, sv.grad_cnt,
       sv.ctrl_b1, sv.ctrl_b2, sv.ctrl_b3, sv.ctrl_b4
  FROM admission a
  JOIN sim_run     r  ON r.run_id = a.run_id
  JOIN plan        p  ON p.plan_id = a.plan_id
  JOIN student     s  ON s.student_id = a.student_id
  JOIN sys_version sv ON sv.year = p.year AND sv.ver = p.ver
  LEFT JOIN volunteer v
         ON v.student_id = a.student_id AND v.batch = a.batch
        AND v.vol_no = a.vol_no AND v.school_id = p.school_id
  LEFT JOIN zz_qualification z
         ON z.student_id = a.student_id AND z.school_id = p.school_id
 WHERE a.run_id = :r
 ORDER BY a.student_id
"""


def check_c3(con, run_id) -> Result:
    bad: list[str] = []
    rows = _q(con, ADM_SQL, {"r": run_id})
    for r in rows:
        d = dict(r)
        tag = f"{d['student_id']}->{d['school_id']}-B{d['batch']}"
        # 不在 JOIN 中过滤异常录取，否则错版记录会直接漏检。
        scope = (d["run_year"], d["run_ver"])
        if (d["student_year"], d["student_ver"]) != scope:
            bad.append(f"{tag} 考生年度或版本与运行不一致")
        if (d["plan_year"], d["plan_ver"]) != scope:
            bad.append(f"{tag} 计划年度或版本与运行不一致")
        if d["v_no"] is None:
            bad.append(f"{tag} 无对应志愿")                       # 志愿不存在
            continue
        if d["valid_flag"] != 1:
            bad.append(f"{tag} 志愿无效")
        if d["vol_no"] > BATCH_CAP.get(d["batch"], 6):
            bad.append(f"{tag} 志愿序号 {d['vol_no']} 超上限")
        if d["total_score"] < d["base_l"]:
            bad.append(f"{tag} {d['total_score']} < L {d['base_l']}")
        # R-PL-07 / R-GR-05：一二批按计划控制线（未设置取 L），三四批仅按 L；不再校验隐式批次控制线
        if d["batch"] in (1, 2):
            eff_ctrl = max(d["base_l"], d["ctrl_line"] if d["ctrl_line"] is not None else d["base_l"])
        else:
            eff_ctrl = d["base_l"]
        if d["total_score"] < eff_ctrl:
            bad.append(f"{tag} {d['total_score']} < 有效控制线 {eff_ctrl}")
        if d["batch"] == 2 and d["s_junior"] != d["junior_id"]:
            bad.append(f"{tag} 初中 {d['s_junior']} 不占 {d['junior_id']} 的名额")
        if d["batch"] == 1 and d["qual_status"] != 1:
            bad.append(f"{tag} 无自招资格")
        g = grad_of(d["total_score"], d["base_l"], d["base_g1"], d["grad_step"])
        if g is None or g != d["grad_no"]:
            bad.append(f"{tag} 梯度档 {d['grad_no']} 与分数 {d['total_score']} 不符（应 {g}）")
        if d["grad_no"] > d["grad_cnt"] + 1:
            bad.append(f"{tag} 梯度档 {d['grad_no']} 超出 {d['grad_cnt']} 档")
        if (d["total_score"], d["tie_no"]) != (d["s_score"], d["s_tie"]):
            bad.append(f"{tag} 分数/同分序号快照与考生表不一致")
    ok = not bad
    detail = (f"{len(rows)} 条录取：年度和版本一致、志愿有效、达线、资格与初中均合规" if ok else
              f"{len(bad)} 处违规：" + "；".join(bad[:6]) + ("…" if len(bad) > 6 else ""))
    return Result("C3", "录取合法：对应有效志愿且满足资格与分数要求", ok, detail)


# ---------------------------------------------------------------- C4
def _sum(rows, key):
    return sum(r[key] for r in rows)


def check_c4(con, run_id, led) -> list[Result]:
    views = {r["plan_id"]: dict(r) for r in _q(
        con, "SELECT plan_id, init_quota, eff_quota, admitted, remain FROM v_plan_quota")}
    out: list[Result] = []

    # ---- 计划级：视图 / 明细重算 / 运行期快照 三方对账 ----
    bad: list[str] = []
    for pid, p in led.items():
        v = views.get(pid)
        if v is None:
            bad.append(f"计划 {pid} 视图缺失")
            continue
        if (v["eff_quota"], v["admitted"], v["remain"]) != (p["eff"], p["adm"], p["booked"]):
            bad.append(f"计划 {pid} 视图({v['eff_quota']}/{v['admitted']}/{v['remain']})"
                       f"≠明细({p['eff']}/{p['adm']}/{p['booked']})")
        if p["after"] < 0:
            bad.append(f"计划 {pid} 转出后余 {p['after']} < 0")
    # 运行期账本快照：结转那一刻的余额必须等于明细重算的账面余，且转出后归零
    snap = {r["from_plan_id"]: dict(r) for r in _q(
        con, "SELECT from_plan_id, from_remain, amount FROM transfer_log WHERE run_id=?", (run_id,))}
    for pid, s in snap.items():
        if pid not in led:
            bad.append(f"结转来源计划 {pid} 不属于本次运行版本")
            continue
        p = led[pid]
        if s["from_remain"] != p["booked"]:
            bad.append(f"计划 {pid} 结转快照余 {s['from_remain']}≠账面余 {p['booked']}")
        if s["amount"] != s["from_remain"]:
            bad.append(f"计划 {pid} 转出 {s['amount']}≠快照余 {s['from_remain']}")
        if p["after"] != 0:
            bad.append(f"计划 {pid} 结转后仍有余额 {p['after']}")
    ok = not bad
    init, tin, tout, adm = (_sum(led.values(), k) for k in ("init_quota", "tin", "tout", "adm"))
    detail = (f"计划级 {init}+{tin}-{tout} = 录取 {adm} + 转出后余 {init + tin - tout - adm}"
              f"；视图逐计划一致、{len(snap)} 笔结转快照对齐" if ok else "；".join(bad[:6]))
    out.append(Result("C4-计划", "计划级守恒：有效 = 录取 + 账面余，结转快照对齐", ok, detail))

    # ---- 校级 ----
    def group(key):
        g: dict = {}
        for p in led.values():
            d = g.setdefault(p[key], dict(init=0, tin=0, tout=0, adm=0, booked=0))
            d["init"] += p["init_quota"]
            d["tin"] += p["tin"]
            d["tout"] += p["tout"]
            d["adm"] += p["adm"]
            v = views.get(p["plan_id"])
            d["booked"] += v["remain"] if v else 0
        return g

    bad_s, s_rows = [], group("school_id")
    for sid, g in sorted(s_rows.items()):
        if g["booked"] != g["init"] + g["tin"] - g["adm"]:
            bad_s.append(f"{sid} 视图余 {g['booked']} ≠ {g['init']}+{g['tin']}-{g['adm']}")
        if g["init"] + g["tin"] - g["tout"] != g["adm"] + (g["booked"] - g["tout"]):
            bad_s.append(f"{sid} 转出后不平")
    cross = _one(con,
                 "SELECT COUNT(*) FROM transfer_log t"
                 " JOIN plan f ON f.plan_id = t.from_plan_id"
                 " JOIN plan o ON o.plan_id = t.to_plan_id"
                 " JOIN sim_run r ON r.run_id = t.run_id"
                 " WHERE t.run_id=? AND (f.year <> r.year OR f.ver <> r.ver"
                 "   OR o.year <> r.year OR o.ver <> r.ver OR f.school_id <> o.school_id"
                 "   OR o.school_id <> t.school_id OR o.batch <> 3 OR f.batch NOT IN (1, 2))",
                 (run_id,))
    if cross:
        bad_s.append(f"跨版本/跨校/错目标结转 {cross} 条")
    ok = not bad_s
    detail = (f"{len(s_rows)} 所高中逐校平账，结转只在本校一、二批->本校三批" if ok else "；".join(bad_s[:6]))
    out.append(Result("C4-学校", "校级守恒：初始 + 转入 - 转出 = 录取 + 转出后余", ok, detail))

    # ---- 批次级 ----
    bad_b, b_rows = [], group("batch")
    for b, g in sorted(b_rows.items()):
        if g["booked"] != g["init"] + g["tin"] - g["adm"]:
            bad_b.append(f"第{b}批 视图余 {g['booked']} ≠ {g['init']}+{g['tin']}-{g['adm']}")
        if g["init"] + g["tin"] - g["tout"] != g["adm"] + (g["booked"] - g["tout"]):
            bad_b.append(f"第{b}批 转出后不平")
    ok = not bad_b
    detail = "；".join(f"第{b}批 {g['init']}+{g['tin']}-{g['tout']}={g['adm']}+"
                      f"{g['booked'] - g['tout']}" for b, g in sorted(b_rows.items())) if ok else "；".join(bad_b)
    out.append(Result("C4-批次", "批次级守恒：按批次同样平账", ok, detail))
    return out


# ---------------------------------------------------------------- C5
def check_c5(con, run_id, led) -> Result:
    other = _one(con, "SELECT COUNT(DISTINCT run_id) FROM admission")
    if other > 1:
        return Result("C5", "汇总 = 明细", False,
                      f"库里有 {other} 次运行的录取，视图不按 run_id 过滤，汇总必然串号")

    rows = _q(con, """
        SELECT p.school_id, p.batch,
               COUNT(*)                 AS plan_cnt,
               SUM(p.init_quota+IFNULL(t.amt,0)) AS eff,
               SUM(IFNULL(a.cnt,0))     AS admitted,
               SUM(p.init_quota+IFNULL(t.amt,0)-IFNULL(a.cnt,0)) AS remain,
               MIN(m.min_score)         AS min_score
          FROM plan p
          JOIN sim_run r ON r.run_id=:r AND r.year=p.year AND r.ver=p.ver
          LEFT JOIN (SELECT to_plan_id pid, SUM(amount) amt FROM transfer_log
                      WHERE run_id=:r GROUP BY to_plan_id) t ON t.pid = p.plan_id
          LEFT JOIN (SELECT plan_id pid, COUNT(*) cnt FROM admission
                      WHERE run_id=:r GROUP BY plan_id) a ON a.pid = p.plan_id
          LEFT JOIN (SELECT plan_id pid, MIN(total_score) min_score FROM admission
                      WHERE run_id=:r GROUP BY plan_id) m ON m.pid = p.plan_id
         GROUP BY p.school_id, p.batch
    """, {"r": run_id})
    raw = {(r["school_id"], r["batch"]): dict(r) for r in rows}

    bad = []
    # 视图按年度、版本分组，只与本次运行的计划明细对账。
    summary = _q(con, "SELECT v.* FROM v_result_summary v JOIN sim_run r"
                      " ON r.year=v.year AND r.ver=v.ver WHERE r.run_id=?", (run_id,))
    for v in summary:
        key = (v["school_id"], v["batch"])
        r = raw.get(key)
        if r is None:
            bad.append(f"{key} 汇总多出一行")
            continue
        got = (v["plan_cnt"], v["eff_quota"], v["admitted"], v["remain"], v["min_score"])
        want = (r["plan_cnt"], r["eff"], r["admitted"], r["remain"], r["min_score"])
        if got != want:
            bad.append(f"{key} 汇总 {got} ≠ 明细 {want}")
        if v["last_student"] is not None:
            hit = con.execute(
                "SELECT COUNT(*) FROM admission a JOIN plan p ON p.plan_id=a.plan_id"
                " WHERE a.run_id=? AND p.school_id=? AND p.batch=? AND a.student_id=?"
                " AND a.total_score=?", (run_id, v["school_id"], v["batch"],
                                         v["last_student"], v["last_score"])).fetchone()[0]
            if not hit:
                bad.append(f"{key} 末位考生 {v['last_student']} 不在本组明细中")
    if len(raw) != len(summary):
        bad.append("汇总行数与明细分组数不符")

    adm_rows = _one(con, "SELECT COUNT(*) FROM admission WHERE run_id=?", (run_id,))
    sum_adm = _sum(summary, "admitted")
    sum_eff = _sum(summary, "eff_quota")
    if sum_adm != adm_rows:
        bad.append(f"汇总录取 {sum_adm} ≠ 明细 {adm_rows}")
    if sum_eff != _sum(led.values(), "eff"):
        bad.append(f"汇总有效 {sum_eff} ≠ 计划级 {_sum(led.values(), 'eff')}")
    ok = not bad
    detail = (f"{len(raw)} 个（学校,批次）组逐格一致；汇总录取 {sum_adm} = 明细 {adm_rows}，"
              f"汇总有效 {sum_eff}" if ok else "；".join(bad[:6]))
    return Result("C5", "汇总 = 明细：视图逐格与明细重算一致", ok, detail)


# ---------------------------------------------------------------- 入口
def verify(con: sqlite3.Connection, run_id: int) -> list[Result]:
    """对指定运行做 C1—C5 全部断言，返回结果列表（不抛异常、不改库）。"""
    led = _ledger(con, run_id)
    results = [check_c1(con, run_id), check_c2(con, run_id, led)]
    results.append(check_c3(con, run_id))
    results.extend(check_c4(con, run_id, led))
    results.append(check_c5(con, run_id, led))
    return results


def main() -> int:
    if not DB_PATH.exists():
        print(f"[err ] 找不到数据库 {DB_PATH}")
        return 1
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA foreign_keys = ON")
    try:
        run = con.execute(
            "SELECT run_id, run_code, status FROM sim_run ORDER BY run_id DESC LIMIT 1"
        ).fetchone()
        if run is None:
            print("[err ] 库里没有运行记录，先跑 engine\\batch.py")
            return 1
        run_id, run_code, status = run
        print(f"[info] 校验运行 {run_code}（run_id={run_id}，状态={status}）\n")
        results = verify(con, run_id)
    finally:
        con.close()

    print("断言                                                              结果")
    print("-" * 84)
    for r in results:
        print(f"[{'PASS' if r.ok else 'FAIL'}] {r.code:<8} {r.title:<40} {r.detail}")
    failed = [r for r in results if not r.ok]
    print("-" * 84)
    print(f"共 {len(results)} 条断言，通过 {len(results) - len(failed)}，失败 {len(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())