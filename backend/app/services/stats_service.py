# -*- coding: utf-8 -*-
"""统计服务：总览、计划明细、分数/梯度分布、四级统计、原因分布与下钻、倒挂。"""
from __future__ import annotations

from .. import engine_adapter as engine
from ..core.config import PAGE_MAX
from ..core.errors import AppError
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
    "school": "学校总体：该校同版本全部招生计划（一批、二批子计划、三/四批统招）汇总；"
              "最低分与最低分同分序号按组内实际录取考生计算（最低分者按实际投档录取日志最后一条取同分序号），"
              "末位考生取该校全部录取中 bid_log(action='ADMIT') 最大 log_id 的考生；无人录取统一显示“无”",
    "school_batch": "学校×批次：同校同批次计划汇总；最低分取组内录取总分最小值，"
                    "最低分同分序号取最低分考生中按实际投档录取日志最后一条的同分序号；"
                    "末位考生取该组 bid_log(action='ADMIT') 最大 log_id 的考生；无人录取统一显示“无”",
    "school_batch_category": "学校×批次×类别：同校同批次同 ZZ/MB/TK 类别计划汇总；"
                             "最低分、最低分同分序号与末位考生均按组内实际投档录取日志确定；无人录取统一显示“无”",
    "plan": "计划级：每个招生计划（含二批各初中子计划）单独统计；最低分取计划录取考生总分最小值，"
            "最低分同分序号取最低分考生中实际录取顺序（最大 seq_no）最后一条的同分序号，"
            "末位考生取计划实际录取顺序最后一条；两者独立计算，无人录取统一显示“无”",
}


def reason_codes(con, run_id: int, student_ids) -> dict[str, str]:
    results = snapshot_store.snapshot_results(con, run_id)
    ids = list(dict.fromkeys(student_ids))
    # 同一快照的总览和分页可能同时到达，只计算尚未判码的考生。
    with results.reason_lock:
        missing = [sid for sid in ids if sid not in results.codes]
        if missing:
            results.codes.update(engine.judge_many(con, run_id, missing))
        return {sid: results.codes[sid] for sid in ids}


def _reason_groups(rcon, run_id: int):
    rows = repo.reason_counts(rcon, run_id)
    codes = reason_codes(rcon, run_id, [r["student_id"] for r in rows])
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


def reason_students(con, run_id: int, code: str, *, page: int = 1, size: int = 20) -> dict:
    """淘汰原因下钻：按原因码分页返回完整考生清单。"""
    size = max(1, min(size, PAGE_MAX))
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
        raise AppError("E-VAL-001", "bucket 仅支持 5、10、20", 400,
                       {"bucket": bucket, "allowed": [5, 10, 20]})
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        return repo.score_buckets(rcon, run_id, bucket)


def gradient_distribution(con, run_id: int) -> list[dict]:
    run = snapshot_store.ensure_queryable(con, run_id)
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        ver = catalog_repo.get_version(rcon, run["year"], run["ver"])
        return repo.gradient_buckets(rcon, run_id, ver["base_l"], ver["base_g1"],
                                     ver["grad_step"], ver["grad_cnt"])


def _aggregate(rows: list[dict], keys: tuple[str, ...],
               admitted_rows: list[dict] | None = None) -> list[dict]:
    """从计划级明细聚合到学校/学校×批次/学校×批次×类别四级统计。

    末位考生统一取该分组内实际投档录取日志最大 log_id 的录取；
    最低分同分序号取最低分考生中同一实际录取顺序最后一条；
    分组实际录取人数为 0 时，全部末位/最低分字段统一为“无”。
    录取行先按分组键建索引（O(n)），避免“组数×录取行”的二次扫描。
    """
    buckets: dict[tuple, list[dict]] = {}
    for r in rows:
        k = tuple(r.get(x) for x in keys)
        buckets.setdefault(k, []).append(r)
    admitted_index: dict[tuple, list[dict]] = {}
    if admitted_rows:
        for ar in admitted_rows:
            ak = (ar.get("school_id"),
                  ar.get("batch") if "batch" in keys else None,
                  ar.get("category") if "category" in keys else None)
            admitted_index.setdefault(ak, []).append(ar)
    out = []
    for k, group in sorted(buckets.items(), key=lambda kv: tuple(str(x) for x in kv[0])):
        admitted = sum(int(x["admitted"] or 0) for x in group)
        eff = sum(int(x["eff_quota"] or 0) for x in group)
        remain = sum(int(x["remain"] or 0) for x in group)
        item = {key: val for key, val in zip(keys, k)}
        group_key = (item.get("school_id"),
                     item.get("batch") if "batch" in keys else None,
                     item.get("category") if "category" in keys else None)
        related = admitted_index.get(group_key, []) if admitted_rows else []
        fields = ("min_score", "min_score_tie_no", "last_student", "last_student_id",
                  "last_score", "last_total_score", "last_vol_no", "last_tie_no",
                  "last_student_tie_no", "last_grad_no", "last_seq_no")
        base = {
            "plan_cnt": len(group),
            "eff_quota": eff,
            "admitted": admitted,
            "remain": remain,
            "actual_remain": remain,
            "transfer_in": sum(int(x.get("transfer_in") or 0) for x in group),
            "transfer_out": sum(int(x.get("transfer_out") or 0) for x in group),
            "rate": round(admitted / eff, 4) if eff else 0,
        }
        if admitted == 0 or not related:
            base.update({f: repo.NO_VALUE for f in fields})
        else:
            last = repo.last_by_log(related) or {}
            low = repo.min_score_row(related) or {}
            base.update({
                "min_score": low.get("total_score", repo.NO_VALUE),
                "min_score_tie_no": low.get("tie_no", repo.NO_VALUE),
                "last_student": last.get("student_name", repo.NO_VALUE),
                "last_student_id": last.get("student_id", repo.NO_VALUE),
                "last_score": last.get("total_score", repo.NO_VALUE),
                "last_total_score": last.get("total_score", repo.NO_VALUE),
                "last_vol_no": last.get("vol_no", repo.NO_VALUE),
                "last_tie_no": last.get("tie_no", repo.NO_VALUE),
                "last_student_tie_no": last.get("tie_no", repo.NO_VALUE),
                "last_grad_no": last.get("grad_no", repo.NO_VALUE),
                "last_seq_no": last.get("seq_no", repo.NO_VALUE),
            })
        item.update(base)
        out.append((k, item, group))
    return out


def four_level_stats(con, run_id: int) -> dict:
    """R-TJ-05 四级统计：学校总体 / 学校×批次 / 学校×批次×类别 / 计划。"""
    run = snapshot_store.ensure_queryable(con, run_id)
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        plan_rows = repo.plan_stats(rcon, run_id)
        admitted_rows = repo.admitted_rows(rcon, run_id)
        school_level = [item for _, item, _ in _aggregate(
            plan_rows, ("school_id", "school_name"), admitted_rows)]
        batch_level = [item for _, item, _ in _aggregate(
            plan_rows, ("school_id", "school_name", "batch"), admitted_rows)]
        category_level = [item for _, item, _ in _aggregate(
            plan_rows, ("school_id", "school_name", "batch", "category"), admitted_rows)]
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