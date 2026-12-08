# -*- coding: utf-8 -*-
"""名额账本：管理每个计划的有效名额与实时余额（对应说明书 4.2 / 5.4）。"""
from __future__ import annotations

import pathlib
import sqlite3
import sys
from dataclasses import dataclass

ROOT = pathlib.Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "zk_sim.db"


@dataclass
class PlanQuota:
    plan_id: int
    init_quota: int
    transfer_in: int = 0
    admitted: int = 0

    @property
    def eff(self) -> int:
        return self.init_quota + self.transfer_in

    @property
    def remain(self) -> int:
        return self.eff - self.admitted


class QuotaBook:
    def __init__(self) -> None:
        self._q: dict[int, PlanQuota] = {}

    def add_plan(self, plan_id: int, init_quota: int, transfer_in: int = 0) -> None:
        if plan_id in self._q:
            raise ValueError(f"计划 {plan_id} 重复装载")
        if init_quota < 0 or transfer_in < 0:
            raise ValueError(f"计划 {plan_id} 名额不能为负")
        self._q[plan_id] = PlanQuota(plan_id, init_quota, transfer_in)

    @classmethod
    def from_db(cls, con: sqlite3.Connection, run_id: int | None = None) -> "QuotaBook":
        book = cls()
        tin: dict[int, int] = {}
        adm: dict[int, int] = {}
        if run_id is not None:
            for pid, n in con.execute(
                "SELECT to_plan_id, SUM(amount) FROM transfer_log WHERE run_id=? GROUP BY to_plan_id",
                (run_id,),
            ):
                tin[pid] = n or 0
            for pid, n in con.execute(
                "SELECT plan_id, COUNT(*) FROM admission WHERE run_id=? GROUP BY plan_id", (run_id,)
            ):
                adm[pid] = n
        for pid, init in con.execute("SELECT plan_id, init_quota FROM plan ORDER BY plan_id"):
            book.add_plan(pid, init, tin.get(pid, 0))
            book._q[pid].admitted = adm.get(pid, 0)
        return book

    def __len__(self) -> int:
        return len(self._q)

    def __contains__(self, plan_id: int) -> bool:
        return plan_id in self._q

    def get(self, plan_id: int) -> PlanQuota:
        return self._q[plan_id]

    def remain(self, plan_id: int) -> int:
        return self._q[plan_id].remain

    def eff(self, plan_id: int) -> int:
        return self._q[plan_id].eff

    def items(self):
        return self._q.items()

    def take(self, plan_id: int) -> bool:
        q = self._q[plan_id]
        if q.remain <= 0:
            return False
        q.admitted += 1
        return True

    def add_transfer_in(self, plan_id: int, amount: int) -> None:
        if amount <= 0:
            raise ValueError(f"结转数必须为正，收到 {amount}")
        self._q[plan_id].transfer_in += amount

    def totals(self) -> dict:
        return {
            "plans": len(self._q),
            "init": sum(q.init_quota for q in self._q.values()),
            "tin": sum(q.transfer_in for q in self._q.values()),
            "eff": sum(q.eff for q in self._q.values()),
            "admitted": sum(q.admitted for q in self._q.values()),
            "remain": sum(q.remain for q in self._q.values()),
        }
