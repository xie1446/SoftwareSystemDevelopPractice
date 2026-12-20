# -*- coding: utf-8 -*-
r"""灌入小数据集（对应说明书 5.2 / 5.3）：
4 所高中 + 2 所初中 + 16 名考生 + 11 条计划 + 70 条志愿 + 3 条自招资格。

前置：先跑过 scripts/init_db.py 建库。
重复执行会先清空业务表再灌，结果幂等。

用法（在 D:\git\zk-sim 下）：
    & ".venv\Scripts\python.exe" scripts\seed.py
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

YEAR, VER = 2027, 1
BASE_L, BASE_G1, GRAD_STEP, GRAD_CNT = 600, 720, 40, 3
CTRL = {1: 650, 2: 620, 3: 600, 4: 600}
VOL_CAP = {1: 1, 2: 3, 3: 6, 4: 6}

# 学校编号, 名称, 类型, 区, 接收批次, 自招资格, 总计划
SCHOOLS = [
    ("H1", "华越中学", "H", "越秀", 3, 1, 10),
    ("H2", "明德中学", "H", "海珠", 3, 0, 10),
    ("H3", "启元中学", "H", "天河", 3, 0, 8),
    ("H4", "城西中学", "H", "荔湾", 4, 0, 6),
    ("C1", "第一初级中学", "J", "越秀", None, 0, None),
    ("C2", "第二初级中学", "J", "海珠", None, 0, None),
]

# 考生编号, 总分, 同分序号, 所属初中
STUDENTS = [
    ("K01", 735, 3, "C1"), ("K10", 722, 15, "C2"), ("K02", 715, 12, "C1"),
    ("K11", 705, 4, "C2"), ("K03", 698, 8, "C1"), ("K12", 698, 45, "C2"),
    ("K04", 690, 21, "C1"), ("K05", 682, 7, "C1"), ("K06", 675, 30, "C1"),
    ("K13", 670, 18, "C2"), ("K07", 661, 5, "C1"), ("K08", 645, 11, "C1"),
    ("K14", 628, 6, "C2"), ("K15", 615, 2, "C2"), ("K09", 610, 9, "C1"),
    ("K16", 598, 1, "C2"),
]

# 虚构姓名，与编号一一对应，可按需要替换
NAMES = {
    "K01": "陈皓", "K02": "李澈", "K03": "王砚", "K04": "赵屿",
    "K05": "周思远", "K06": "吴桐", "K07": "郑野", "K08": "冯知遥",
    "K09": "陈默", "K10": "林清", "K11": "何岸", "K12": "徐星野",
    "K13": "高见", "K14": "卢青", "K15": "沈知行", "K16": "苏晚",
}

# 名额分配子计划： (高中, 初中) -> 名额
SUB_QUOTA = {
    ("H1", "C1"): 3, ("H1", "C2"): 2,
    ("H2", "C1"): 3, ("H2", "C2"): 2,
    ("H3", "C1"): 2, ("H3", "C2"): 2,
}

# 志愿： 考生 -> {批次: [高中1, 高中2, ...]}，列表顺序即志愿序号
VOLUNTEERS = {
    "K01": {1: ["H1"], 2: [], 3: [], 4: []},
    "K02": {1: ["H1"], 2: ["H1", "H2", "H3"], 3: ["H1", "H2", "H3"], 4: []},
    "K03": {1: [], 2: ["H2", "H3", "H1"], 3: ["H2", "H3", "H1"], 4: []},
    "K04": {1: ["H1"], 2: ["H1", "H3", "H2"], 3: ["H1", "H3", "H2"], 4: []},
    "K05": {1: [], 2: [], 3: ["H2", "H1", "H3"], 4: []},
    "K06": {1: [], 2: ["H3", "H2", "H1"], 3: ["H3", "H2", "H1"], 4: []},
    "K07": {1: [], 2: [], 3: ["H2", "H1", "H3"], 4: []},
    "K08": {1: [], 2: [], 3: ["H3", "H2", "H1"], 4: []},
    "K09": {1: [], 2: ["H1", "H2", "H3"], 3: ["H1", "H2", "H3"], 4: []},
    "K10": {1: [], 2: ["H1", "H2", "H3"], 3: ["H1", "H2", "H3"], 4: []},
    "K11": {1: [], 2: ["H2", "H1", "H3"], 3: ["H2", "H1", "H3"], 4: []},
    "K12": {1: [], 2: [], 3: ["H3", "H1", "H2"], 4: []},
    "K13": {1: [], 2: ["H2", "H3", "H1"], 3: ["H2", "H3", "H1"], 4: []},
    "K14": {1: [], 2: [], 3: ["H3", "H2", "H1"], 4: []},
    "K15": {1: [], 2: [], 3: [], 4: ["H4"]},
    "K16": {1: [], 2: [], 3: ["H2", "H3", "H1"], 4: []},
}

# 自主招生资格： 高中 -> {考生: 校内考核排名}
ZZ_QUAL = {"H1": {"K01": 1, "K02": 2, "K04": 3}}


def build_plans():
    """按 R-PL-01 切分：一批 P×10%（有自招资格才切），二批 P×50%，三批 P-一批-二批。"""
    rows = []
    for sid, _, stype, _, recv, zz, total in SCHOOLS:
        if stype != "H":
            continue
        if recv == 4:
            rows.append((sid, 4, "TK", None, total))
            continue
        p1 = total // 10 if zz else 0
        p2 = total // 2
        p3 = total - p1 - p2
        if p1:
            rows.append((sid, 1, "ZZ", None, p1))
        for (h, j), n in SUB_QUOTA.items():
            if h == sid:
                rows.append((sid, 2, "MB", j, n))
        rows.append((sid, 3, "TK", None, p3))
    return rows


def main(argv: list[str] | None = None) -> int:
    args = [] if argv is None else list(argv)
    db_path = DB_PATH
    if args:
        if len(args) == 2 and args[0] == "--db":
            db_path = pathlib.Path(args[1])
        elif len(args) == 1 and args[0].startswith("--db="):
            db_path = pathlib.Path(args[0].split("=", 1)[1])
        else:
            print("[err ] 用法：scripts/seed.py [--db PATH]")
            return 2
    if not db_path.exists():
        print(f"[err ] 找不到数据库 {db_path}，先跑 scripts/init_db.py")
        return 1

    con = sqlite3.connect(db_path)
    con.execute("PRAGMA foreign_keys = ON")
    try:
        # 幂等：按外键反序清空
        for t in ("transfer_log", "bid_log", "admission", "sim_run",
                  "zz_qualification", "volunteer", "plan", "student",
                  "school", "sys_version"):
            con.execute(f"DELETE FROM {t}")

        con.execute(
            "INSERT INTO sys_version (year, ver, base_l, base_g1, grad_step, grad_cnt,"
            " ctrl_b1, ctrl_b2, ctrl_b3, ctrl_b4, zz_rate, p2_rate, status, remark)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1,?)",
            (YEAR, VER, BASE_L, BASE_G1, GRAD_STEP, GRAD_CNT,
             BASE_L, BASE_L, BASE_L, BASE_L, 10, 50, "阶段二小数据集"),
        )

        con.executemany(
            "INSERT INTO school (school_id, school_name, school_type, district,"
            " recv_batch, zz_flag, total_quota) VALUES (?,?,?,?,?,?,?)",
            SCHOOLS,
        )

        con.executemany(
            "INSERT INTO student (student_id, name, junior_id, total_score, tie_no, year, ver)"
            " VALUES (?,?,?,?,?,?,?)",
            [(c, NAMES[c], j, s, t, YEAR, VER) for c, s, t, j in STUDENTS],
        )

        plans = build_plans()
        con.executemany(
            "INSERT INTO plan (year, ver, school_id, batch, category, junior_id,"
            " init_quota, ctrl_line) VALUES (?,?,?,?,?,?,?,?)",
            [(YEAR, VER, sid, batch, cat, jr, quota, CTRL[batch])
             for sid, batch, cat, jr, quota in plans],
        )

        vol_rows = []
        for code, by_batch in VOLUNTEERS.items():
            for batch, schools in by_batch.items():
                if len(schools) > VOL_CAP[batch]:
                    print(f"[err ] {code} 第{batch}批志愿 {len(schools)} 个，超过上限 {VOL_CAP[batch]}")
                    return 2
                for idx, sch in enumerate(schools, start=1):
                    vol_rows.append((code, batch, idx, sch))
        con.executemany(
            "INSERT INTO volunteer (student_id, batch, vol_no, school_id) VALUES (?,?,?,?)",
            vol_rows,
        )

        score_of = {c: s for c, s, _, _ in STUDENTS}
        zz_rows = [(c, h, rank, score_of[c])
                   for h, ranks in ZZ_QUAL.items() for c, rank in ranks.items()]
        con.executemany(
            "INSERT INTO zz_qualification (student_id, school_id, rank_no, score_snapshot)"
            " VALUES (?,?,?,?)",
            zz_rows,
        )

        con.commit()

        # ---- 验收 ----
        def cnt(sql):
            return con.execute(sql).fetchone()[0]

        n_school = cnt("SELECT COUNT(*) FROM school")
        n_stu = cnt("SELECT COUNT(*) FROM student")
        n_plan = cnt("SELECT COUNT(*) FROM plan")
        n_vol = cnt("SELECT COUNT(*) FROM volunteer")
        n_zz = cnt("SELECT COUNT(*) FROM zz_qualification")
        total_quota = cnt("SELECT SUM(init_quota) FROM plan")

        print(f"[ok  ] sys_version 1 行（{YEAR} 年第 {VER} 版）")
        print(f"[ok  ] school {n_school} 行（高中 4 + 初中 2）")
        print(f"[ok  ] student {n_stu} 行")
        print(f"[ok  ] plan {n_plan} 行，计划总额 {total_quota}")
        print(f"[ok  ] volunteer {n_vol} 行")
        print(f"[ok  ] zz_qualification {n_zz} 行")

        print("\n各批计划与名额：")
        for row in con.execute(
            "SELECT batch, COUNT(*) AS 计划数, SUM(init_quota) AS 名额"
            " FROM plan GROUP BY batch ORDER BY batch"
        ):
            print(f"  第{row[0]}批：{row[1]} 条计划，{row[2]} 个名额")

        if (n_school, n_stu, n_plan, n_vol, n_zz, total_quota) != (6, 16, 11, 70, 3, 34):
            print("\n[err ] 数量与预期不符（应为 6/16/11/70/3/34）")
            return 3

        # 记下数据哈希（P-12 用它判断“跑之前的数据有没有被动过”）
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
        from engine.precheck import data_hash  # noqa: E402

        h = data_hash(con, YEAR, VER)
        con.execute("UPDATE sys_version SET data_hash=? WHERE year=? AND ver=?", (h, YEAR, VER))
        con.commit()
        print(f"[ok  ] data_hash {h[:16]}…（P-12 比对用）")

        print("\n灌数完成，与说明书 5.2 / 5.3 一致。")
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
