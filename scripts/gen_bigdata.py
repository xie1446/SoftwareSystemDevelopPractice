# -*- coding: utf-8 -*-
"""大数据集生成（F-07）：按 seed 造 15 万考生 / 150 高中 / 500 初中 / 约 150 万志愿。

只写独立库（默认 data/zk_big.db），不碰运行库 data/zk_sim.db。
同一 seed 重复执行，行数与分数分布一致；表结构直接执行 sql/schema.sql，不另写 DDL。

用法：
  python scripts/gen_bigdata.py --out data/zk_big.db --students 150000 \
      --schools 150 --juniors 500 --seed 2027 \
      [--base-l 500 --base-g1 650 --grad-step 40 --grad-cnt 4] [--force]

梯度规则（R-GR-01/02/08）：L>0、G1>L、Δ>0、K=ceil((G1-L)/Δ)，支持任意合法档数 K+1。
"""
from __future__ import annotations

import argparse
import json
import math
import pathlib
import random
import sqlite3
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "sql" / "schema.sql"


def validate_params(base_l: int, base_g1: int, grad_step: int, grad_cnt: int | None = None) -> int:
    if base_l is None or base_l <= 0:
        raise ValueError("L 必须大于 0")
    if base_g1 is None or base_g1 <= base_l:
        raise ValueError("G1 必须大于 L")
    if grad_step is None or grad_step <= 0:
        raise ValueError("Δ 必须大于 0")
    k_calc = math.ceil((base_g1 - base_l) / grad_step)
    if grad_cnt is not None and int(grad_cnt) != k_calc:
        raise ValueError(f"K 必须等于 ceil((G1-L)/Δ)={k_calc}，收到 {grad_cnt}")
    return k_calc


def distribute_quota(amount: int, partners: list[str]) -> list[int]:
    """把 amount 平均分给 partners，余数依次给前 rem 个；各份为正且合计严格等于 amount。"""
    if amount < 0:
        raise ValueError("名额不能为负")
    if not partners:
        if amount:
            raise ValueError("名额为正但没有可分配对象")
        return []
    if amount < len(partners):
        raise ValueError(f"名额 {amount} 少于子计划数 {len(partners)}，无法保证每份为正")
    base, rem = divmod(amount, len(partners))
    return [base + (1 if i < rem else 0) for i in range(len(partners))]


def split_quota(total: int, parts: int, rate: int) -> list[int]:
    """兼容旧调用：按 rate% 切出一块，再在 parts 份之间平均分，余数依次给前 rem 份。"""
    block = total * rate // 100
    if parts <= 0:
        return []
    base, rem = divmod(block, parts)
    return [base + (1 if i < rem else 0) for i in range(parts)]


DEFAULT_QUOTA_RATIO = 0.60


def allocate_school_quotas(n_stu: int, n_high: int,
                           quota_ratio: float = DEFAULT_QUOTA_RATIO) -> list[int]:
    """按考生规模与配额比例确定性分配各高中总计划。

    - 总计划 ≈ 考生数 * quota_ratio（默认 60%，处于现实普高录取比例 55%—65% 区间）；
    - 权重按学校序号确定性分层（60—140），避免各校名额一刀切，形成热门/普通高中竞争差异；
    - 每校至少 2 个名额，保证完整切分（一批 10% / 二批 50% / 三批剩余）后三批均有正名额；
    - 同一参数结果完全确定，与调用顺序无关。
    """
    if n_stu <= 0 or n_high <= 0:
        raise ValueError("学生数与高中数必须为正")
    if not (0 < float(quota_ratio) < 1):
        raise ValueError("配额比例 quota_ratio 必须在 (0, 1) 之间")
    target_total = max(2 * n_high, int(round(n_stu * float(quota_ratio))))
    weights = [60 + (i * 37) % 81 for i in range(1, n_high + 1)]
    weight_sum = sum(weights)
    raw = [max(2, int(target_total * w / weight_sum)) for w in weights]
    diff = target_total - sum(raw)
    if diff > 0:
        # 余数优先补给权重更大的学校，保持分层
        order = sorted(range(n_high), key=lambda i: (-weights[i], i))
        for k in range(diff):
            raw[order[k % n_high]] += 1
    elif diff < 0:
        # 超配时从名额最多且仍高于下限的学校依次扣减
        need = -diff
        order = sorted(range(n_high), key=lambda i: (-raw[i], i))
        while need > 0:
            progressed = False
            for i in order:
                if need <= 0:
                    break
                if raw[i] > 2:
                    raw[i] -= 1
                    need -= 1
                    progressed = True
            if not progressed:
                break
    return raw


def build(out: pathlib.Path, n_stu: int, n_high: int, n_jun: int, seed: int,
          base_l: int = 500, base_g1: int = 620, grad_step: int = 40,
          grad_cnt: int | None = None,
          quota_ratio: float = DEFAULT_QUOTA_RATIO) -> dict:
    t0 = time.time()
    K = validate_params(base_l, base_g1, grad_step, grad_cnt)
    L, G1, STEP = base_l, base_g1, grad_step
    if n_jun <= 0:
        raise ValueError("初中数必须为正")
    school_quotas = allocate_school_quotas(n_stu, n_high, quota_ratio)
    rnd = random.Random(seed)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        out.unlink()
    con = sqlite3.connect(out)
    con.execute("PRAGMA journal_mode=OFF")
    con.execute("PRAGMA synchronous=OFF")
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript(SCHEMA.read_text(encoding="utf-8"))

    con.execute(
        "INSERT INTO sys_version (year, ver, base_l, base_g1, grad_step, grad_cnt,"
        " ctrl_b1, ctrl_b2, ctrl_b3, ctrl_b4, zz_rate, p2_rate, seed, scale_cfg, status, remark)"
        " VALUES (2027,1,?,?,?,?,?,?,?,?,10,50,?,?,1,?)",
        (L, G1, STEP, K, L, L, L, L, seed,
         json.dumps({"students": n_stu, "high": n_high, "juniors": n_jun,
                     "base_l": L, "base_g1": G1, "grad_step": STEP, "grad_cnt": K,
                     "quota_ratio": quota_ratio},
                    ensure_ascii=False),
         "大数据压测集"))

    # ---- 初中（school_type=J）----
    juniors = [f"J{i:04d}" for i in range(1, n_jun + 1)]
    con.executemany(
        "INSERT INTO school (school_id, school_name, school_type, district, status)"
        " VALUES (?,?, 'J', ?, 1)",
        [(j, f"初中{j}", f"区{int(j[1:]) % 11 + 1}") for j in juniors])

    # ---- 高中（school_type=H）：2/3 招到三批，1/3 招到四批 ----
    # 只有接收批次为 3 的高中才允许 zz_flag=1；接收批次为 4 的高中 zz_flag 必须为 0。
    raw_highs = []
    for i in range(1, n_high + 1):
        sid = f"H{i:03d}"
        recv = 3 if i % 3 else 4
        total = school_quotas[i - 1]          # 按考生规模比例分层，确定性生成
        raw_highs.append((sid, recv, total))
    recv3_sids = [sid for sid, recv, _ in raw_highs if recv == 3]
    zz_sids = set(recv3_sids[:max(1, len(recv3_sids) // 10)] if recv3_sids else [])
    highs = [(sid, f"高中{i}", recv, (1 if sid in zz_sids else 0), total)
             for i, (sid, recv, total) in enumerate(raw_highs, 1)]
    con.executemany(
        "INSERT INTO school (school_id, school_name, school_type, district, recv_batch,"
        " zz_flag, total_quota, status) VALUES (?,?, 'H', ?,?,?,?,1)",
        [(sid, name, f"区{int(sid[1:]) % 11 + 1}", recv, zz, total)
         for sid, name, recv, zz, total in highs])

    # ---- 计划 ----
    # 第四批高中：zz_flag=0，只生成第四批统招 TK=总计划；
    # 第三批高中：一批 floor(总计划*10%)（有自招资格才切）、二批 floor(总计划*50%)（按规模拆分给多所初中）、
    #            三批 = 总计划 - 一批 - 二批；二批各子计划之和严格等于二批计划。
    plans = []          # (school, batch, category, junior_id, init_quota, ctrl)
    mb_partners: dict[str, list[str]] = {}
    for school_idx, (sid, _name, recv, zz, total) in enumerate(highs):
        if recv == 4:
            plans.append((sid, 4, "TK", None, total, L))
            continue
        p1 = total * 10 // 100 if zz else 0
        p2 = total * 50 // 100
        p3 = total - p1 - p2
        if p1 > 0:
            plans.append((sid, 1, "ZZ", None, p1, L))
        if p2 > 0:
            # 按规模配置足够的初中子计划：约 N/3 所（不少于 3，且不超过名额数与初中总数），
            # 使用循环覆盖保证大多数/全部初中都有子计划，形成数千至数万级子计划压测规模。
            target_partners = max(3, n_jun // 3)
            partners_n = min(n_jun, p2, target_partners)
            start = (school_idx * 17) % n_jun
            partners = [juniors[(start + k) % n_jun] for k in range(partners_n)]
            partners = list(dict.fromkeys(partners))
            quotas = distribute_quota(p2, partners)
            mb_partners[sid] = partners
            for j, q in zip(partners, quotas):
                plans.append((sid, 2, "MB", j, q, L))
        if p3 > 0:
            plans.append((sid, 3, "TK", None, p3, L))
    con.executemany(
        "INSERT INTO plan (year, ver, school_id, batch, category, junior_id, init_quota, ctrl_line, status)"
        " VALUES (2027,1,?,?,?,?,?,?,1)",
        [(p[0], p[1], p[2], p[3], p[4], p[5]) for p in plans])

    # ---- 考生：正态分数；同分内 tie_no 随机打乱后唯一（R-TF-02）----
    stu_rows = []
    for i in range(1, n_stu + 1):
        score = int(rnd.gauss(610, 65))
        score = max(300, min(800, score))
        stu_rows.append([f"S{i:06d}", f"考生{i:06d}", juniors[(i * 13) % n_jun], score, 0])
    by_score: dict[int, list[int]] = {}
    for idx, row in enumerate(stu_rows):
        by_score.setdefault(row[3], []).append(idx)
    for _score, idxs in sorted(by_score.items()):
        rnd.shuffle(idxs)
        for tie, idx in enumerate(idxs, 1):
            stu_rows[idx][4] = tie
    stu_rows = [tuple(r) for r in stu_rows]
    con.executemany(
        "INSERT INTO student (student_id, name, junior_id, total_score, tie_no, year, ver, status)"
        " VALUES (?,?,?,?,?,2027,1,1)", stu_rows)

    # ---- 自主招生资格：各 ZZ 学校分别从不同考生中按分数取 60 人 ----
    # 同一考生至多获得一所自招高中的资格，避免“同一批 60 人包揽全部自招高中”的失真分布。
    zz_schools = [h[0] for h in highs if h[3]]
    zz_rows = []
    zz_plan_schools = {p[0] for p in plans if p[1] == 1}
    candidates = sorted(((row[3], row[0]) for row in stu_rows),
                        key=lambda x: (-x[0], x[1]))
    used_students: set[str] = set()
    cursor = 0
    for sid in zz_schools:
        if sid not in zz_plan_schools:
            continue
        picked: list[tuple[int, str]] = []
        while len(picked) < 60 and cursor < len(candidates):
            score, st = candidates[cursor]
            cursor += 1
            if st in used_students:
                continue
            used_students.add(st)
            picked.append((score, st))
        for rank, (_s, st) in enumerate(picked, 1):
            zz_rows.append((st, sid, 1, rank, _s))
    con.executemany(
        "INSERT INTO zz_qualification (student_id, school_id, qual_status, rank_no, score_snapshot)"
        " VALUES (?,?,?,?,?)", zz_rows)
    zz_by_stu: dict[str, list[str]] = {}
    for st, school_id, _q, _rank, _s in zz_rows:
        zz_by_stu.setdefault(st, []).append(school_id)

    # ---- 志愿：三批 4 个 + 四批 3 个 + 二批 1 个（本校有 MB 的高中）+ 一批（有资格）----
    tk3 = [h[0] for h in highs if h[2] == 3]
    tk4 = [h[0] for h in highs if h[2] == 4]
    mb_school_of: dict[str, list[str]] = {}
    for sid, partners in mb_partners.items():
        for j in partners:
            mb_school_of.setdefault(j, []).append(sid)

    vol_rows = []
    batch = []
    for i, (sid, _n, junior, _score, _t) in enumerate(stu_rows, 1):
        if tk3:
            for k in range(1, 5):
                batch.append((sid, 3, k, tk3[(i * 17 + k * 29) % len(tk3)]))
        if tk4:
            for k in range(1, 4):
                batch.append((sid, 4, k, tk4[(i * 23 + k * 31) % len(tk4)]))
        pool = mb_school_of.get(junior)
        if pool:
            batch.append((sid, 2, 1, pool[i % len(pool)]))
        qualified = sorted(zz_by_stu.get(sid, []))
        if qualified:
            batch.append((sid, 1, 1, qualified[0]))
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
    # 记录数据哈希（P-12 同口径）；生成配置已随 scale_cfg 保存在 sys_version。
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from engine.precheck import data_hash
    digest = data_hash(con, 2027, 1)
    con.execute("UPDATE sys_version SET data_hash=? WHERE year=2027 AND ver=1", (digest,))
    con.commit()

    counts = {
        "students": con.execute("SELECT COUNT(*) FROM student").fetchone()[0],
        "schools": con.execute("SELECT COUNT(*) FROM school").fetchone()[0],
        "juniors": con.execute("SELECT COUNT(*) FROM school WHERE school_type='J'").fetchone()[0],
        "highs": con.execute("SELECT COUNT(*) FROM school WHERE school_type='H'").fetchone()[0],
        "plans": con.execute("SELECT COUNT(*) FROM plan").fetchone()[0],
        "subplans": con.execute("SELECT COUNT(*) FROM plan WHERE batch=2").fetchone()[0],
        "volunteers": con.execute("SELECT COUNT(*) FROM volunteer").fetchone()[0],
        "zz": con.execute("SELECT COUNT(*) FROM zz_qualification").fetchone()[0],
        "quota": con.execute("SELECT SUM(init_quota) FROM plan").fetchone()[0],
        "base_l": L, "base_g1": G1, "grad_step": STEP, "grad_cnt": K, "bands": K + 1,
        "seed": seed,
        "quota_ratio": quota_ratio,
        "quota_ratio_actual": round(
            (con.execute("SELECT SUM(init_quota) FROM plan").fetchone()[0] or 0) / n_stu, 4),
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
    ap.add_argument("--base-l", type=int, default=500)
    ap.add_argument("--base-g1", type=int, default=620)
    ap.add_argument("--grad-step", type=int, default=40)
    ap.add_argument("--grad-cnt", type=int, default=None)
    ap.add_argument("--quota-ratio", type=float, default=DEFAULT_QUOTA_RATIO,
                    help="普高计划总量占考生数比例（默认 0.60，建议 0.55—0.65）")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    out = pathlib.Path(a.out)
    if out.exists() and not a.force:
        print(json.dumps({"ok": False, "msg": f"{out} 已存在，加 --force 覆盖"}, ensure_ascii=False))
        return 2
    try:
        counts = build(out, a.students, a.schools, a.juniors, a.seed,
                       base_l=a.base_l, base_g1=a.base_g1, grad_step=a.grad_step,
                       grad_cnt=a.grad_cnt, quota_ratio=a.quota_ratio)
    except ValueError as e:
        print(json.dumps({"ok": False, "code": "PARAM_INVALID", "msg": str(e)}, ensure_ascii=False))
        return 2
    print(json.dumps({"ok": True, **counts}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())