# -*- coding: utf-8 -*-
"""大数据集生成（F-07）：按 seed 造 15 万考生 / 150 高中 / 500 初中 / 约 120 万志愿。

只写独立库，不碰当前运行库 data/zk_sim.db。同一参数和 seed 重复执行，
考生、计划、志愿、版本参数和 data_hash 完全一致；表结构直接执行 sql/schema.sql。

用法：
  python scripts/gen_bigdata.py --out data/zk_gen_20261222_150000.db \
      --students 150000 --schools 150 --juniors 500 --seed 20261222 \
      --base-l 500 --grad-step 40

默认按全体考生总分前 10% 边界分数自动计算第一梯度线 G1（与系统 first_gradient
口径一致：target=ceil(人数/10)，边界同分整组计入）；显式传入 --base-g1 时才
使用手工覆盖值。默认公立高中总计划比例为 0.50。

分数使用确定性截断正态（拒绝采样），不再把超出范围的样本 max/min 截断堆在边界；
同分内 tie_no 随机打乱且 (year, ver, total_score, tie_no) 唯一。
志愿按学校确定性层次与考生分数形成“冲—稳—保”梯度，并按 seed 生成少量滑档特例。

梯度规则（R-GR-01/02/08）：L>0、G1>L、Δ>0、K=ceil((G1-L)/Δ)，支持任意合法档数 K+1。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import pathlib
import random
import sqlite3
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "sql" / "schema.sql"

DEFAULT_QUOTA_RATIO = 0.50
SLIP_RATE = 0.04                 # 3%—5% 区间内的默认滑档特例比例
SCORE_MEAN = 610
SCORE_SD = 65
SCORE_MIN = 300
SCORE_MAX = 810
MAX_SCORE_DRAW_ATTEMPTS = 10000

# 学生分数分档（0 最高，4 最低）对应的学校层次志愿模板。
# 学校层次 0 为最强、n-1 为最弱；-1 表示最后一档，-2 表示倒数第二档。
BATCH3_PATTERNS = {
    0: (0, 0, 1, -1),      # 高分段：2 个最高层次冲刺/稳妥 + 中档 + 保底
    1: (0, 1, 1, -1),      # 中高分段：1 冲 + 2 稳 + 1 保
    2: (0, 1, 2, -1),      # 中分段：冲稳保均衡
    3: (1, 2, -1, -1),     # 低分段：减少高位无效冲刺，偏中低档与保底
    4: (2, -1, -1, -1),    # 低于 L：以较低层次和保底为主
}
BATCH4_PATTERNS = {
    0: (0, 0, -1),
    1: (0, 1, -1),
    2: (1, 2, -1),
    3: (2, -1, -1),
    4: (-1, -1, -1),
}
# 滑档特例：只填最高层次冲刺学校，不填稳妥/保底；数据仍完全合法、可复现。
SLIP_BATCH3_PATTERN = (0, 0, 0, 0)
SLIP_BATCH4_PATTERN = (0, 0, 0)


def validate_params(base_l: int, base_g1: int, grad_step: int, grad_cnt: int | None = None) -> int:
    if base_l is None or base_l <= 0:
        raise ValueError("L 必须大于 0")
    if base_g1 is None:
        raise ValueError("G1 必须提供；自动前 10% 模式需先生成考生分数")
    if base_g1 <= base_l:
        raise ValueError("G1 必须大于 L")
    if grad_step is None or grad_step <= 0:
        raise ValueError("Δ 必须大于 0")
    k_calc = math.ceil((base_g1 - base_l) / grad_step)
    if grad_cnt is not None and int(grad_cnt) != k_calc:
        raise ValueError(f"K 必须等于 ceil((G1-L)/Δ)={k_calc}，收到 {grad_cnt}")
    return k_calc


def compute_first_gradient(scores: list[int]) -> dict:
    """按系统 first_gradient 口径计算前 10% 边界分数线。

    target = ceil(有效考生数 / 10)，按分数降序累计，累计人数达到 target 的
    边界分数整组同分一并计入。返回建议线 base_g1 与统计信息。
    """
    if not scores:
        raise ValueError("有效考生数为 0，无法计算第一梯度线")
    counts: dict[int, int] = {}
    for score in scores:
        counts[score] = counts.get(score, 0) + 1
    total = len(scores)
    target = (total + 9) // 10
    included = 0
    boundary = None
    for score in sorted(counts, reverse=True):
        included += counts[score]
        if included >= target:
            boundary = score
            break
    if boundary is None:          # 理论上不可达，防御空值/异常输入
        raise ValueError("无法计算第一梯度线边界分数")
    return {"base_g1": boundary, "students": total, "target": target, "included": included}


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


def allocate_school_quotas(n_stu: int, n_high: int,
                           quota_ratio: float = DEFAULT_QUOTA_RATIO) -> list[int]:
    """按考生规模与配额比例确定性分配各高中总计划。

    - 总计划 ≈ 考生数 * quota_ratio（默认 50%，符合最新验收标准的约 50% 要求）；
    - 权重按学校序号确定性分层（60—140），形成热门/普通高中竞争差异；
    - 每校至少 2 个名额，保证完整切分（一批 10% / 二批 50% / 三批剩余）后三批均有正名额；
    - 极小规模下若受每校下限约束导致实际比例偏离，摘要中返回 quota_ratio_actual；
    - 同一参数结果完全确定，与调用顺序无关。
    """
    if n_stu is None or n_high is None:
        raise ValueError("学生数与高中数不能为空")
    if n_stu <= 0 or n_high <= 0:
        raise ValueError("学生数与高中数必须为正")
    quota_ratio_f = None
    try:
        quota_ratio_f = float(quota_ratio)
    except (TypeError, ValueError):
        pass
    if quota_ratio_f is None or not math.isfinite(quota_ratio_f) or not (0 < quota_ratio_f < 1):
        raise ValueError("配额比例 quota_ratio 必须在 (0, 1) 之间")
    ratio = quota_ratio_f
    target_total = max(2 * n_high, int(round(n_stu * ratio)))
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


def generate_scores(n_stu: int, rnd: random.Random,
                    mean: int = SCORE_MEAN, sd: int = SCORE_SD,
                    lo: int = SCORE_MIN, hi: int = SCORE_MAX) -> list[int]:
    """确定性截断正态分数（拒绝采样）；不在 300/800 等边界堆积截断样本。"""
    if n_stu <= 0:
        raise ValueError("学生数必须为正")
    scores: list[int] = []
    for _ in range(n_stu):
        for _attempt in range(MAX_SCORE_DRAW_ATTEMPTS):
            score = int(round(rnd.gauss(mean, sd)))
            if lo <= score <= hi:
                scores.append(score)
                break
        else:
            raise RuntimeError("分数抽样失败：截断正态在最大尝试次数内未落入有效区间")
    return scores


def assign_tie_numbers(scores: list[int], rnd: random.Random) -> list[int]:
    """同分内随机打乱分配 1..m 的 tie_no，保证 (score, tie_no) 唯一且可复现。"""
    by_score: dict[int, list[int]] = {}
    for idx, score in enumerate(scores):
        by_score.setdefault(score, []).append(idx)
    ties = [0] * len(scores)
    for score in sorted(by_score):
        idxs = by_score[score]
        rnd.shuffle(idxs)
        for tie, idx in enumerate(idxs, 1):
            ties[idx] = tie
    return ties


def build_school_tiers(schools: list[tuple[str, int]], max_tiers: int = 4
                       ) -> tuple[dict[str, int], dict[str, int], list[list[str]]]:
    """按确定性强度把学校分为至多 max_tiers 个非空层次。

    schools 为 (school_id, 强度值) 列表；强度越高层次序号越小（0 最强）。
    排序键包含 school_id 兜底，禁止依赖集合/字典遍历顺序。
    """
    if max_tiers < 1:
        raise ValueError("学校层次数必须至少为 1")
    if not schools:
        return {}, {}, []
    seen: set[str] = set()
    for sid, _strength in schools:
        if sid in seen:
            raise ValueError(f"学校列表存在重复 school_id: {sid}")
        seen.add(sid)
    ordered = sorted(schools, key=lambda x: (-int(x[1]), x[0]))
    n = len(ordered)
    n_tiers = min(int(max_tiers), n)
    tiers: list[list[str]] = [[] for _ in range(n_tiers)]
    tier_of: dict[str, int] = {}
    rank_of: dict[str, int] = {}
    for rank, (sid, _strength) in enumerate(ordered):
        tier = min(n_tiers - 1, rank * n_tiers // n)
        tier_of[sid] = tier
        rank_of[sid] = rank
        tiers[tier].append(sid)
    return tier_of, rank_of, tiers


def _resolve_pattern(pattern: tuple[int, ...], n_tiers: int) -> list[int]:
    """把含 -1/-2 的层次模板解析到实际层次数并裁剪到合法范围。"""
    if n_tiers <= 0:
        return []
    resolved: list[int] = []
    for item in pattern:
        if item == -1:
            idx = n_tiers - 1
        elif item == -2:
            idx = n_tiers - 2
        else:
            idx = item
        resolved.append(max(0, min(n_tiers - 1, idx)))
    return resolved


def _score_band(score: int, base_l: int, base_g1: int) -> int:
    """按考生分数相对 L、G1 的位置分为 5 档，用于选择冲稳保层次模板。"""
    if score >= base_g1:
        return 0
    span = base_g1 - base_l
    if score >= base_l + (span * 3) // 4:
        return 1
    if score >= base_l + (span * 2) // 5:
        return 2
    if score >= base_l:
        return 3
    return 4


def _choose_tiered_schools(tier_pools: list[list[str]], desired: list[int],
                           total_picks: int, rnd: random.Random,
                           rank_of: dict[str, int]) -> list[str]:
    """按目标层次模板为单个考生确定性抽取不重复学校，并按学校强度排序。

    - 同批次内不重复填报同一学校；
    - 每档使用 rnd.sample 抽取，受 seed 控制，结果确定且非简单取模轮转；
    - 学校池不足时按与目标层次的距离顺序补足，不会越界或崩溃；
    - 最终按 strength rank 升序排列，形成从冲到保的志愿梯度。
    """
    if total_picks <= 0 or not tier_pools:
        return []
    n_tiers = len(tier_pools)
    if not desired:
        desired = [0]
    mapped = [max(0, min(n_tiers - 1, int(x))) for x in desired[:total_picks]]
    while len(mapped) < total_picks:
        mapped.append(mapped[-1])

    need: dict[int, int] = {}
    for tier in mapped:
        need[tier] = need.get(tier, 0) + 1

    chosen: list[str] = []
    used: set[str] = set()
    for tier in sorted(need):
        pool = tier_pools[tier]
        if not pool:
            continue
        k = min(need[tier], len(pool))
        for sid in rnd.sample(pool, k):
            if sid not in used:
                chosen.append(sid)
                used.add(sid)

    missing = total_picks - len(chosen)
    if missing > 0:
        center = sorted(mapped)[len(mapped) // 2]
        tier_order = sorted(range(n_tiers), key=lambda t: (abs(t - center), t))
        for tier in tier_order:
            if missing <= 0:
                break
            available = [sid for sid in tier_pools[tier] if sid not in used]
            if not available:
                continue
            k = min(missing, len(available))
            for sid in rnd.sample(available, k):
                chosen.append(sid)
                used.add(sid)
                missing -= 1

    chosen.sort(key=lambda sid: rank_of[sid])
    return chosen


def _self_check(con: sqlite3.Connection, n_stu: int, n_high: int, n_jun: int,
                slip_count: int | None = None) -> None:
    """生成结束后在事务内执行 SQL 自检；任何不变量不满足立即抛错回滚。"""
    def count(sql: str, params: tuple = ()) -> int:
        return int(con.execute(sql, params).fetchone()[0])

    errors: list[str] = []
    n_stu_db = count("SELECT COUNT(*) FROM student WHERE year=2027 AND ver=1")
    if n_stu_db != n_stu:
        errors.append(f"考生数不符（期望 {n_stu}，实际 {n_stu_db}）")
    dup = count(
        "SELECT COUNT(*) FROM ("
        " SELECT 1 FROM student WHERE year=2027 AND ver=1"
        " GROUP BY total_score, tie_no HAVING COUNT(*) > 1)")
    if dup:
        errors.append(f"(score, tie_no) 重复 {dup} 组")
    bad_scores = count("SELECT COUNT(*) FROM student WHERE total_score < 0 OR total_score > 810")
    if bad_scores:
        errors.append(f"有 {bad_scores} 名考生分数越界")
    # 截断正态不应在 800 边界堆出大量同分；0.1% 阈值可区分旧 min/max 截断与新分布。
    boundary_800 = count("SELECT COUNT(*) FROM student WHERE total_score = 800")
    if boundary_800 > max(5, n_stu // 1000):
        errors.append(f"800 分边界堆积异常（{boundary_800} 人）")
    if count("SELECT COUNT(*) FROM school WHERE school_type='J'") != n_jun:
        errors.append("初中数量不符")
    if count("SELECT COUNT(*) FROM school WHERE school_type='H'") != n_high:
        errors.append("高中数量不符")

    bad_plan_sum = count(
        "SELECT COUNT(*) FROM ("
        " SELECT s.school_id FROM school s"
        " LEFT JOIN plan p ON p.school_id=s.school_id AND p.year=2027 AND p.ver=1"
        " WHERE s.school_type='H'"
        " GROUP BY s.school_id, s.total_quota"
        " HAVING IFNULL(SUM(p.init_quota),0) <> s.total_quota)")
    if bad_plan_sum:
        errors.append(f"有 {bad_plan_sum} 所高中计划切分不守恒")
    if count("SELECT COUNT(*) FROM plan WHERE init_quota < 0") > 0:
        errors.append("存在负数名额计划")

    bad_seq = count(
        "SELECT COUNT(*) FROM ("
        " SELECT student_id, batch, COUNT(*) c, MIN(vol_no) mn, MAX(vol_no) mx"
        " FROM volunteer GROUP BY student_id, batch"
        " HAVING mn <> 1 OR mx <> c OR mx > CASE batch"
        "   WHEN 1 THEN 1 WHEN 2 THEN 3 ELSE 6 END)")
    if bad_seq:
        errors.append(f"有 {bad_seq} 组志愿序号不连续或超上限")
    bad_dup_vol = count(
        "SELECT COUNT(*) FROM ("
        " SELECT 1 FROM volunteer GROUP BY student_id, batch, school_id"
        " HAVING COUNT(*) > 1)")
    if bad_dup_vol:
        errors.append(f"有 {bad_dup_vol} 组同批次重复学校志愿")
    bad_batch_school = count(
        "SELECT COUNT(*) FROM volunteer v JOIN school s ON s.school_id=v.school_id"
        " WHERE (v.batch=3 AND s.recv_batch<>3)"
        "    OR (v.batch=4 AND s.recv_batch<>4)"
        "    OR (v.batch=1 AND (s.recv_batch<>3 OR s.zz_flag<>1))"
        "    OR (v.batch=2 AND s.recv_batch<>3)")
    if bad_batch_school:
        errors.append(f"有 {bad_batch_school} 条志愿学校批次不匹配")
    bad_mb = count(
        "SELECT COUNT(*) FROM volunteer v JOIN student st ON st.student_id=v.student_id"
        " WHERE v.batch=2 AND NOT EXISTS ("
        "   SELECT 1 FROM plan p WHERE p.year=2027 AND p.ver=1"
        "     AND p.school_id=v.school_id AND p.batch=2 AND p.category='MB'"
        "     AND p.junior_id=st.junior_id AND p.status=1)")
    if bad_mb:
        errors.append(f"有 {bad_mb} 条二批志愿缺少对应初中子计划")
    bad_zz = count(
        "SELECT COUNT(*) FROM volunteer v"
        " LEFT JOIN zz_qualification z"
        "   ON z.student_id=v.student_id AND z.school_id=v.school_id"
        " WHERE v.batch=1 AND z.student_id IS NULL")
    if bad_zz:
        errors.append(f"有 {bad_zz} 条第一批志愿缺少自招资格")
    expected_slip = int(round(n_stu * SLIP_RATE))
    if slip_count is None:
        errors.append("滑档特例数量未传入自检")
    elif slip_count != min(n_stu, expected_slip):
        errors.append(f"滑档特例数量不符（期望 {min(n_stu, expected_slip)}，实际 {slip_count}）")
    elif n_stu >= 25:
        rate = slip_count / n_stu
        if not (0.03 <= rate <= 0.05):
            errors.append(f"滑档特例占比越界（{rate:.4f}，应在 3%—5%）")
    if errors:
        raise RuntimeError("生成数据自检失败：" + "；".join(errors))


def build(out: pathlib.Path, n_stu: int, n_high: int, n_jun: int, seed: int,
          base_l: int = 500, base_g1: int | None = None, grad_step: int = 40,
          grad_cnt: int | None = None,
          quota_ratio: float = DEFAULT_QUOTA_RATIO) -> dict:
    t0 = time.perf_counter()
    out = pathlib.Path(out)
    if n_stu is None or n_high is None or n_jun is None:
        raise ValueError("学生数、高中数、初中数不能为空")
    if seed is None:
        raise ValueError("随机种子 seed 不能为空")
    if n_stu <= 0 or n_high <= 0:
        raise ValueError("学生数与高中数必须为正")
    if n_jun <= 0:
        raise ValueError("初中数必须为正")
    if base_l is None or base_l <= 0:
        raise ValueError("L 必须大于 0")
    if grad_step is None or grad_step <= 0:
        raise ValueError("Δ 必须大于 0")
    L, STEP = int(base_l), int(grad_step)
    run_db = (ROOT / "data" / "zk_sim.db").resolve()
    if out.resolve() == run_db:
        raise ValueError("禁止覆盖当前运行库 data/zk_sim.db，请使用独立 --out 文件")
    school_quotas = allocate_school_quotas(n_stu, n_high, quota_ratio)
    if base_g1 is not None:
        validate_params(L, base_g1, STEP, grad_cnt)

    phases: dict[str, float] = {}
    t_phase = time.perf_counter()

    # ---- 1) 分数（截断正态拒绝采样）与同分序号 ----
    rnd = random.Random(seed)
    scores = generate_scores(n_stu, rnd)
    ties = assign_tie_numbers(scores, rnd)
    auto_g1 = base_g1 is None
    g1_target: int | None = None
    g1_included: int | None = None
    if auto_g1:
        g1_info = compute_first_gradient(scores)
        G1 = int(g1_info["base_g1"])
        g1_target = int(g1_info["target"])
        g1_included = int(g1_info["included"])
        if G1 <= L:
            raise ValueError(
                f"自动计算的第一梯度线 G1={G1} 必须大于最低控制线 L={L}；"
                "请调整 --base-l 或分数生成参数，禁止生成非法版本")
    else:
        G1 = int(base_g1)
    K = validate_params(L, G1, STEP, grad_cnt)

    # 滑档特例：在全体考生中确定性抽取 4%（极小规模按四舍五入，允许 0 人）
    slip_count = min(n_stu, int(round(n_stu * SLIP_RATE)))
    slip_pool = list(range(n_stu))
    rnd.shuffle(slip_pool)
    slip_indices = set(slip_pool[:slip_count])
    phases["scores"] = round(time.perf_counter() - t_phase, 3)

    # ---- 2) 内存中准备初中、高中、层次与计划 ----
    t_phase = time.perf_counter()
    juniors = [f"J{i:04d}" for i in range(1, n_jun + 1)]
    raw_highs: list[tuple[str, int, int, int]] = []
    for i in range(1, n_high + 1):
        sid = f"H{i:03d}"
        recv = 3 if i % 3 else 4
        total = school_quotas[i - 1]
        weight = 60 + (i * 37) % 81
        raw_highs.append((sid, recv, total, weight))
    recv3_sids = [sid for sid, recv, _total, _weight in raw_highs if recv == 3]
    zz_sids = set(recv3_sids[:max(1, len(recv3_sids) // 10)] if recv3_sids else [])
    highs = [(sid, f"高中{i}", recv, (1 if sid in zz_sids else 0), total)
             for i, (sid, recv, total, _weight) in enumerate(raw_highs, 1)]

    # 学校层次：按招生名额加权确定性强度分层（名额相同由权重与校号兜底）
    strength3 = [(sid, total * 1000 + weight)
                 for sid, recv, total, weight in raw_highs if recv == 3]
    strength4 = [(sid, total * 1000 + weight)
                 for sid, recv, total, weight in raw_highs if recv == 4]
    _tier3, rank_of3, tiers3 = build_school_tiers(strength3)
    _tier4, rank_of4, tiers4 = build_school_tiers(strength4)

    plans: list[tuple] = []          # (school, batch, category, junior_id, init_quota, ctrl)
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

    mb_school_of: dict[str, list[str]] = {}
    for sid in sorted(mb_partners):
        for junior_id in mb_partners[sid]:
            mb_school_of.setdefault(junior_id, []).append(sid)

    scale_cfg = {
        "students": n_stu, "high": n_high, "juniors": n_jun,
        "base_l": L, "base_g1": G1, "grad_step": STEP, "grad_cnt": K,
        "quota_ratio": float(quota_ratio),
        "auto_g1": bool(auto_g1),
        "g1_target": g1_target, "g1_included": g1_included,
        "score_dist": "truncated_normal(610,65,300,810)",
        "volunteer_profile": {
            "batch3": 4, "batch4": 3, "batch2": 1, "batch1_qualified": 1,
            "slip_rate_target": SLIP_RATE,
            "slip_cases": slip_count,
            "slip_rate": round(slip_count / n_stu, 4),
            "batch3_tiers": len(tiers3),
            "batch4_tiers": len(tiers4),
        },
    }
    scale_json = json.dumps(scale_cfg, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    phases["prepare"] = round(time.perf_counter() - t_phase, 3)

    # ---- 3) 原子写入临时库，全部成功后 os.replace ----
    tmp_path: pathlib.Path | None = None
    con: sqlite3.Connection | None = None
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{out.name}.", suffix=".tmp",
                                        dir=str(out.parent))
        os.close(fd)
        tmp_path = pathlib.Path(tmp_name)

        t_phase = time.perf_counter()
        con = sqlite3.connect(str(tmp_path), isolation_level=None)
        con.execute("PRAGMA journal_mode=OFF")
        con.execute("PRAGMA synchronous=OFF")
        con.execute("PRAGMA foreign_keys=ON")
        con.executescript(SCHEMA.read_text(encoding="utf-8"))
        phases["schema"] = round(time.perf_counter() - t_phase, 3)

        t_phase = time.perf_counter()
        con.execute("BEGIN")
        con.execute(
            "INSERT INTO sys_version (year, ver, base_l, base_g1, grad_step, grad_cnt,"
            " ctrl_b1, ctrl_b2, ctrl_b3, ctrl_b4, zz_rate, p2_rate, seed, scale_cfg, status, remark)"
            " VALUES (2027,1,?,?,?,?,?,?,?,?,10,50,?,?,1,?)",
            (L, G1, STEP, K, L, L, L, L, seed, scale_json, "大数据压测集"))

        con.executemany(
            "INSERT INTO school (school_id, school_name, school_type, district, status)"
            " VALUES (?,?, 'J', ?, 1)",
            [(j, f"初中{j}", f"区{int(j[1:]) % 11 + 1}") for j in juniors])
        con.executemany(
            "INSERT INTO school (school_id, school_name, school_type, district, recv_batch,"
            " zz_flag, total_quota, status) VALUES (?,?, 'H', ?,?,?,?,1)",
            [(sid, name, f"区{int(sid[1:]) % 11 + 1}", recv, zz, total)
             for sid, name, recv, zz, total in highs])
        con.executemany(
            "INSERT INTO plan (year, ver, school_id, batch, category, junior_id, init_quota, ctrl_line, status)"
            " VALUES (2027,1,?,?,?,?,?,?,1)",
            [(p[0], p[1], p[2], p[3], p[4], p[5]) for p in plans])
        phases["plans"] = round(time.perf_counter() - t_phase, 3)

        t_phase = time.perf_counter()
        stu_rows: list[tuple] = [
            (f"S{i:06d}", f"考生{i:06d}", juniors[(i * 13) % n_jun], scores[i - 1], ties[i - 1])
            for i in range(1, n_stu + 1)
        ]
        con.executemany(
            "INSERT INTO student (student_id, name, junior_id, total_score, tie_no, year, ver, status)"
            " VALUES (?,?,?,?,?,2027,1,1)", stu_rows)
        phases["students"] = round(time.perf_counter() - t_phase, 3)

        t_phase = time.perf_counter()
        # 自招资格：各 ZZ 学校分别从不同考生中按分数取 60 人，同一考生至多 1 所学校。
        zz_schools = [h[0] for h in highs if h[3]]
        zz_plan_schools = {p[0] for p in plans if p[1] == 1}
        zz_rows: list[tuple] = []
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
            for rank, (sc, st) in enumerate(picked, 1):
                zz_rows.append((st, sid, 1, rank, sc))
        con.executemany(
            "INSERT INTO zz_qualification (student_id, school_id, qual_status, rank_no, score_snapshot)"
            " VALUES (?,?,?,?,?)", zz_rows)
        zz_by_stu: dict[str, list[str]] = {}
        for st, school_id, _q, _rank, _s in zz_rows:
            zz_by_stu.setdefault(st, []).append(school_id)
        for st in zz_by_stu:
            zz_by_stu[st].sort()
        phases["zz"] = round(time.perf_counter() - t_phase, 3)

        t_phase = time.perf_counter()
        # 志愿：三批 4 个 + 四批 3 个 + 二批 1 个（本校有 MB 的高中）+ 一批 1 个（有资格）。
        # 按分数分档和学校层次生成“冲—稳—保”梯度；滑档特例只填最高两档冲刺、不填保底。
        vol_batch: list[tuple] = []
        vol_sql = ("INSERT INTO volunteer (student_id, batch, vol_no, school_id, valid_flag)"
                   " VALUES (?,?,?,?,1)")

        def flush_volunteers() -> None:
            if vol_batch:
                con.executemany(vol_sql, vol_batch)  # type: ignore[union-attr]
                vol_batch.clear()

        for i, (sid, _name, junior, score, _tie) in enumerate(stu_rows):
            band = _score_band(score, L, G1)
            is_slip = i in slip_indices
            if tiers3:
                pattern3 = SLIP_BATCH3_PATTERN if is_slip else BATCH3_PATTERNS[band]
                desired3 = _resolve_pattern(pattern3, len(tiers3))
                for k, school_id in enumerate(
                        _choose_tiered_schools(tiers3, desired3, 4, rnd, rank_of3), 1):
                    vol_batch.append((sid, 3, k, school_id))
            if tiers4:
                pattern4 = SLIP_BATCH4_PATTERN if is_slip else BATCH4_PATTERNS[band]
                desired4 = _resolve_pattern(pattern4, len(tiers4))
                for k, school_id in enumerate(
                        _choose_tiered_schools(tiers4, desired4, 3, rnd, rank_of4), 1):
                    vol_batch.append((sid, 4, k, school_id))
            pool = mb_school_of.get(junior)
            if pool:
                vol_batch.append((sid, 2, 1, pool[i % len(pool)]))
            qualified = zz_by_stu.get(sid)
            if qualified:
                vol_batch.append((sid, 1, 1, qualified[0]))
            if len(vol_batch) >= 20000:
                flush_volunteers()
        flush_volunteers()
        phases["volunteers"] = round(time.perf_counter() - t_phase, 3)

        t_phase = time.perf_counter()
        _self_check(con, n_stu, n_high, n_jun, slip_count)
        phases["self_check"] = round(time.perf_counter() - t_phase, 3)

        # data_hash 必须在全部数据、版本参数（含 scale_cfg）落库后计算并写回。
        t_phase = time.perf_counter()
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from engine.precheck import data_hash
        digest = data_hash(con, 2027, 1)
        con.execute("UPDATE sys_version SET data_hash=? WHERE year=2027 AND ver=1", (digest,))
        con.execute("COMMIT")
        phases["data_hash"] = round(time.perf_counter() - t_phase, 3)

        score_min, score_max, score_800 = con.execute(
            "SELECT MIN(total_score), MAX(total_score),"
            " SUM(CASE WHEN total_score=800 THEN 1 ELSE 0 END) FROM student").fetchone()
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
            "base_g1_auto": bool(auto_g1),
            "g1_target": g1_target, "g1_included": g1_included,
            "seed": seed,
            "quota_ratio": float(quota_ratio),
            "quota_ratio_actual": round(
                (con.execute("SELECT SUM(init_quota) FROM plan").fetchone()[0] or 0) / n_stu, 4),
            "slip_cases": slip_count,
            "slip_rate": round(slip_count / n_stu, 4),
            "score_min": score_min, "score_max": score_max, "score_800": int(score_800 or 0),
            "data_hash": digest,
            "phase_seconds": phases,
            "seconds": round(time.perf_counter() - t0, 2),
            "db": str(out),
        }
        con.close()
        con = None
        os.replace(tmp_path, out)
        tmp_path = None
    except Exception:
        if con is not None:
            try:
                if con.in_transaction:
                    con.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            try:
                con.close()
            except sqlite3.Error:
                pass
        if tmp_path is not None:
            for suffix in ("", "-journal", "-wal", "-shm"):
                try:
                    pathlib.Path(str(tmp_path) + suffix).unlink()
                except FileNotFoundError:
                    pass
                except OSError:
                    pass
        raise
    return counts


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "data" / "zk_big.db"))
    ap.add_argument("--students", type=int, default=150000)
    ap.add_argument("--schools", type=int, default=150)
    ap.add_argument("--juniors", type=int, default=500)
    ap.add_argument("--seed", type=int, default=2027)
    ap.add_argument("--base-l", type=int, default=500)
    ap.add_argument("--base-g1", type=int, default=None,
                    help="显式覆盖第一梯度线；不传时自动按全体考生前 10% 边界分数计算")
    ap.add_argument("--grad-step", type=int, default=40)
    ap.add_argument("--grad-cnt", type=int, default=None)
    ap.add_argument("--quota-ratio", type=float, default=DEFAULT_QUOTA_RATIO,
                    help="普高计划总量占考生数比例（默认 0.50，建议 0.45—0.55）")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    out = pathlib.Path(a.out)
    run_db = (ROOT / "data" / "zk_sim.db").resolve()
    if out.resolve() == run_db:
        print(json.dumps({"ok": False, "code": "OUT_FORBIDDEN",
                          "msg": "禁止覆盖当前运行库 data/zk_sim.db"}, ensure_ascii=False))
        return 2
    if out.exists() and not a.force:
        print(json.dumps({"ok": False, "code": "OUT_EXISTS",
                          "msg": "目标文件已存在，加 --force 覆盖或换用新的 --out 文件名"},
                         ensure_ascii=False))
        return 2
    try:
        counts = build(out, a.students, a.schools, a.juniors, a.seed,
                       base_l=a.base_l, base_g1=a.base_g1, grad_step=a.grad_step,
                       grad_cnt=a.grad_cnt, quota_ratio=a.quota_ratio)
    except ValueError as e:
        print(json.dumps({"ok": False, "code": "PARAM_INVALID", "msg": str(e)}, ensure_ascii=False))
        return 2
    except RuntimeError as e:
        print(json.dumps({"ok": False, "code": "GEN_FAILED", "msg": str(e)},
                         ensure_ascii=False))
        return 3
    except sqlite3.Error:
        print(json.dumps({"ok": False, "code": "GEN_DB_ERROR",
                          "msg": "生成数据库失败，请检查磁盘空间与写入权限"}, ensure_ascii=False))
        return 4
    print(json.dumps({"ok": True, **counts}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())