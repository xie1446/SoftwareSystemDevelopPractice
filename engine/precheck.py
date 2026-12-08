# -*- coding: utf-8 -*-
"""运行前预检（对应说明书 4.2 / 表31 的 P-01—P-12）。

12 项，8 项阻塞、4 项警告。阻塞项一旦命中，执行模拟立刻中止：
sim_run.status = 3，remark 里写命中的编号与样例，不产生任何录取数据。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field

BATCH_CAP = {1: 1, 2: 3, 3: 6, 4: 6}


@dataclass
class Item:
    code: str
    name: str
    level: str                     # 阻塞 / 警告
    rows: int = 0
    sample: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.rows == 0

    def as_dict(self) -> dict:
        return dict(code=self.code, name=self.name, level=self.level,
                    rows=self.rows, sample=self.sample[:20], ok=self.ok)


def _rows(con, sql, params=()):
    return [tuple(r) for r in con.execute(sql, params).fetchall()]


# ---------------------------------------------------------------- P-12 用的数据哈希
HASH_TABLES = (
    ("school", "SELECT school_id, school_name, school_type, district, recv_batch, zz_flag, total_quota, status FROM school ORDER BY school_id"),
    ("student", "SELECT student_id, name, junior_id, total_score, tie_no, status FROM student ORDER BY student_id"),
    ("volunteer", "SELECT student_id, batch, vol_no, school_id, valid_flag, invalid_reason FROM volunteer ORDER BY student_id, batch, vol_no"),
    ("plan", "SELECT plan_id, school_id, batch, category, junior_id, init_quota, ctrl_line, status FROM plan ORDER BY plan_id"),
    ("zz_qualification", "SELECT student_id, school_id, qual_status, rank_no FROM zz_qualification ORDER BY student_id, school_id"),
)


def data_hash(con, year, ver) -> str:
    """把五张业务表按固定顺序拼成一行一行的文本，算 SHA-256。

    只覆盖与投档有关的内容，不含时间戳与自增号（plan_id 除外，它是业务引用）。
    第 3 章说 data_hash 用来“校验复跑”，所以口径必须稳定、可重算。
    """
    h = hashlib.sha256()
    for name, sql in HASH_TABLES:
        h.update(name.encode())
        for row in con.execute(sql):
            h.update(("|".join("" if v is None else str(v) for v in row)).encode())
            h.update(b"\n")
    return h.hexdigest()


# ---------------------------------------------------------------- 12 项预检
def run(con, *, year: int, ver: int, run_id: int) -> list[Item]:
    items: list[Item] = []

    def add(code, name, level, sql, params):
        rows = _rows(con, sql, params)
        items.append(Item(code, name, level, len(rows), rows))

    # P-01 版本生效（版本行不存在也算不通过）
    add("P-01", "数据版本可用", "阻塞",
        "SELECT year, ver, status FROM sys_version WHERE year=? AND ver=? AND status<>1",
        (year, ver))
    if not _rows(con, "SELECT 1 FROM sys_version WHERE year=? AND ver=?", (year, ver)):
        items[-1].rows = max(items[-1].rows, 1)
        items[-1].sample = [("sys_version", year, ver, "缺少版本行")]

    # P-02 每所高中：所有计划初始名额之和 = 总计划
    add("P-02", "计划切分自洽", "阻塞",
        "SELECT s.school_id, s.total_quota, IFNULL(SUM(p.init_quota),0) AS q"
        "  FROM school s"
        "  LEFT JOIN plan p ON p.school_id=s.school_id AND p.year=? AND p.ver=? AND p.status=1"
        " WHERE s.school_type='H'"
        " GROUP BY s.school_id, s.total_quota "
        "HAVING IFNULL(SUM(p.init_quota),0) <> IFNULL(s.total_quota, -1)",
        (year, ver))

    # P-03 控制线不低于 L（版本级与计划级都查）
    add("P-03", "控制线不低于 L", "阻塞",
        "SELECT 'sys_version' AS src, year AS k1, ver AS k2 FROM sys_version"
        " WHERE year=? AND ver=? AND (ctrl_b1<base_l OR ctrl_b2<base_l OR ctrl_b3<base_l OR ctrl_b4<base_l)"
        " UNION ALL"
        " SELECT 'plan', plan_id, ctrl_line FROM plan"
        " WHERE year=? AND ver=? AND ctrl_line < (SELECT base_l FROM sys_version WHERE year=? AND ver=?)",
        (year, ver, year, ver, year, ver))

    # P-04 统招接收批次只能是 3 或 4，不能为空
    add("P-04", "统招接收批次唯一", "阻塞",
        "SELECT school_id, recv_batch FROM school"
        " WHERE school_type='H' AND (recv_batch IS NULL OR recv_batch NOT IN (3,4))",
        ())

    # P-05 志愿序号从 1 起连续
    add("P-05", "志愿序号连续", "阻塞",
        "SELECT student_id, batch, COUNT(*) AS n, MAX(vol_no) AS m FROM volunteer"
        " GROUP BY student_id, batch HAVING n <> m OR MIN(vol_no) <> 1",
        ())
    bad_cap = _rows(con, "SELECT student_id, batch, MAX(vol_no) FROM volunteer GROUP BY student_id, batch")
    bad_cap = [r for r in bad_cap if r[1] in BATCH_CAP and r[2] > BATCH_CAP[r[1]]]
    if bad_cap:
        items[-1].rows += len(bad_cap)
        items[-1].sample = (items[-1].sample + bad_cap)[:20]

    # P-06 同分序号在同分内唯一
    add("P-06", "同分序号唯一", "阻塞",
        "SELECT year, ver, total_score, tie_no, COUNT(*) AS n FROM student"
        " GROUP BY year, ver, total_score, tie_no HAVING n > 1",
        ())

    # P-07 自招校内考核排名唯一
    add("P-07", "自招排名唯一", "阻塞",
        "SELECT school_id, rank_no, COUNT(*) AS n FROM zz_qualification"
        " GROUP BY school_id, rank_no HAVING n > 1",
        ())

    # P-08 余额表里不能留有历史明细：三视图是全表聚合（未按 run_id 过滤），
    # 只要库里还躺着上一次运行的录取/结转，这一次的“冻结余额”一开局就是 0，
    # 会静默跑出 0 人录取。所以这里不看 run_id，按整表判。
    add("P-08", "计划余额未被占用", "阻塞",
        "SELECT 'admission' AS src, COUNT(*) AS n FROM admission HAVING COUNT(*)>0"
        " UNION ALL"
        " SELECT 'transfer_log', COUNT(*) FROM transfer_log HAVING COUNT(*)>0",
        ())

    # P-09 同版本没有处于“运行中”的其他运行
    add("P-09", "无并行运行", "阻塞",
        "SELECT run_id, run_code FROM sim_run"
        " WHERE year=? AND ver=? AND status=1 AND run_id<>?",
        (year, ver, run_id))

    # P-10 每所高中的计划初始名额之和 > 0（警告）
    add("P-10", "计划不为零宽", "警告",
        "SELECT s.school_id FROM school s"
        "  LEFT JOIN plan p ON p.school_id=s.school_id AND p.year=? AND p.ver=?"
        " WHERE s.school_type='H' GROUP BY s.school_id "
        "HAVING IFNULL(SUM(p.init_quota),0) <= 0",
        (year, ver))

    # P-11 有考生的初中，二批至少要有一条子计划（警告）
    add("P-11", "考生初中有对应子计划", "警告",
        "SELECT DISTINCT s.junior_id FROM student s"
        " WHERE NOT EXISTS (SELECT 1 FROM plan p WHERE p.batch=2 AND p.junior_id=s.junior_id"
        "                    AND p.year=s.year AND p.ver=s.ver)",
        ())

    # P-12 数据哈希一致（警告）：版本里没记哈希就只提示，不拦
    stored = con.execute("SELECT data_hash FROM sys_version WHERE year=? AND ver=?",
                         (year, ver)).fetchone()
    now_hash = data_hash(con, year, ver)
    if not stored or not stored[0]:
        items.append(Item("P-12", "数据哈希一致", "警告", 1, [("data_hash", "未记录，无法比对")]))
    elif stored[0] != now_hash:
        items.append(Item("P-12", "数据哈希一致", "警告", 1,
                          [("data_hash", stored[0][:12] + "…", "重算", now_hash[:12] + "…")]))
    else:
        items.append(Item("P-12", "数据哈希一致", "警告", 0, []))

    return items


def blocking(items: list[Item]) -> list[Item]:
    return [i for i in items if i.level == "阻塞" and not i.ok]


def remark(items: list[Item]) -> str:
    bad = blocking(items)
    return json.dumps({
        "precheck": "不通过",
        "blocking": [i.code for i in bad],
        "detail": [i.as_dict() for i in bad],
    }, ensure_ascii=False)


def summary(items: list[Item]) -> str:
    return " ".join(("OK" if i.ok else "NG") + ":" + i.code for i in items)


def main() -> int:
    import pathlib
    import sys

    root = pathlib.Path(__file__).resolve().parents[1]
    con = sqlite3.connect(root / "data" / "zk_sim.db")
    con.execute("PRAGMA foreign_keys = ON")
    items = run(con, year=2027, ver=1, run_id=0)
    con.close()
    for i in items:
        flag = "PASS" if i.ok else ("BLOCK" if i.level == "阻塞" else "WARN")
        print(f"[{flag:<5}] {i.code} {i.name:<12} {i.level} 命中 {i.rows} 行")
    bad = blocking(items)
    print(f"\n阻塞项 {len(bad)} 个：" + ("无" if not bad else "、".join(i.code for i in bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    import sys

    sys.exit(main())