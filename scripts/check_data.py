# -*- coding: utf-8 -*-
r"""导入校验（对应说明书 3.9 的 V-01—V-08）。

阻塞级：返回行数必须为 0，否则数据有问题，不许往下跑推演。
警告级：返回行不一定错（比如某校没人报），只打印不中止。

用法（在 D:\git\zk-sim 下）：
    & ".venv\Scripts\python.exe" scripts\check_data.py
"""
import pathlib
import sqlite3
import sys

try:                       # GBK 控制台下特殊字符不应让程序崩掉
    sys.stdout.reconfigure(errors="replace")
except Exception:          # 已重定向或老版本解释器时忽略
    pass

ROOT = pathlib.Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "zk_sim.db"

# (编号, 校验内容, 级别, SQL)
CHECKS = [
    ("V-01", "高中缺接收批次 / 初中带批次", "阻塞", """
        SELECT school_id, school_type, recv_batch FROM school
         WHERE (school_type = 'H' AND (recv_batch IS NULL OR recv_batch NOT IN (3,4)))
            OR (school_type = 'J' AND recv_batch IS NOT NULL)
    """),
    ("V-02", "同分序号在同分内重复", "阻塞", """
        SELECT year, ver, total_score, tie_no, COUNT(*) AS c
          FROM student GROUP BY year, ver, total_score, tie_no HAVING c > 1
    """),
    ("V-03", "考生所属初中不存在或不是 J 类", "阻塞", """
        SELECT s.student_id, s.junior_id FROM student s
          LEFT JOIN school j ON j.school_id = s.junior_id AND j.school_type = 'J'
         WHERE j.school_id IS NULL
    """),
    ("V-04", "志愿序号不连续或超上限", "阻塞", """
        SELECT student_id, batch, MAX(vol_no) AS mx, COUNT(*) AS c
          FROM volunteer GROUP BY student_id, batch
        HAVING mx <> c
            OR mx > CASE batch WHEN 1 THEN 1 WHEN 2 THEN 3 ELSE 6 END
    """),
    ("V-06", "计划切分之和不等于总计划", "阻塞", """
        SELECT p.school_id, sc.total_quota, SUM(p.init_quota) AS s
          FROM plan p JOIN school sc ON sc.school_id = p.school_id
         WHERE p.batch IN (1,2,3)
      GROUP BY p.school_id, sc.total_quota HAVING s <> sc.total_quota
    """),
    ("V-07", "一批计划落在无自招资格的高中", "阻塞", """
        SELECT p.plan_id, p.school_id FROM plan p
          JOIN school sc ON sc.school_id = p.school_id
         WHERE p.batch = 1 AND sc.zz_flag = 0
    """),
    ("V-08", "计划控制线低于当前版本最低控制线 L", "警告", """
        SELECT p.plan_id, p.school_id, p.batch, p.ctrl_line, v.base_l
          FROM plan p
          JOIN sys_version v ON v.year = p.year AND v.ver = p.ver
         WHERE p.ctrl_line < v.base_l
    """),
    ("V-05", "二批志愿指向的高中无对应初中子计划", "警告", """
        SELECT v.student_id, v.school_id FROM volunteer v
          JOIN student s ON s.student_id = v.student_id
         WHERE v.batch = 2
           AND NOT EXISTS (SELECT 1 FROM plan p
                            WHERE p.school_id = v.school_id
                              AND p.batch = 2 AND p.junior_id = s.junior_id)
    """),
]


def main(argv: list[str] | None = None) -> int:
    args = [] if argv is None else list(argv)
    db_path = DB_PATH
    if args:
        if len(args) == 2 and args[0] == "--db":
            db_path = pathlib.Path(args[1])
        elif len(args) == 1 and args[0].startswith("--db="):
            db_path = pathlib.Path(args[0].split("=", 1)[1])
        else:
            print("[err ] 用法：scripts/check_data.py [--db PATH]")
            return 2
    if not db_path.exists():
        print(f"[err ] 找不到数据库 {db_path}")
        return 1

    con = sqlite3.connect(db_path)
    con.execute("PRAGMA foreign_keys = ON")
    bad = 0
    try:
        total = con.execute("SELECT COUNT(*) FROM student").fetchone()[0]
        if total == 0:
            print("[err ] student 表为空，先跑 scripts/seed.py")
            return 1
        print(f"数据量：考生 {total} 人\n")

        for code, desc, level, sql in CHECKS:
            rows = con.execute(sql).fetchall()
            flag = "OK  " if not rows else ("FAIL" if level == "阻塞" else "WARN")
            print(f"[{flag}] {code} {desc}（{level}级） 命中 {len(rows)} 行")
            for r in rows[:5]:
                print(f"        {r}")
            if rows and level == "阻塞":
                bad += 1
    finally:
        con.close()

    if bad:
        print(f"\n阻塞级问题 {bad} 项，数据不合格，先修数据再往下走。")
        return 2

    print("\n全部阻塞级校验通过，可以进入投档推演。")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
