# -*- coding: utf-8 -*-
"""命令行 CSV 数据导入与校验工具（对应 S11 脏数据校验与 V-01—V-08）。

用法（工程根目录）：
    .venv\\Scripts\\python.exe scripts\\import_data.py --kind student --file path\\to\\students.csv
    .venv\\Scripts\\python.exe scripts\\import_data.py --kind volunteer --file path\\to\\vols.csv --json

原则：
  - 直接复用 backend/app/services/import_service.py 的校验与落库逻辑，确保 CLI 与 Web API 同口径；
  - 阻塞级错误（重复考生、非法分数、非法志愿序号、重复同分序号等）一条不写、整批回滚，退出码 1；
  - 校验通过则事务落库并返回退出码 0（警告级项保留在报告中提示）。
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sqlite3
import sys

try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass

ROOT = pathlib.Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
for p in (str(BACKEND_DIR), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.core.errors import AppError  # noqa: E402
from app.services import import_service  # noqa: E402

DEFAULT_DB = ROOT / "data" / "zk_sim.db"


def import_csv_bytes(con: sqlite3.Connection, kind: str, filename: str,
                     content: bytes) -> dict:
    """校验并导入 CSV 字节流；不抛出异常，统一返回结构化结果 dict（含 ok 字段）。"""
    old_factory = con.row_factory
    con.row_factory = sqlite3.Row
    try:
        report = import_service.import_csv(con, kind, filename, content)
        return {"ok": True, "code": None, "message": "导入成功", "report": report}
    except AppError as exc:
        report = (exc.detail or {}).get("report") if isinstance(exc.detail, dict) else None
        return {
            "ok": False,
            "code": exc.code,
            "message": exc.message,
            "report": report,
        }
    finally:
        con.row_factory = old_factory


def import_csv_file(con: sqlite3.Connection, kind: str,
                    csv_path: str | pathlib.Path) -> dict:
    p = pathlib.Path(csv_path)
    return import_csv_bytes(con, kind, p.name, p.read_bytes())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="广州中考录取模拟系统 CSV 导入校验工具")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="SQLite 数据库路径")
    parser.add_argument("--kind", required=True, choices=import_service.KINDS,
                        help="导入表类型：school/student/plan/volunteer/zz")
    parser.add_argument("--file", required=True, help="CSV 文件路径")
    parser.add_argument("--json", action="store_true", dest="as_json",
                        help="以 JSON 格式输出校验/导入报告")
    args = parser.parse_args(argv)

    db_path = pathlib.Path(args.db)
    csv_path = pathlib.Path(args.file)
    if not db_path.exists():
        msg = {"ok": False, "code": "E-DB-MISSING", "message": f"数据库不存在：{db_path}", "report": None}
        print(json.dumps(msg, ensure_ascii=False) if args.as_json else f"[err ] {msg['message']}")
        return 1
    if not csv_path.exists():
        msg = {"ok": False, "code": "E-FILE-MISSING", "message": f"文件不存在：{csv_path}", "report": None}
        print(json.dumps(msg, ensure_ascii=False) if args.as_json else f"[err ] {msg['message']}")
        return 1

    con = sqlite3.connect(db_path)
    con.execute("PRAGMA foreign_keys = ON")
    import_service.IMPORT_DIR = db_path.parent / "imports"
    try:
        res = import_csv_file(con, args.kind, csv_path)
    finally:
        con.close()

    if args.as_json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        rep = res.get("report") or {}
        if res["ok"]:
            print(f"[ok  ] 导入 {args.kind} 成功：共 {rep.get('total', 0)} 行，"
                  f"入库 {rep.get('imported', 0)} 行，警告 {rep.get('warning_count', 0)} 条")
            for w in rep.get("warnings", []):
                print(f"  [WARN] 第 {w['row']} 行 {w['field']}={w['value']}：{w['message']}")
        else:
            print(f"[fail] 导入 {args.kind} 被拒绝（{res['code']}）：{res['message']}")
            for e in rep.get("blocking", []):
                print(f"  [BLOCK] 第 {e['row']} 行 {e['field']}={e['value']}：{e['message']}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
