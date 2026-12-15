# -*- coding: utf-8 -*-
"""查询服务：考生轨迹、计划名单、学校/初中视图。

轨迹口径（R-TD-10 / R-TD-12）：
  - 录取：以 admission 为准，余额前后值与顺序号取 bid_log；
  - 未录取：逐志愿给原因码，优先用 bid_log 的判定，没有日志时按规则回推，
    并在 evidence 标 derived，余额缺失给 null，不伪造。
"""
from __future__ import annotations

import sqlite3

from .. import engine_adapter as engine
from ..core.errors import AppError
from ..repositories import catalog as catalog_repo
from ..repositories import runs as run_repo
from ..repositories.base import dicts, first
from . import snapshot_store

BATCH_CAP = {1: 1, 2: 3, 3: 6, 4: 6}
CAT = {1: "ZZ", 3: "TK", 4: "TK"}


def _plan_for(con, year, ver, batch, school_id, junior_id):
    if batch == 2:
        return first(con.execute(
            "SELECT plan_id, init_quota, ctrl_line, junior_id, category FROM plan"
            " WHERE year=? AND ver=? AND batch=2 AND school_id=? AND junior_id=? AND status=1",
            (year, ver, school_id, junior_id)))
    return first(con.execute(
        "SELECT plan_id, init_quota, ctrl_line, junior_id, category FROM plan"
        " WHERE year=? AND ver=? AND batch=? AND school_id=? AND category=? AND parent_id IS NULL"
        "   AND status=1", (year, ver, batch, school_id, CAT[batch])))


def _log(con, run_id, student_id, batch, vol_no, plan_id):
    return first(con.execute(
        "SELECT action, reason_code, quota_before, quota_after, seq_no FROM bid_log"
        " WHERE run_id=? AND student_id=? AND batch=? AND vol_no=? AND plan_id=?"
        " ORDER BY log_id LIMIT 1", (run_id, student_id, batch, vol_no, plan_id)))


def _filled(con, run_id, plan_id):
    row = con.execute(
        "SELECT batch, grad_no, vol_no FROM bid_log"
        " WHERE run_id=? AND plan_id=? AND quota_after=0 ORDER BY log_id LIMIT 1",
        (run_id, plan_id)).fetchone()
    return tuple(row) if row else None


def _derive_reason(con, run, stu, vol, plan, grad, ver):
    if stu["total_score"] < ver["base_l"]:
        return "N-01"
    if vol["valid_flag"] != 1:
        return "N-06"
    if plan is None:
        return "N-05" if vol["batch"] == 2 else "N-06"
    if vol["batch"] == 1:
        q = con.execute(
            "SELECT qual_status FROM zz_qualification WHERE student_id=? AND school_id=?",
            (stu["student_id"], vol["school_id"])).fetchone()
        if not q or q[0] != 1:
            return "N-03"
    batch_ctrl = ver.get(f"ctrl_b{vol['batch']}", ver["base_l"])
    if stu["total_score"] < max(plan["ctrl_line"], batch_ctrl):
        return "N-02"
    log = _log(con, run["run_id"], stu["student_id"], vol["batch"], vol["vol_no"], plan["plan_id"])
    if log and log["reason_code"]:
        return log["reason_code"]
    filled = _filled(con, run["run_id"], plan["plan_id"])
    if filled and filled < (vol["batch"], grad, vol["vol_no"]):
        return "N-07"
    return "N-08"


def student_track(con: sqlite3.Connection, run_id: int, student_id: str) -> dict:
    run = snapshot_store.ensure_queryable(con, run_id)
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        stu = catalog_repo.get_student(rcon, student_id)
        ver = catalog_repo.get_version(rcon, run["year"], run["ver"])
        grad = engine.grad_of(stu["total_score"], ver["base_l"], ver["base_g1"], ver["grad_step"])
        adm = first(rcon.execute(
            "SELECT student_id, plan_id, batch, grad_no, vol_no, seq_no, total_score, tie_no"
            " FROM admission WHERE run_id=? AND student_id=?", (run_id, student_id)))
        vols = dicts(rcon.execute(
            "SELECT v.batch, v.vol_no, v.school_id, sc.school_name, v.valid_flag, v.invalid_reason"
            " FROM volunteer v JOIN school sc ON sc.school_id=v.school_id"
            " WHERE v.student_id=? ORDER BY v.batch, v.vol_no", (student_id,)))

        batches = []
        for b in (1, 2, 3, 4):
            rows = []
            for v in [x for x in vols if x["batch"] == b]:
                plan = _plan_for(rcon, run["year"], run["ver"], b, v["school_id"], stu["junior_id"])
                log = _log(rcon, run_id, student_id, b, v["vol_no"],
                           plan["plan_id"] if plan else None) if plan else None
                item = {
                    "batch": b, "vol_no": v["vol_no"], "school_id": v["school_id"],
                    "school_name": v["school_name"], "plan_id": plan["plan_id"] if plan else None,
                    "plan_quota": plan["init_quota"] if plan else None,
                    "ctrl_line": plan["ctrl_line"] if plan else None,
                    "volunteer_valid": v["valid_flag"] == 1,
                    "invalid_reason": v["invalid_reason"],
                    "quota_before": log["quota_before"] if log else None,
                    "quota_after": log["quota_after"] if log else None,
                    "seq_no": log["seq_no"] if log else None,
                    "evidence": "bid_log" if log else "derived",
                }
                if adm and adm["batch"] == b and adm["vol_no"] == v["vol_no"] \
                        and adm["plan_id"] == item["plan_id"]:
                    item["conclusion"] = "ADMITTED"
                    item["reason_code"] = None
                    item["seq_no"] = adm["seq_no"]
                    if log:
                        item["quota_before"] = log["quota_before"]
                        item["quota_after"] = log["quota_after"]
                elif adm and (b, v["vol_no"]) > (adm["batch"], adm["vol_no"]):
                    item["conclusion"] = "EXITED"
                    item["reason_code"] = "N-09"
                else:
                    item["conclusion"] = "REJECTED"
                    item["reason_code"] = _derive_reason(rcon, run, stu, v, plan, grad, ver)
                rows.append(item)
            batches.append({
                "batch": b,
                "volunteers": rows,
                "note": None if rows else ("未填报该批志愿" if b != 1 else "未填报第一批志愿"),
            })

        if adm:
            final = "ADMITTED"
            final_reason = None
            admitted = {"plan_id": adm["plan_id"], "batch": adm["batch"], "vol_no": adm["vol_no"],
                        "grad_no": adm["grad_no"], "seq_no": adm["seq_no"]}
        else:
            final = "UNADMITTED"
            final_reason = engine.judge(rcon, run_id, student_id)
            admitted = None
    return {
        "run": run, "student": stu,
        "params": {"L": ver["base_l"], "G1": ver["base_g1"], "STEP": ver["grad_step"],
                   "K": ver["grad_cnt"]},
        "gradient": grad, "admitted": admitted, "final": final,
        "final_reason": final_reason, "batches": batches,
    }


def plan_admissions(con, run_id: int, plan_id: int) -> dict:
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        plan = catalog_repo.get_plan(rcon, plan_id)
        rows = run_repo.plan_admissions(rcon, run_id, plan_id)
    scores = [r["total_score"] for r in rows]
    return {
        "plan": plan, "rows": rows,
        "min_score": min(scores) if scores else None,
        "last": rows[-1] if rows else None,
        "count": len(rows),
    }


def school_result(con, run_id: int, school_id: str, batch=None) -> dict:
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        catalog_repo.get_school(rcon, school_id)
        data = run_repo.school_result(rcon, run_id, school_id, batch)
    data["totals"] = {
        "plan_cnt": sum(x["plan_cnt"] for x in data["summary"]),
        "eff_quota": sum(x["eff_quota"] for x in data["summary"]),
        "admitted": sum(x["admitted"] for x in data["summary"]),
        "remain": sum(x["remain"] for x in data["summary"]),
        "transfer_out": sum(x.get("transfer_out", 0) for x in data["summary"]),
        "actual_remain": sum(x.get("actual_remain", x["remain"]) for x in data["summary"]),
    }
    return data


def junior_result(con, run_id: int, junior_id: str) -> dict:
    with snapshot_store.open_run_conn(con, run_id) as rcon:
        catalog_repo.get_school(rcon, junior_id)
        return run_repo.junior_result(rcon, run_id, junior_id)


def _enrich_run_row(con, row: dict) -> dict:
    rid = row["run_id"]
    active = snapshot_store.is_active_run(con, rid)
    has_snap = snapshot_store.has_snapshot(con, rid)
    row["is_active"] = active
    row["has_snapshot"] = has_snap
    row["viewable"] = row["status"] == 2 and (active or has_snap)
    if not active and has_snap:
        meta = snapshot_store.load_meta(con, rid)
        if meta:
            row["admitted"] = meta.get("admitted", row["admitted"])
            row["transfer_cnt"] = meta.get("transfer_cnt", row["transfer_cnt"])
            row["transfer_out"] = meta.get("transfer_out", 0)
            row["actual_remain"] = meta.get("actual_remain")
    return row


def list_runs(con, page=None, size=None) -> dict:
    res = run_repo.list_runs(con, page=page, size=size)
    res["items"] = [_enrich_run_row(con, r) for r in res["items"]]
    return res


def get_run(con, run_id: int) -> dict:
    run = _enrich_run_row(con, run_repo.get_run(con, run_id))
    if run["status"] == 2 and run["viewable"]:
        with snapshot_store.open_run_conn(con, run_id) as rcon:
            data = {
                "run": run,
                "totals": run_repo.totals(rcon),
                "quota_summary": run_repo.quota_summary(rcon),
                "progress": run_repo.progress(rcon, run_id),
                "checks": engine.verify(rcon, run_id),
            }
        return data
    return {
        "run": run,
        "totals": run_repo.totals(con),
        "quota_summary": run_repo.quota_summary(con),
        "progress": run_repo.progress(con, run_id),
    }