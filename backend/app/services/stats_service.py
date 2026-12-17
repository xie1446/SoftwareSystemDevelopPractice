# -*- coding: utf-8 -*-
"""统计服务：总览、计划明细、分数分布、原因分布、倒挂。"""
from __future__ import annotations

import sqlite3
from collections import Counter

from .. import engine_adapter as engine
from ..repositories import stats as repo
from . import snapshot_store

REASON_TITLE = {
    "N-01": "低于控制线", "N-02": "未达计划控制线", "N-03": "未获自主招生资格",
    "N-04": "未填报该批次志愿", "N-05": "本校无名额", "N-06": "志愿无效",
    "N-07": "计划在更早轮次已满", "N-08": "同轮次排序靠后",
    "N-09": "前批已录取", "N-10": "全部批次结束仍未录取",
}


def _reason_distribution_on(rcon, run_id: int) -> list[dict]:
    rows = repo.reason_counts(rcon, run_id)
    codes = engine.judge_many(rcon, run_id, [r["student_id"] for r in rows])
    counter = Counter()
    samples = {}
    for r in rows:
        code = codes[r["student_id"]]
        counter[code] += 1
        samples.setdefault(code, []).append(
            {"student_id": r["student_id"], "total_score": r["total_score"]})
    total = sum(counter.values()) or 1
    return [{"code": c, "title": REASON_TITLE.get(c, c), "count": n,
             "share": round(n / total, 4), "samples": samples[c][:10]}
            for c, n in counter.most_common()]


def reason_distribution(con, run_id: int) -> list[dict]:
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        return _reason_distribution_on(rcon, run_id)


def overview(con, run_id: int) -> dict:
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        data = repo.overview(rcon, run_id)
        data["reasons"] = _reason_distribution_on(rcon, run_id)
    return data


def plans(con, run_id: int) -> list[dict]:
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        return repo.plan_stats(rcon, run_id)


def score_distribution(con, run_id: int, bucket: int = 10) -> list[dict]:
    if bucket not in (5, 10, 20):
        bucket = 10
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        return repo.score_buckets(rcon, run_id, bucket)


def inversion(con, run_id: int) -> dict:
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        rows = repo.inversion(rcon, run_id)
    return {"items": rows, "count": len(rows),
            "note": "同一高中：二批子计划最低分 > 三批统招最低分即记倒挂；无三批录取的学校不参与比较"}