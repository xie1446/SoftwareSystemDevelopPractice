# -*- coding: utf-8 -*-
"""统计服务：总览、计划明细、分数/梯度分布、四级统计、原因分布与下钻、倒挂。"""
from __future__ import annotations

import sqlite3
from collections import Counter

from .. import engine_adapter as engine
from ..repositories import stats as repo
from ..repositories import catalog as catalog_repo
from . import snapshot_store

REASON_TITLE = {
    "N-01": "低于控制线", "N-02": "未达计划控制线", "N-03": "未获自主招生资格",
    "N-04": "未填报该批次志愿", "N-05": "本校无名额", "N-06": "志愿无效",
    "N-07": "计划在更早轮次已满", "N-08": "同轮次排序靠后",
    "N-09": "前批已录取", "N-10": "全部批次结束仍未录取",
}

LEVEL_CALIBER = {
    "school": "学校总体：该校所有计划（含一批、二批子计划、三/四批统招）的汇总，名额与录取均按有效计划口径",
    "school_batch": "学校×批次：同校同批次计划汇总；最低分取批次内计划最低录取分的最小值，末位考生取该批次实际投档录取日志最后写入的考生",
    "school_batch_category": "学校×批次×类别：在上一级基础上按 ZZ/MB/TK 类别汇总",
    "plan": "计划级：每个招生计划（含二批各初中子计划）单独统计；最低录取分与末位考生为两个独立字段，无人录取统一显示“无”",
}


def _reason_groups(rcon, run_id: int):
    rows = repo.reason_counts(rcon, run_id)
    codes = engine.judge_many(rcon, run_id, [r["student_id"] for r in rows])
    groups: dict[str, list[dict]] = {}
    for r in rows:
        code = codes[r["student_id"]]
        item = dict(r)
        item["reason_code"] = code
        item["reason_title"] = REASON_TITLE.get(code, code)
        groups.setdefault(code, []).append(item)
    return groups


def _reason_distribution_on(rcon, run_id: int) -> list[dict]:
    groups = _reason_groups(rcon, run_id)
    total = sum(len(v) for v in groups.values()) or 1
    return [{"code": c, "title": REASON_TITLE.get(c, c), "count": len(groups[c]),
             "share": round(len(groups[c]) / total, 4),
             "samples": groups[c][:10], "student_count": len(groups[c])}
            for c in sorted(groups, key=lambda x: (-len(groups[x]), x))]


def reason_distribution(con, run_id: int) -> list[dict]:
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        return _reason_distribution_on(rcon, run_id)


def reason_students(con, run_id: int, code: str, *, page: int = 1, size: int = 50) -> dict:
    """淘汰原因下钻：按原因码分页返回完整考生清单。"""
    size = max(1, min(size, 500))
    page = max(1, page)
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        rows = _reason_groups(rcon, run_id).get(code, [])
    total = len(rows)
    items = rows[(page - 1) * size: page * size]
    return {"code": code, "title": REASON_TITLE.get(code, code), "total": total,
            "page": page, "size": size, "items": items}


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


def gradient_distribution(con, run_id: int) -> list[dict]:
    run = snapshot_store.ensure_queryable(con, run_id)
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        ver = catalog_repo.get_version(rcon, run["year"], run["ver"])
        return repo.gradient_buckets(rcon, run_id, ver["base_l"], ver["base_g1"],
                                     ver["grad_step"], ver["grad_cnt"])


def _aggregate(rows: list[dict], keys: tuple[str, ...]) -> list[dict]:
    """从计划级明细聚合到学校/学校×批次/学校×批次×类别四级统计。"""
    buckets: dict[tuple, list[dict]] = {}
    for r in rows:
        k = tuple(r.get(x) for x in keys)
        buckets.setdefault(k, []).append(r)
    out = []
    for k, group in sorted(buckets.items(), key=lambda kv: tuple(str(x) for x in kv[0])):
        admitted = sum(int(x["admitted"] or 0) for x in group)
        eff = sum(int(x["eff_quota"] or 0) for x in group)
        remain = sum(int(x["remain"] or 0) for x in group)
        actual_remain = sum(int(x["actual_remain"] or 0) for x in group)
        scores = [x["min_score"] for x in group if x.get("min_score") != repo.NO_VALUE
                  and x.get("min_score") is not None]
        item = {key: val for key, val in zip(keys, k)}
        min_tie = repo.NO_VALUE
        if scores:
            chosen = next((x for x in group if x.get("min_score") == min(scores)), None)
            if chosen and chosen.get("min_score_tie_no") not in (None, repo.NO_VALUE):
                min_tie = chosen.get("min_score_tie_no")
        item.update({
            "plan_cnt": len(group),
            "eff_quota": eff,
            "admitted": admitted,
            "remain": remain,
            "actual_remain": actual_remain,
            "rate": round(admitted / eff, 4) if eff else 0,
            "min_score": min(scores) if scores else repo.NO_VALUE,
            "min_score_tie_no": min_tie,
            "last_student": repo.NO_VALUE,
            "last_student_id": repo.NO_VALUE,
            "last_score": repo.NO_VALUE,
            "last_total_score": repo.NO_VALUE,
            "last_vol_no": repo.NO_VALUE,
            "last_tie_no": repo.NO_VALUE,
            "last_student_tie_no": repo.NO_VALUE,
        })
        out.append((k, item, group))
    return out


def four_level_stats(con, run_id: int) -> dict:
    """R-TJ-05 四级统计：学校总体 / 学校×批次 / 学校×批次×类别 / 计划。"""
    run = snapshot_store.ensure_queryable(con, run_id)
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        plan_rows = repo.plan_stats(rcon, run_id)
        # 学校×批次：末位考生取 v_result_summary 中按实际投档日志重算的字段
        batch_summary = {}
        for s in rcon.execute(
                "SELECT school_id, batch, min_score, last_student, last_score FROM v_result_summary"
                ).fetchall():
            batch_summary[(s["school_id"], s["batch"])] = dict(s)

        def build(keys, *, with_batch_last=False):
            items = []
            for k, item, _group in _aggregate(plan_rows, keys):
                if with_batch_last:
                    s = batch_summary.get((item["school_id"], item["batch"]), {})
                    if s.get("last_student"):
                        sid = s["last_student"]
                        nm = rcon.execute("SELECT name FROM student WHERE student_id=?",
                                          (sid,)).fetchone()
                        item["last_student"] = nm[0] if nm else sid
                        item["last_student_id"] = sid
                        item["last_score"] = s.get("last_score")
                        item["last_total_score"] = s.get("last_score")
                    if s.get("min_score") is not None:
                        item["min_score"] = s["min_score"]
                items.append(item)
            return items

        school_level = build(("school_id", "school_name"))
        batch_level = build(("school_id", "school_name", "batch"), with_batch_last=True)
        category_level = build(("school_id", "school_name", "batch", "category"))
        # 四级中最低层直接使用计划级完整字段
        for r in plan_rows:
            r.setdefault("last_total_score", r.get("last_score"))
            r.setdefault("last_student_tie_no", r.get("last_tie_no"))
        return {
            "run_id": run_id, "year": run["year"], "ver": run["ver"],
            "caliber": LEVEL_CALIBER,
            "school": school_level,
            "school_batch": batch_level,
            "school_batch_category": category_level,
            "plan": plan_rows,
        }


def inversion(con, run_id: int) -> dict:
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        rows = repo.inversion(rcon, run_id)
    return {"items": rows, "count": len(rows),
            "note": "同一高中：二批子计划最低分 > 三批统招最低分即记倒挂；"
                    "附带二批计划末位考生与三批批次末位考生字段（姓名/编号、总分、志愿序号、同分序号）；"
                    "无三批录取的学校不参与比较"}