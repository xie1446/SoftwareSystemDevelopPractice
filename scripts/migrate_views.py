# -*- coding: utf-8 -*-
"""仅迁移视图定义（不重建表、不清洗数据），用于已有数据库与历史快照的视图同步。

从 sql/schema.sql 提取全部 DROP/CREATE VIEW 语句并在目标 SQLite 库上执行。
用法：
    python scripts/migrate_views.py data/zk_sim.db data/zk_big.db
    python scripts/migrate_views.py data/run_snapshots/run_1.db
"""
from __future__ import annotations

import pathlib
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "sql" / "schema.sql"


def view_sql() -> str:
    text = SCHEMA.read_text(encoding="utf-8")
    pos = text.find("DROP VIEW IF EXISTS")
    if pos < 0:
        raise RuntimeError("sql/schema.sql 中未找到视图定义")
    return text[pos:]


def migrate_db(db: pathlib.Path) -> int:
    sql = view_sql()
    con = sqlite3.connect(db)
    try:
        con.executescript(sql)
        con.commit()
        return con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='view'").fetchone()[0]
    finally:
        con.close()


def main(argv: list[str]) -> int:
    targets = [pathlib.Path(x) for x in argv]
    if not targets:
        print("用法：python scripts/migrate_views.py <db> [<db> ...]")
        return 2
    for db in targets:
        if not db.exists():
            print(f"[err ] 不存在：{db}")
            return 1
        try:
            n = migrate_db(db)
            print(f"[ok  ] {db} 已同步视图，共 {n} 个")
        except sqlite3.Error as exc:
            print(f"[err ] {db} 迁移失败：{exc}")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))