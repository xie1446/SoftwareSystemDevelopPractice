# -*- coding: utf-8 -*-
"""大数据集生成（F-07）：按 seed 造 15 万考生 / 150 高中 / 500 初中 / 约 150 万志愿。

只写独立库（默认 data/zk_big.db），不碰运行库 data/zk_sim.db。
同一 seed 重复执行，行数与分数分布一致；表结构直接执行 sql/schema.sql，不另写 DDL。

用法：
  python scripts/gen_bigdata.py --out data/zk_big.db --students 150000 \
      --schools 150 --juniors 500 --seed 2027 [--force]
"""
from __future__ import annotations

import argparse
import json
import pathlib
import random
import sqlite3
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "sql" / "schema.sql"


def split_quota(total: int, parts: int, rate: int) -> list[int]:
    """按 rate% 切出一块，再在 parts 份之间平均分，余数给最后一份（向下取整口径）。"""
    block = total * rate // 100
    each = block // parts
    out = [each] * parts
    out[-1] += block - each * parts
    return out


def build(out: pathlib.Path, n_stu: int, n_high: int, n_jun: int, seed: int) -> dict:
    t0 = time.time()
    rnd = random.Random(seed)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        out.unlink()
    con = sqlite3.connect(out)
    con.execute("PRAGMA journal_mode=OFF")
    con.execute("PRAGMA synchronous=OFF")
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript(SCHEMA.read_text(encoding="utf-8"))

    # 梯度档：>=G1 为第 1 档，向下每 STEP 分一档，共 K+1 档。
    # admission.ck_adm_grad 限定 grad_no 在 1..4，所以 K+1 不能超过 4；
    # 且 K 必须等于 ceil((G1-L)/STEP)，最后一档下界才能正好落到 L（满足梯度规则 R-GR-02）。
    L, G1, STEP, K = 500, 620, 40, 3
    assert K == -(-(G1 - L) // STEP) and K + 1 <= 4, "生成参数超出梯度规则或 admission.ck_adm_grad 范围"
    con.execute(
        "INSERT INTO sys_version (year, ver, base_l, base_g1, grad_step, grad_cnt,"
        " ctrl_b1, ctrl_b2, ctrl_b3, ctrl_b4, zz_rate, p2_rate, seed, scale_cfg, status, remark)"
        " VALUES (2027,1,?,?,?,?,?,?,?,?,10,50,?,?,1,?)",
        (L, G1, STEP, K, 600, 560, 500, 500, seed,
         json.dumps({"students": n_stu, "high": n_high, "juniors": n_jun}, ensure_ascii=False),
         "大数据压测集"))

    # ---- 初中（school_type=J）----
    juniors = [f"J{i:04d}" for i in range(1, n_jun + 1)]
    con.executemany(
        "INSERT INTO school (school_id, school_name, school_type, district, status)"
        " VALUES (?,?, 'J', ?, 1)",
        [(j, f"初中{j}", f"区{int(j[1:]) % 11 + 1}") for j in juniors])

    # ---- 高中（school_type=H）：2/3 招到三批，1/3 招到四批 ----
    highs = []
    for i in range(1, n_high + 1):
        sid = f"H{i:03d}"
        recv = 3 if i % 3 else 4
        total = 700 + (i * 37) % 201          # 700—900，确定性
        zz = 1 if i <= max(1, n_high // 10) else 0
        highs.append((sid, f"高中{i}", recv, zz, total))
    con.executemany(
        "INSERT INTO school (school_id, school_name, school_type, district, recv_batch,"
        " zz_flag, total_quota, status) VALUES (?,?, 'H', ?,?,?,?,1)",
        [(sid, name, f"区{int(sid[1:]) % 11 + 1}", recv, zz, total)
         for sid, name, recv, zz, total in highs])

    # ---- 计划：ZZ(10%) + MB(50% 拆 3 个初中) + TK(其余) ----
    plans = []          # (school, batch, category, junior_id, init_quota, ctrl)
    mb_partners: dict[str, list[str]] = {}
    for sid, _name, recv, zz, total in highs:
        zz_q = total * 10 // 100 if zz else 0
        mb_total = total * 50 // 100
        partners = [juniors[(int(sid[1:]) * 7 + k * 131) % n_jun] for k in range(3)]
        partners = list(dict.fromkeys(partners)) or [juniors[0]]
        mb_partners[sid] = partners
        for j, q in zip(partners, split_quota(total, len(partners), 50)):
            plans.append((sid, 2, "MB", j, q, 560))
        tk_batch = 4 if recv == 4 else 3
        plans.append((sid, tk_batch, "TK", None, total - zz_q - mb_total, 500))
        if zz_q:
            plans.append((sid, 1, "ZZ", None, zz_q, 600))
    con.executemany(
        "INSERT INTO plan (year, ver, school_id, batch, category, junior_id, init_quota, ctrl_line, status)"
        " VALUES (2027,1,?,?,?,?,?,?,1)",
        [(p[0], p[1], p[2], p[3], p[4], p[5]) for p in plans])

    # ---- 考生：正态分数，tie_no 按分数段内自增保证 (score,tie) 唯一 ----
    tie_seq: dict[int, int] = {}
    stu_rows = []
    for i in range(1, n_stu + 1):
        score = int(rnd.gauss(610, 65))
        score = max(300, min(800, score))
        tie_seq[score] = tie_seq.get(score, 0) + 1
        stu_rows.append((f"S{i:06d}", f"考生{i:06d}", juniors[(i * 13) % n_jun], score,
                         tie_seq[score]))
    con.executemany(
        "INSERT INTO student (student_id, name, junior_id, total_score, tie_no, year, ver, status)"
        " VALUES (?,?,?,?,?,2027,1,1)", stu_rows)

    # ---- 自主招生资格：每个 ZZ 学校 60 人，按分数取 ----
    zz_schools = [h[0] for h in highs if h[3]]
    by_junior: dict[str, list[tuple[int, str]]] = {}
    for sid, _n, j, score, _t in stu_rows:
        by_junior.setdefault(j, []).append((score, sid))
    zz_rows = []
    for sid in zz_schools:
        pool = []
        for j in juniors[: max(5, n_jun // 10)]:
            pool.extend(sorted(by_junior.get(j, []), reverse=True)[:6])
        pool.sort(reverse=True)
        for rank, (_s, st) in enumerate(pool[:60], 1):
            zz_rows.append((st, sid, 1, rank, _s))
    con.executemany(
        "INSERT INTO zz_qualification (student_id, school_id, qual_status, rank_no, score_snapshot)"
        " VALUES (?,?,?,?,?)", zz_rows)
    zz_set = {(r[0], r[1]) for r in zz_rows}

    # ---- 志愿：三批 4 个 + 四批 3 个 + 二批 1 个（本校有 MB 的高中）+ 一批（有资格）----
    tk3 = [h[0] for h in highs if h[2] == 3]
    tk4 = [h[0] for h in highs if h[2] == 4]
    mb_school_of = {}
    for sid, partners in mb_partners.items():
        for j in partners:
            mb_school_of.setdefault(j, []).append(sid)

    vol_rows = []
    batch = []
    for i, (sid, _n, junior, _score, _t) in enumerate(stu_rows, 1):
        for k in range(1, 5):
            batch.append((sid, 3, k, tk3[(i * 17 + k * 29) % len(tk3)]))
        for k in range(1, 4):
            batch.append((sid, 4, k, tk4[(i * 23 + k * 31) % len(tk4)]))
        pool = mb_school_of.get(junior)
        if pool:
            batch.append((sid, 2, 1, pool[i % len(pool)]))
        if (sid, zz_schools[0]) in zz_set or any((sid, z) in zz_set for z in zz_schools[:1]):
            batch.append((sid, 1, 1, zz_schools[0]))
        if len(batch) >= 20000:
            vol_rows.extend(batch)
            con.executemany(
                "INSERT INTO volunteer (student_id, batch, vol_no, school_id, valid_flag)"
                " VALUES (?,?,?,?,1)", batch)
            batch.clear()
    if batch:
        vol_rows.extend(batch)
        con.executemany(
            "INSERT INTO volunteer (student_id, batch, vol_no, school_id, valid_flag)"
            " VALUES (?,?,?,?,1)", batch)

    con.commit()
    counts = {
        "students": con.execute("SELECT COUNT(*) FROM student").fetchone()[0],
        "schools": con.execute("SELECT COUNT(*) FROM school").fetchone()[0],
        "juniors": con.execute("SELECT COUNT(*) FROM school WHERE school_type='J'").fetchone()[0],
        "highs": con.execute("SELECT COUNT(*) FROM school WHERE school_type='H'").fetchone()[0],
        "plans": con.execute("SELECT COUNT(*) FROM plan").fetchone()[0],
        "volunteers": con.execute("SELECT COUNT(*) FROM volunteer").fetchone()[0],
        "zz": con.execute("SELECT COUNT(*) FROM zz_qualification").fetchone()[0],
        "quota": con.execute("SELECT SUM(init_quota) FROM plan").fetchone()[0],
        "seed": seed,
        "seconds": round(time.time() - t0, 1),
        "db": str(out),
    }
    con.close()
    return counts


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "data" / "zk_big.db"))
    ap.add_argument("--students", type=int, default=150000)
    ap.add_argument("--schools", type=int, default=150)
    ap.add_argument("--juniors", type=int, default=500)
    ap.add_argument("--seed", type=int, default=2027)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    out = pathlib.Path(a.out)
    if out.exists() and not a.force:
        print(json.dumps({"ok": False, "msg": f"{out} 已存在，加 --force 覆盖"}, ensure_ascii=False))
        return 2
    counts = build(out, a.students, a.schools, a.juniors, a.seed)
    print(json.dumps({"ok": True, **counts}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())