# -*- coding: utf-8 -*-
"""模拟数据生成最新验收标准回归：可复现、前 10% G1、50% 配额、梯度志愿与滑档特例。

覆盖范围与 15 万生成器一致，但用小规模（2000 人）现场生成，不读写 data/ 下任何既有库。
"""
from __future__ import annotations

import math
import pathlib
import random
import shutil
import sqlite3
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine import check as check_mod  # noqa: E402
from engine import precheck  # noqa: E402
from engine.batch import run_engine  # noqa: E402
from scripts import gen_bigdata  # noqa: E402

YEAR, VER = 2027, 1


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    out = tmp_path_factory.mktemp("gen_std") / "zk_gen_2027_2000.db"
    counts = gen_bigdata.build(out, n_stu=2000, n_high=30, n_jun=20, seed=2027)
    return out, counts


def _connect(path: pathlib.Path) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


def _sql_top10_g1(con: sqlite3.Connection) -> tuple[int, int, int]:
    total = con.execute(
        "SELECT COUNT(*) FROM student WHERE year=? AND ver=? AND status=1",
        (YEAR, VER)).fetchone()[0]
    target = (total + 9) // 10
    included = 0
    boundary = 0
    for score, cnt in con.execute(
            "SELECT total_score, COUNT(*) FROM student WHERE year=? AND ver=? AND status=1"
            " GROUP BY total_score ORDER BY total_score DESC", (YEAR, VER)):
        included += cnt
        if included >= target:
            boundary = score
            break
    return boundary, target, included


def _load_school_tiers(con: sqlite3.Connection):
    rows = con.execute(
        "SELECT school_id, recv_batch, total_quota FROM school"
        " WHERE school_type='H' ORDER BY school_id").fetchall()
    s3, s4 = [], []
    for row in rows:
        idx = int(row["school_id"][1:])
        weight = 60 + (idx * 37) % 81
        strength = int(row["total_quota"]) * 1000 + weight
        (s3 if row["recv_batch"] == 3 else s4).append((row["school_id"], strength))
    _, _, tiers3 = gen_bigdata.build_school_tiers(s3)
    _, _, tiers4 = gen_bigdata.build_school_tiers(s4)
    tier_of3 = {sid: t for t, pool in enumerate(tiers3) for sid in pool}
    tier_of4 = {sid: t for t, pool in enumerate(tiers4) for sid in pool}
    return tier_of3, tier_of4, tiers3, tiers4


def test_scores_no_boundary_pile_and_ties_unique(generated):
    # 直接验证分数抽样：拒绝采样不在 300/800/810 边界堆积
    scores = gen_bigdata.generate_scores(20000, random.Random(42))
    assert min(scores) >= 300 and max(scores) <= 810
    assert sum(1 for s in scores if s == 800) < 20, "800 分边界不应堆积截断样本"
    assert sum(1 for s in scores if s == 300) < 20, "300 分边界不应堆积截断样本"
    assert len(set(scores)) > 100

    out, _counts = generated
    con = _connect(out)
    try:
        assert con.execute(
            "SELECT COUNT(*) FROM student WHERE total_score < 0 OR total_score > 810"
        ).fetchone()[0] == 0
        assert con.execute(
            "SELECT COUNT(*) FROM (SELECT 1 FROM student WHERE year=? AND ver=?"
            " GROUP BY total_score, tie_no HAVING COUNT(*)>1)", (YEAR, VER)
        ).fetchone()[0] == 0
        # 同分内 tie_no 为 1..m 随机排列，不应按 student_id 完全递增
        same = con.execute(
            "SELECT total_score, COUNT(*) c FROM student GROUP BY total_score"
            " HAVING c >= 10 ORDER BY c DESC LIMIT 1").fetchone()
        assert same is not None
        ties = [r[0] for r in con.execute(
            "SELECT tie_no FROM student WHERE total_score=? ORDER BY student_id",
            (same["total_score"],))]
        assert sorted(ties) == list(range(1, len(ties) + 1))
        assert ties != sorted(ties)
    finally:
        con.close()


def test_reproducible_same_seed_hash_and_data(generated, tmp_path):
    out, c1 = generated
    out2 = tmp_path / "repeat.db"
    c2 = gen_bigdata.build(out2, n_stu=2000, n_high=30, n_jun=20, seed=2027)
    for key in ("students", "plans", "volunteers", "quota", "base_g1",
                "grad_cnt", "data_hash", "slip_cases"):
        assert c1[key] == c2[key], key
    assert c1["data_hash"] != ""
    con1, con2 = _connect(out), _connect(out2)
    try:
        h1 = precheck.data_hash(con1, YEAR, VER)
        h2 = precheck.data_hash(con2, YEAR, VER)
        assert h1 == h2 == c1["data_hash"]
        assert con1.execute("SELECT data_hash FROM sys_version").fetchone()[0] == h1
        assert con2.execute("SELECT data_hash FROM sys_version").fetchone()[0] == h2
        # 三层关键数据逐行一致（含顺序）
        assert [tuple(r) for r in con1.execute(
            "SELECT student_id, junior_id, total_score, tie_no FROM student"
            " ORDER BY student_id")] == [tuple(r) for r in con2.execute(
            "SELECT student_id, junior_id, total_score, tie_no FROM student"
            " ORDER BY student_id")]
        assert [tuple(r) for r in con1.execute(
            "SELECT student_id, batch, vol_no, school_id FROM volunteer"
            " ORDER BY student_id, batch, vol_no")] == [tuple(r) for r in con2.execute(
            "SELECT student_id, batch, vol_no, school_id FROM volunteer"
            " ORDER BY student_id, batch, vol_no")]
    finally:
        con1.close()
        con2.close()


def test_auto_g1_equals_top10_boundary_and_k(generated):
    out, counts = generated
    con = _connect(out)
    try:
        g1, target, included = _sql_top10_g1(con)
        ver = con.execute(
            "SELECT base_l, base_g1, grad_step, grad_cnt, ctrl_b1, ctrl_b2,"
            " ctrl_b3, ctrl_b4, scale_cfg FROM sys_version").fetchone()
        assert counts["base_g1_auto"] is True
        assert counts["base_g1"] == g1 == ver["base_g1"]
        assert counts["g1_target"] == target == 200
        assert counts["g1_included"] == included
        expected_k = math.ceil((g1 - ver["base_l"]) / ver["grad_step"])
        assert counts["grad_cnt"] == expected_k == ver["grad_cnt"]
        assert counts["bands"] == expected_k + 1
        assert ver["ctrl_b1"] == ver["ctrl_b2"] == ver["ctrl_b3"] == ver["ctrl_b4"] == ver["base_l"]
        import json
        scale = json.loads(ver["scale_cfg"])
        assert scale["auto_g1"] is True
        assert scale["base_g1"] == g1 and scale["grad_cnt"] == expected_k
        assert scale["g1_target"] == target and scale["g1_included"] == included
    finally:
        con.close()


def test_auto_g1_invalid_l_or_k_raises_and_leaves_no_file(tmp_path):
    bad_g1 = tmp_path / "bad_g1.db"
    with pytest.raises(ValueError, match="第一梯度线"):
        gen_bigdata.build(bad_g1, n_stu=50, n_high=3, n_jun=2, seed=1, base_l=810)
    assert not bad_g1.exists()
    assert not list(tmp_path.glob(f".{bad_g1.name}.*.tmp"))

    bad_k = tmp_path / "bad_k.db"
    with pytest.raises(ValueError, match="K 必须"):
        gen_bigdata.build(bad_k, n_stu=200, n_high=6, n_jun=3, seed=1,
                          base_l=500, grad_step=40, grad_cnt=99)
    assert not bad_k.exists()


def test_quota_default_half_and_plan_conservation(generated, tmp_path):
    out, counts = generated
    assert counts["quota_ratio"] == 0.50
    assert counts["quota"] == 1000
    assert counts["quota_ratio_actual"] == 0.5
    con = _connect(out)
    try:
        quota_sum = con.execute("SELECT SUM(init_quota) FROM plan").fetchone()[0]
        assert quota_sum == counts["quota"] == 1000
        assert con.execute("SELECT COUNT(*) FROM plan WHERE init_quota < 0").fetchone()[0] == 0
        for h in con.execute(
                "SELECT school_id, recv_batch, zz_flag, total_quota FROM school"
                " WHERE school_type='H' ORDER BY school_id"):
            plans = con.execute(
                "SELECT batch, category, init_quota, junior_id FROM plan"
                " WHERE school_id=? ORDER BY plan_id", (h["school_id"],)).fetchall()
            assert sum(p["init_quota"] for p in plans) == h["total_quota"]
            if h["recv_batch"] == 4:
                assert all(p["batch"] == 4 and p["category"] == "TK" for p in plans)
                assert h["zz_flag"] == 0
            else:
                p1 = sum(p["init_quota"] for p in plans if p["batch"] == 1)
                p2 = sum(p["init_quota"] for p in plans if p["batch"] == 2)
                p3 = sum(p["init_quota"] for p in plans if p["batch"] == 3)
                assert p1 == (h["total_quota"] * 10 // 100 if h["zz_flag"] else 0)
                assert p2 == h["total_quota"] * 50 // 100
                assert p3 == h["total_quota"] - p1 - p2 and p3 > 0
                subplans = [p for p in plans if p["batch"] == 2]
                assert all(p["category"] == "MB" and p["junior_id"] for p in subplans)
                assert all(p["init_quota"] > 0 for p in subplans)
    finally:
        con.close()

    # 极小规模受每校 2 人下限约束时实际比例如实返回，且计划守恒、无负数
    tiny_out = tmp_path / "tiny.db"
    tiny = gen_bigdata.build(tiny_out, n_stu=4, n_high=3, n_jun=1, seed=5)
    assert tiny["quota_ratio"] == 0.5
    assert tiny["quota"] == 6 and tiny["quota_ratio_actual"] == 1.5
    con = _connect(tiny_out)
    try:
        assert con.execute(
            "SELECT COUNT(*) FROM plan WHERE init_quota < 0").fetchone()[0] == 0
        assert con.execute("SELECT SUM(init_quota) FROM plan").fetchone()[0] == 6
    finally:
        con.close()
    # 显式 quota_ratio 可配置
    assert sum(gen_bigdata.allocate_school_quotas(1000, 10, quota_ratio=0.6)) == 600
    with pytest.raises(ValueError):
        gen_bigdata.allocate_school_quotas(100, 5, quota_ratio=1.2)


def test_volunteers_legal_gradient_and_slip_cases(generated):
    out, counts = generated
    con = _connect(out)
    try:
        n_stu = counts["students"]
        assert counts["volunteers"] == n_stu * 8 + counts["zz"]
        # 全量合法性（与 precheck / 自检同口径的独立复核）
        assert con.execute(
            "SELECT COUNT(*) FROM (SELECT student_id, batch, COUNT(*) c, MIN(vol_no) mn,"
            " MAX(vol_no) mx FROM volunteer GROUP BY student_id, batch"
            " HAVING mn<>1 OR mx<>c OR mx > CASE batch WHEN 1 THEN 1 WHEN 2 THEN 3 ELSE 6 END)"
        ).fetchone()[0] == 0
        assert con.execute(
            "SELECT COUNT(*) FROM (SELECT 1 FROM volunteer"
            " GROUP BY student_id, batch, school_id HAVING COUNT(*)>1)"
        ).fetchone()[0] == 0
        assert con.execute(
            "SELECT COUNT(*) FROM volunteer v JOIN school s ON s.school_id=v.school_id"
            " WHERE (v.batch=3 AND s.recv_batch<>3) OR (v.batch=4 AND s.recv_batch<>4)"
            "    OR (v.batch=1 AND (s.recv_batch<>3 OR s.zz_flag<>1))"
            "    OR (v.batch=2 AND s.recv_batch<>3)").fetchone()[0] == 0
        assert con.execute(
            "SELECT COUNT(*) FROM volunteer v LEFT JOIN zz_qualification z"
            " ON z.student_id=v.student_id AND z.school_id=v.school_id"
            " WHERE v.batch=1 AND z.student_id IS NULL").fetchone()[0] == 0
        assert con.execute(
            "SELECT COUNT(*) FROM volunteer v JOIN student st ON st.student_id=v.student_id"
            " WHERE v.batch=2 AND NOT EXISTS (SELECT 1 FROM plan p"
            "   WHERE p.school_id=v.school_id AND p.batch=2 AND p.category='MB'"
            "     AND p.junior_id=st.junior_id AND p.year=? AND p.ver=?)",
            (YEAR, VER)).fetchone()[0] == 0

        tier_of3, tier_of4, tiers3, tiers4 = _load_school_tiers(con)
        assert len(tiers3) == 4 and len(tiers4) == 4
        vol3: dict[str, list[str]] = {}
        vol4: dict[str, list[str]] = {}
        for r in con.execute(
                "SELECT student_id, batch, school_id FROM volunteer"
                " WHERE batch IN (3,4) ORDER BY student_id, batch, vol_no"):
            (vol3 if r["batch"] == 3 else vol4).setdefault(r["student_id"], []).append(r["school_id"])
        students = con.execute(
            "SELECT student_id, total_score FROM student ORDER BY student_id").fetchall()
        assert len(vol3) == n_stu and len(vol4) == n_stu

        slip_ids = set()
        band_tiers3: dict[int, list[float]] = {b: [] for b in range(5)}
        band_tiers4: dict[int, list[float]] = {b: [] for b in range(5)}
        for row in students:
            sid, score = row["student_id"], row["total_score"]
            t3 = [tier_of3[s] for s in vol3[sid]]
            t4 = [tier_of4[s] for s in vol4[sid]]
            assert t3 == sorted(t3) and t4 == sorted(t4), "同批志愿应按学校强度形成梯度顺序"
            is_slip = 3 not in t3
            if is_slip:
                slip_ids.add(sid)
                assert set(t3) <= {0} and set(t4) <= {0}
            else:
                band = gen_bigdata._score_band(score, 500, counts["base_g1"])
                band_tiers3[band].append(sum(t3) / len(t3))
                band_tiers4[band].append(sum(t4) / len(t4))

        assert len(slip_ids) == counts["slip_cases"] == 80
        assert 0.03 <= counts["slip_rate"] <= 0.05
        assert counts["slip_rate"] == pytest.approx(80 / 2000)
        avgs3 = [sum(band_tiers3[b]) / len(band_tiers3[b]) for b in range(5)]
        avgs4 = [sum(band_tiers4[b]) / len(band_tiers4[b]) for b in range(5)]
        assert avgs3[0] < avgs3[1] < avgs3[2] < avgs3[3] < avgs3[4], avgs3
        # 第四批学校较少时最后一档可能不足 3 所，按距离安全补足，因此允许相邻档均值相等但不得倒挂
        assert all(avgs4[i] <= avgs4[i + 1] for i in range(4)), avgs4
        assert avgs4[0] < avgs4[-1]
        assert avgs3[0] < avgs3[-1] and avgs4[0] < avgs4[-1]
    finally:
        con.close()


def test_precheck_and_full_engine_on_generated_copy(generated, tmp_path):
    out, _counts = generated
    db_copy = tmp_path / "run_copy.db"
    shutil.copyfile(out, db_copy)
    con = _connect(db_copy)
    try:
        items = precheck.run(con, year=YEAR, ver=VER, run_id=-1)
        blocking = [(i.code, i.rows) for i in items if i.level == "阻塞" and not i.ok]
        assert blocking == [], blocking
        res = run_engine(con, year=YEAR, ver=VER, run_code="GEN-STD-R01")
        con.commit()
        assert res["ok"] is True
        checks = check_mod.verify(con, res["run_id"])
        assert checks and all(c.ok for c in checks), [(c.code, c.detail) for c in checks if not c.ok]
        assert con.execute("SELECT COUNT(*) FROM admission").fetchone()[0] == res["admitted"]
    finally:
        con.close()


def test_failed_generation_preserves_existing_output_and_cleans_temp(generated, tmp_path, monkeypatch):
    out, _counts = generated
    before = out.read_bytes()

    def boom(*_args, **_kwargs):
        raise RuntimeError("生成数据自检失败：模拟中途失败")

    monkeypatch.setattr(gen_bigdata, "_self_check", boom)
    with pytest.raises(RuntimeError, match="模拟中途失败"):
        gen_bigdata.build(out, n_stu=200, n_high=6, n_jun=4, seed=77)
    assert out.read_bytes() == before, "失败的生成不得破坏已有输出文件"
    assert not list(out.parent.glob(f".{out.name}.*.tmp")), "失败后应清理临时库文件"