# -*- coding: utf-8 -*-
"""投档主循环（对应说明书 4.3—4.7）：一批 -> 二批 -> 结转 -> 三批 -> 四批。

每一轮 =（批次, 梯度档, 志愿序号, 计划）。轮内按候选集顺序逐个试投：
余额 > 0 则录一人、写 admission、余额减一；余额为 0 记 N-06 并跳过该人。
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
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine import check as check_mod                 # noqa: E402
from engine import precheck, reason                   # noqa: E402
from engine.candidate import fetch_candidates, grad_of  # noqa: E402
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


def execute(con, run_id):
    """按 4.1 执行一条已建好的运行：断言 status=0 → 预检 → 按范围跑批 → 结转 → 守恒 → 汇总。"""
    row = con.execute(
        "SELECT status, year, ver, IFNULL(scope_batch, 0) FROM sim_run WHERE run_id=?",
        (run_id,)).fetchone()
    if row is None:
        raise LookupError(f"找不到运行 {run_id}")
    if row[0] != 0:
        raise RuntimeError("该运行已执行，不得重复执行")
    year, ver, scope = row[1], row[2], row[3]

    con.execute("UPDATE sim_run SET status=1, started_at=datetime('now','localtime')"
                " WHERE run_id=?", (run_id,))

    # 4.2 运行预检：12 项，任一阻塞项命中就中止，不产生任何录取数据
    items = precheck.run(con, year=year, ver=ver, run_id=run_id)
    bad = precheck.blocking(items)
    if bad:
        con.execute("UPDATE sim_run SET status=3, remark=?,"
                    " finished_at=datetime('now','localtime') WHERE run_id=?",
                    (precheck.remark(items), run_id))
        return dict(run_id=run_id, ok=False, rounds=0, admitted=0, transfers=[], totals={},
                    precheck=[i.as_dict() for i in items], checks=[])

    p = load_params(con, year, ver)
    L, G1, STEP, CTRL = p["L"], p["G1"], p["STEP"], p["CTRL"]
    bands = p["K"] + 1
    plans = load_plans(con, year, ver)
    by_batch = {b: [x for x in plans if x["batch"] == b] for b in (1, 2, 3, 4)}

    book = QuotaBook()
    for pl in plans:
        book.add_plan(pl["plan_id"], pl["init_quota"])
    seq_map = {}
    rounds = 0
    admitted = 0

    # ---------------- 第一批：自主招生，按校内考核排名取人 ----------------
    # scope=1 只跑本批；scope=0 完整运行同样先跑本批（4.1 顺序不变）
    if scope in (0, 1):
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

    # ---------------- 第二、三、四批：梯度 -> 志愿 -> 计划 ----------------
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

    # 4.1 的范围分支：0 完整；1 一批；2 二批+结转；3 结转+三批；4 四批
    if scope in (0, 2):
        run_batches([2])
    transfers = []
    if scope in (0, 2, 3):
        transfers = run_transfer(con, run_id, book, plans)   # 批二结束、批三开始前，只转一次
    if scope == 0:
        run_batches([3, 4])
    elif scope == 3:
        run_batches([3])
    elif scope == 4:
        run_batches([4])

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
        return dict(run_id=run_id, ok=False, rounds=rounds, admitted=0, transfers=[],
                    totals=book.totals(), precheck=[i.as_dict() for i in items],
                    checks=[dict(code=r.code, title=r.title, ok=r.ok, detail=r.detail)
                            for r in results])

    con.execute("UPDATE sim_run SET status=2, remark=?,"
                " finished_at=datetime('now','localtime') WHERE run_id=?",
                (precheck.summary(items), run_id))
    return dict(run_id=run_id, ok=True, rounds=rounds, admitted=admitted,
                transfers=transfers, totals=book.totals(),
                precheck=[i.as_dict() for i in items],
                checks=[dict(code=r.code, title=r.title, ok=r.ok, detail=r.detail)
                        for r in results])


def run_engine(con, *, year, ver, run_code, oper="阶段二推演", scope=0):
    """建运行 + 执行，一次到位（4.1 的主入口）。scope=0 为完整运行。"""
    return execute(con, new_run(con, year=year, ver=ver, run_code=run_code,
                                oper=oper, scope=scope))


def rerun(con, orig_run_id, run_code=None):
    """4.8 重跑：只允许重跑已完成的运行，新运行 mode=2、rerun_of=原运行号、参数快照照抄。

    阶段二的口径是“库里只保留一次运行的明细”（三个视图是全表聚合），所以重跑前
    清掉三张明细表；sim_run 里原运行记录保留，便于对比模式/来源。
    """
    orig = con.execute(
        "SELECT year, ver, param_json, status, IFNULL(scope_batch, 0)"
        "  FROM sim_run WHERE run_id=?", (orig_run_id,)).fetchone()
    if orig is None:
        raise LookupError(f"找不到运行 {orig_run_id}")
    if orig[3] != 2:
        raise RuntimeError("只能重跑已完成的运行")
    ver_row = con.execute("SELECT status FROM sys_version WHERE year=? AND ver=?",
                          (orig[0], orig[1])).fetchone()
    if not ver_row or ver_row[0] != 1:
        raise RuntimeError("原运行引用的版本已不生效，不能重跑（R-YX-02）")

    for t in ("admission", "bid_log", "transfer_log"):
        con.execute(f"DELETE FROM {t}")
    code = run_code or f"{orig[0]}-V{orig[1]}-R{orig_run_id:02d}-RE"
    run_id = new_run(con, year=orig[0], ver=orig[1], run_code=code,
                     oper=f"重跑自 R{orig_run_id:02d}", mode=2, rerun_of=orig_run_id,
                     param_json=orig[2], scope=orig[4])
    res = execute(con, run_id)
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
            " - IFNULL((SELECT COUNT(*) FROM admission WHERE plan_id=p.plan_id AND run_id=?),0),"
            " p.init_quota + IFNULL((SELECT SUM(amount) FROM transfer_log WHERE to_plan_id=p.plan_id AND run_id=?),0)"
            " - IFNULL((SELECT COUNT(*) FROM admission WHERE plan_id=p.plan_id AND run_id=?),0)"
            " FROM plan p ORDER BY p.plan_id", (a, a, b, b)):
        if qa != qb:
            diffs.append(("余额", plan_id))
    return diffs


def main(argv: list[str] | None = None):
    argv = sys.argv[1:] if argv is None else argv
    run_code = argv[0] if argv else "2027-V1-R01"
    if not DB_PATH.exists():
        print(f"[err ] 找不到数据库 {DB_PATH}")
        return 1
    con = sqlite3.connect(DB_PATH)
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
    sys.exit(main())
