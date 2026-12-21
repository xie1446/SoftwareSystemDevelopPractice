# -*- coding: utf-8 -*-
"""名额结转（对应说明书 4.7）：第一批与第二批全部结束后，一次性把余缺转入本校三批。

口径：
  - 来源：本校第一批（自招）与第二批（名额分配）中余额 > 0 的计划
  - 目标：本校第三批统招计划
  - 只在批二结束后执行一次；第三、四批的余缺不再互转
  - 幂等：主键 (run_id, from_plan_id, to_plan_id) 保证同一来源对同一目标只转一次
  - 转出记 transfer_log，并从来源计划净有效名额中扣除；转出后余额 = 初始 + 调入 − 转出 − 已录取
"""
from __future__ import annotations

import sqlite3

from engine.quota import QuotaBook


def run_transfer(con: sqlite3.Connection, run_id: int, book: QuotaBook,
                 plans: list[dict]) -> list[dict]:
    # 一次遍历建好各校的转出清单和接收计划，四批不参与结转。
    target = {}
    sources_by_school: dict[str, list[dict]] = {}
    for plan in plans:
        school_id = plan["school_id"]
        if plan["batch"] == 3:
            target[school_id] = plan
        elif plan["batch"] in (1, 2):
            sources_by_school.setdefault(school_id, []).append(plan)

    done: list[dict] = []

    for school_id in sorted(target):
        tgt = target[school_id]
        sources = sorted(
            sources_by_school.get(school_id, []),
            key=lambda p: (p["batch"], p["plan_id"]),
        )
        seq = 0
        for src in sources:
            amount = book.remain(src["plan_id"])
            if amount <= 0:
                continue
            before = book.remain(tgt["plan_id"])
            cur = con.execute(
                "INSERT OR IGNORE INTO transfer_log"
                " (run_id, from_plan_id, to_plan_id, school_id, from_remain, amount, seq_no)"
                " VALUES (?,?,?,?,?,?,?)",
                (run_id, src["plan_id"], tgt["plan_id"], school_id, amount, amount, seq + 1),
            )
            if cur.rowcount == 0:       # 幂等命中，已转过，不重复加名额
                continue
            seq += 1
            book.add_transfer_out(src["plan_id"], amount)
            book.add_transfer_in(tgt["plan_id"], amount)
            con.execute(
                "INSERT INTO bid_log (run_id, batch, grad_no, vol_no, plan_id, student_id,"
                " action, reason_code, quota_before, quota_after)"
                " VALUES (?,?,?,?,?,NULL,'TRANS',NULL,?,?)",
                (run_id, tgt["batch"], 0, 0, tgt["plan_id"], before, book.remain(tgt["plan_id"])),
            )
            done.append(dict(school=school_id, src_plan=src["plan_id"],
                             tgt_plan=tgt["plan_id"], amount=amount, seq_no=seq))
    return done
