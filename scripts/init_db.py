# -*- coding: utf-8 -*-
r"""建库脚本：由 sql/schema.sql 生成 data/zk_sim.db（SQLite）。

用法（在工程根目录，也就是 D:\git\zk-sim）：
    python scripts/init_db.py          # 重建库（已有同名文件会被删除）
    python scripts/init_db.py --keep   # 库已存在则跳过

注意：SQLite 的外键是「连接级开关」，每次建立连接都要执行 PRAGMA foreign_keys=ON，
否则约束形同虚设。本脚本在连接后立即打开。
"""
import argparse
import pathlib
import sqlite3
import sys

try:                       # GBK 控制台下特殊字符不应让程序崩掉
    sys.stdout.reconfigure(errors="replace")
except Exception:          # 已重定向或老版本解释器时忽略
    pass

ROOT = pathlib.Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "zk_sim.db"
SCHEMA_PATH = ROOT / "sql" / "schema.sql"

EXPECT_TABLES = [
    "sys_version", "school", "student", "volunteer", "plan",
    "zz_qualification", "sim_run", "admission", "bid_log", "transfer_log",
]
EXPECT_VIEWS = ["v_bid_detail", "v_plan_quota", "v_result_summary"]


def connect(path: pathlib.Path) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    return con


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true", help="库已存在时不重建")
    ap.add_argument("--db", default=str(DB_PATH), help="数据库文件路径")
    args = ap.parse_args()

    db_path = pathlib.Path(args.db)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    if db_path.exists():
        if args.keep:
            print(f"[skip] 已存在：{db_path}")
            return 0
        for suffix in ("", "-wal", "-shm"):
            p = pathlib.Path(str(db_path) + suffix)
            if p.exists():
                p.unlink()
        print(f"[del ] 已删除旧库：{db_path}")

    if not SCHEMA_PATH.exists():
        print(f"[err ] 找不到建表脚本：{SCHEMA_PATH}")
        return 1

    sql = SCHEMA_PATH.read_text(encoding="utf-8")

    con = connect(db_path)
    try:
        con.executescript(sql)
        con.commit()

        rows = con.execute(
            "SELECT type, name FROM sqlite_master WHERE type IN ('table','view') "
            "AND name NOT LIKE 'sqlite_%' ORDER BY type, name"
        ).fetchall()
        tables = sorted(r[1] for r in rows if r[0] == "table")
        views = sorted(r[1] for r in rows if r[0] == "view")

        print(f"[ok  ] SQLite {sqlite3.sqlite_version}")
        print(f"[ok  ] 数据库：{db_path}")
        print(f"[ok  ] 表 {len(tables)} 张：{', '.join(tables)}")
        print(f"[ok  ] 视图 {len(views)} 个：{', '.join(views)}")

        fk_total = 0
        for t in tables:
            n = len(con.execute(f"PRAGMA foreign_key_list({t})").fetchall())
            fk_total += n
            if n:
                print(f"[fk  ] {t:<17} 外键 {n} 条")
        print(f"[ok  ] 外键合计 {fk_total} 条")

        missing_t = [t for t in EXPECT_TABLES if t not in tables]
        missing_v = [v for v in EXPECT_VIEWS if v not in views]
        if missing_t or missing_v:
            print(f"[err ] 缺少对象：{missing_t + missing_v}")
            return 2

        idx = con.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='index' AND name LIKE 'idx_%'"
        ).fetchone()[0]
        print(f"[ok  ] 自定义索引 {idx} 个")

        for v in views:
            con.execute(f"SELECT * FROM {v} LIMIT 1").fetchall()
        print("[ok  ] 三个视图均可查询（空库返回 0 行）")
    finally:
        con.close()

    print("\n建库完成。用 DB Browser for SQLite 打开上面的 .db 文件即可看到表结构。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
