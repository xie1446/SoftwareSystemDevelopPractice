# -*- coding: utf-8 -*-
"""一键质检：把阶段二能验的项目一次跑完，输出一张通过/失败表。

用法：
    .venv\\Scripts\\python.exe scripts\\qc_all.py

退出码：0 全部通过；1 有失败项。

设计要点（换过控制台、换过编码都不该误报）：
- 子进程统一带 PYTHONUTF8=1，输出按 utf-8 读，读不出来也不影响判定；
- 判定只认三类硬证据：退出码、直接查库的计数、直接调引擎函数的结构化返回值；
  不靠匹配中文输出（GBK 控制台下会变成乱码，一匹配就假失败）。
"""
import contextlib
import io
import json
import os
import pathlib
import re
import sqlite3
import subprocess
import sys
import tempfile
try:                       # GBK 控制台下特殊字符不应让程序崩掉
    sys.stdout.reconfigure(errors="replace")
except Exception:          # 已重定向或老版本解释器时忽略
    pass

import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
# 一键质检只在进程级临时副本库上建库/灌数/投档，绝不覆盖或清理 data/zk_sim.db
# 中的真实运行数据与历史快照（曾因直接执行默认脚本误清空运行库）。
_LIVE_DB = ROOT / "data" / "zk_sim.db"
_QC_TMP = tempfile.TemporaryDirectory(prefix="zk_qc_")
DB = pathlib.Path(_QC_TMP.name) / "zk_sim.db"
DOC = ROOT / "docs" / "02_建模与预测试阶段说明书_V1.0.docx"
SCHEMA = ROOT / "sql" / "schema.sql"
EXPECT = ROOT / "tests" / "expect"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

rows = []
fail_detail = []


def record(gate, ok, detail, status=None):
    rows.append((gate, status or ("PASS" if ok else "FAIL"), detail))
    if not ok:
        fail_detail.append(f"{gate}：{detail}")


def child_env():
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"              # 子进程往管道里写 utf-8，不随控制台代码页变
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def run(args, timeout=300):
    p = subprocess.run([sys.executable] + args, cwd=ROOT, capture_output=True,
                       timeout=timeout, env=child_env())
    out = (p.stdout or b"") + (p.stderr or b"")
    return p.returncode, out.decode("utf-8", errors="replace")


def tail(text, n=90):
    lines = [l for l in text.strip().splitlines() if l.strip()]
    return (lines[-1][:n] if lines else "")


def q(sql, args=()):
    con = sqlite3.connect(DB)
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


print("=" * 76)
print("阶段二一键质检　Python", sys.version.split()[0], "　库", DB.name, "（临时副本）")
print("=" * 76)

# ---------------------------------------------------------------- 1 建库（查库判定）
rc, out = run(["scripts/init_db.py", "--db", str(DB)])
con = sqlite3.connect(DB)
try:
    n_tab = con.execute("select count(*) from sqlite_master"
                        " where type='table' and name not like 'sqlite_%'").fetchone()[0]
    n_view = con.execute("select count(*) from sqlite_master where type='view'").fetchone()[0]
    n_idx = con.execute("select count(*) from sqlite_master"
                        " where type='index' and name not like 'sqlite_%'").fetchone()[0]
    names = [r[0] for r in con.execute("select name from sqlite_master"
                                       " where type='table' and name not like 'sqlite_%'")]
    n_fk = sum(len(con.execute(f"pragma foreign_key_list({n})").fetchall()) for n in names)
    can_select = all(con.execute(f"select count(*) from {v}").fetchone()[0] >= 0
                     for v in ("v_plan_quota", "v_bid_detail", "v_result_summary"))
finally:
    con.close()
ok = rc == 0 and (n_tab, n_view, n_fk, n_idx) == (10, 3, 25, 15) and can_select
record("1 空库建表（MS2）", ok,
       f"表 {n_tab} / 视图 {n_view} / 外键 {n_fk} / 索引 {n_idx}，三视图可查"
       if ok else f"表 {n_tab} / 视图 {n_view} / 外键 {n_fk} / 索引 {n_idx}；init_db 退出码 {rc}：{tail(out)}")

# ---------------------------------------------------------------- 2 灌数 + 导入校验
rc_seed, out_seed = run(["scripts/seed.py", "--db", str(DB)])
rc_chk, out_chk = run(["scripts/check_data.py", "--db", str(DB)])
n_stu = q("select count(*) from student")[0][0]
n_plan = q("select count(*) from plan")[0][0]
n_vol = q("select count(*) from volunteer")[0][0]
total_quota = q("select sum(init_quota) from plan")[0][0]
n_zz = q("select count(*) from zz_qualification")[0][0]
ok = (rc_seed == 0 and rc_chk == 0
      and (n_stu, n_plan, n_vol, total_quota, n_zz) == (16, 11, 70, 34, 3))
record("2 小数据集（MS3）", ok,
       f"考生 {n_stu} / 计划 {n_plan} / 志愿 {n_vol} / 自招资格 {n_zz} / 初始名额 {total_quota}；导入校验退出码 {rc_chk}"
       if ok else f"考生 {n_stu} 计划 {n_plan} 志愿 {n_vol} 资格 {n_zz} 名额 {total_quota}；"
                  f"seed {rc_seed} / check {rc_chk}：{tail(out_chk or out_seed)}")

# ---------------------------------------------------------------- 3 投档 + 断言（直接调函数）
rc_batch, out_batch = run(["engine/batch.py", "--db", str(DB)])
run_id = q("select max(run_id) from sim_run")[0][0]
status = q("select status from sim_run where run_id=?", (run_id,))[0][0]
n_adm = q("select count(*) from admission where run_id=?", (run_id,))[0][0]
n_tf, n_amt = q("select count(*), coalesce(sum(amount),0) from transfer_log where run_id=?",
                (run_id,))[0]

from engine import check as check_mod  # noqa: E402

con = sqlite3.connect(DB)
try:
    res = check_mod.verify(con, run_id)
finally:
    con.close()
bad = [r.code for r in res if not r.ok]
ok = (rc_batch == 0 and status == 2 and (n_adm, n_tf, n_amt) == (15, 5, 7)
      and len(res) == 7 and not bad)
record("3 投档引擎 + C1—C5", ok,
       f"录取 {n_adm} / 结转 {n_tf} 笔 {n_amt} 个名额 / status={status} / 断言 {len(res)} 条全 PASS"
       if ok else f"status={status} 录取 {n_adm} 结转 {n_tf}/{n_amt} 断言 {len(res)} 条，失败 {bad}；"
                  f"batch 退出码 {rc_batch}：{tail(out_batch)}")

# ---------------------------------------------------------------- 4 主数据集 vs 人工预期（直接调 compare）
from scripts.compare_expect import compare  # noqa: E402

expect = json.loads((EXPECT / "manual_expect_v1.json").read_text(encoding="utf-8"))
con = sqlite3.connect(DB)
try:
    diffs = compare(con, run_id, expect)
finally:
    con.close()
ok = not diffs
record("4 主数据集 vs manual_expect_v1", ok,
       f"{len(expect['expected']['plans'])} 个计划 / {expect['expected']['admitted_count']} 条录取 / "
       f"{len(expect['expected']['transfers'])} 笔结转 / 未录取名单逐格零差异"
       if ok else f"{len(diffs)} 处差异，前三条：{diffs[:3]}")

# ---------------------------------------------------------------- 5 四个场景
rc_sc, out_sc = run(["-m", "pytest", "tests/test_scenarios.py", "-q", "--tb=no"])
m = re.search(r"(\d+) passed", out_sc)
n_sc = int(m.group(1)) if m else 0
ok = rc_sc == 0 and n_sc >= 8
record("5 S01 / S02 / S04 / S07（MS4）", ok,
       f"{n_sc} 条用例通过：四套数据现场构造，与人工预期逐格比对，另含预期文件自洽体检"
       if ok else f"通过 {n_sc} 条，退出码 {rc_sc}：{tail(out_sc)}")

# ---------------------------------------------------------------- 6 重跑一致性（直接调 main，避开编码）
from scripts import rerun_check  # noqa: E402

rerun_check.DB_PATH = DB

buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc_re = rerun_check.main()
log = buf.getvalue()
n_ok_parts = len(re.findall(r"^\[OK", log, flags=re.M))
ok = rc_re == 0 and n_ok_parts == 4
record("6 同快照重跑一致", ok,
       "admission / bid_log / transfer_log / summary 四类各跑两次，逐行一致"
       if ok else f"{n_ok_parts}/4 类一致；{tail(log)}")

# ---------------------------------------------------------------- 7 时间戳口径
exp_times = {f.name: json.loads(f.read_text(encoding="utf-8"))["written_at"]
             for f in sorted(EXPECT.glob("*.json"))}
created_at, started_at = q("select created_at, started_at from sim_run where run_id=?", (run_id,))[0]
late = [n for n, t in exp_times.items() if not (t[:19].replace("T", " ") < started_at)]
ok = not late and created_at == started_at
record("7 时间戳（预期早于运行、口径统一）", ok,
       f"{len(exp_times)} 份预期最晚 {max(exp_times.values())[:19]} 早于运行 {started_at}；"
       f"created_at 与 started_at 同一口径"
       if ok else f"created_at={created_at} started_at={started_at}；晚于运行的文件 {late}")

# ---------------------------------------------------------------- 8 说明书与代码
with zipfile.ZipFile(DOC) as z:
    z.testzip()
from docx import Document  # noqa: E402

doc = Document(DOC)
schema_text = SCHEMA.read_text(encoding="utf-8")
mark = schema_text.index("-- ================================================================ 视图")
ddl_src, views_src = schema_text[:mark].strip(), schema_text[mark:]
one_cells = [t.rows[0].cells[0].text for t in doc.tables
             if len(t.rows) == 1 and len(t.columns) == 1]
ddl_doc = next((c for c in one_cells if "CREATE TABLE" in c), "")
views_doc = "\n".join(c for c in one_cells if "CREATE VIEW" in c)
doc_all = "\n".join(p.text for p in doc.paragraphs) + "\n" + "\n".join(
    c.text for t in doc.tables for r in t.rows for c in r.cells)
code_only = "\n".join(l for l in (ddl_doc + "\n" + views_doc).split("\n")
                      if not l.strip().startswith("--"))

checks = {
    "建表脚本与 schema.sql 逐字一致": ddl_doc.strip() == ddl_src,
    "三个视图齐全": all(v in views_doc for v in ("v_plan_quota", "v_bid_detail", "v_result_summary")),
    "表43 有 C3": "C3 录取合法" in doc_all,
    "grad_cnt 为 3": '"grad_cnt": 4' not in doc_all and '"grad_cnt": 3' in doc_all,
    "代码行无 MySQL 方言": not re.search(r"UNSIGNED|VARCHAR\(|utf8mb4|AUTO_INCREMENT|InnoDB", code_only),
    "无 compare.py 旧名": "compare.py" not in doc_all,
    "自检表无待办结论": not re.search(r"文件待落盘|未开始", doc_all),
}
ok = all(checks.values())
record("8 说明书与代码一致", ok,
       f"{sum(checks.values())}/{len(checks)} 项通过"
       + ("" if ok else f"；不一致：{[k for k, v in checks.items() if not v]}"))

# ---------------------------------------------------------------- 9 字段字典逐列一致
tbl_list = next((t for t in doc.tables
                 if [c.text.strip() for c in t.rows[0].cells][:2] == ["序", "表名"]), None)
field_tables = [t for t in doc.tables
                if [c.text.strip() for c in t.rows[0].cells][:4] == ["字段", "类型", "可空", "默认"]]
mism = []
if tbl_list is None or not field_tables:
    mism.append("找不到表清单或字段表")
else:
    names = [r.cells[1].text.strip() for r in tbl_list.rows[1:]]
    if len(names) != len(field_tables):
        mism.append(f"表清单 {len(names)} 张 / 字段表 {len(field_tables)} 张，对不上")
    con = sqlite3.connect(DB)
    try:
        for tname, tb in zip(names, field_tables):
            doc_rows = [[c.text.strip() for c in r.cells] for r in tb.rows[1:]]
            # table_xinfo 才能看到生成列 junior_key（table_info 会漏）
            db_cols = con.execute(f"pragma table_xinfo({tname})").fetchall()
            if len(doc_rows) != len(db_cols):
                mism.append(f"{tname} 列数 文档{len(doc_rows)}/库{len(db_cols)}")
                continue
            for (f, ty, nul, dfl, _k, _n), col in zip(doc_rows, db_cols):
                _cid, cname, ctype, cnotnull, cdflt, pk, hidden = col
                generated = hidden in (2, 3)
                if f != cname:
                    mism.append(f"{tname}.{f} 字段名对不上（库:{cname}）")
                if ty.upper() != (ctype or "").upper():
                    mism.append(f"{tname}.{f} 类型 {ty}≠{ctype}")
                # INTEGER 主键在 SQLite 里是 rowid 别名，pragma 报 notnull=0；生成列同理
                if not (pk == 1 and (ctype or "").upper() == "INTEGER") and not generated:
                    if (nul == "否") != bool(cnotnull):
                        mism.append(f"{tname}.{f} 可空 文档{nul}≠库{bool(cnotnull)}")
                if not generated and dfl != "生成列":
                    dd = "" if dfl in ("—", "", "NULL") else dfl
                    if dd != (cdflt or ""):
                        mism.append(f"{tname}.{f} 默认 {dfl}≠{cdflt}")
    finally:
        con.close()
record("9 字段字典逐列一致（3.3 vs 库）", not mism,
       f"{len(field_tables)} 张表逐列对齐字段名/类型/可空/默认（生成列与 INTEGER 主键按 SQLite 语义放行）"
       if not mism else f"{len(mism)} 处不一致，前五条：{mism[:5]}")

PRE_FILE = "tests/test_precheck_reason_rerun.py"
PRE_NODES = [f"{PRE_FILE}::test_precheck_baseline_all_pass",
             f"{PRE_FILE}::test_precheck_blocks_when_ctrl_below_L",
             f"{PRE_FILE}::test_precheck_p08_sees_existing_admissions"]
RSN_NODES = [f"{PRE_FILE}::test_reason_codes_cover_the_table"]
RR_NODES = [f"{PRE_FILE}::test_rerun_creates_mode2_run_with_same_result",
            f"{PRE_FILE}::test_rerun_rejects_unfinished_run"]

# ---------------------------------------------------------------- 10 预检 12 项
rc_pc, out_pc = run(["-m", "pytest"] + PRE_NODES + ["-q", "--tb=short"])
m = re.search(r"(\d+) passed", out_pc)
n_pc = int(m.group(1)) if m else 0
ok = rc_pc == 0 and n_pc == 3
record("10 运行预检 P-01—P-12（4.2）", ok,
       f"{n_pc} 条用例：基线 12 项全过；控制线低于 L 时 P-03 阻塞且不产生录取；库里已有明细时 P-08 拦下"
       if ok else f"通过 {n_pc} 条，退出码 {rc_pc}：{tail(out_pc)}")

# ---------------------------------------------------------------- 11 原因码
rc_rs, out_rs = run(["-m", "pytest"] + RSN_NODES + ["-q", "--tb=short"])
m = re.search(r"(\d+) passed", out_rs)
n_rs = int(m.group(1)) if m else 0
ok = rc_rs == 0 and n_rs == 1
record("11 未录取原因码 N-01—N-10（4.7）", ok,
       f"{n_rs} 条用例：N-09/N-01/N-08/N-04/N-02 五个分支各走一遍"
       if ok else f"通过 {n_rs} 条，退出码 {rc_rs}：{tail(out_rs)}")

# ---------------------------------------------------------------- 12 重跑语义
rc_rr, out_rr = run(["-m", "pytest"] + RR_NODES + ["-q", "--tb=short"])
m = re.search(r"(\d+) passed", out_rr)
n_rr = int(m.group(1)) if m else 0
ok = rc_rr == 0 and n_rr == 2
record("12 重跑语义（4.8）", ok,
       f"{n_rr} 条用例：mode=2、rerun_of 指向原运行、参数快照照抄、结果一致；未完成运行拒绝重跑"
       if ok else f"通过 {n_rr} 条，退出码 {rc_rr}：{tail(out_rr)}")

# ---------------------------------------------------------------- 13 全量测试
rc_all, out_all = run(["-m", "pytest", "-q", "--tb=no"])
m = re.search(r"(\d+) passed", out_all)
n_all = int(m.group(1)) if m else 0
ok = rc_all == 0 and n_all >= 27
record("13 全量 pytest", ok,
       f"{n_all} passed" if ok else f"通过 {n_all} 条，退出码 {rc_all}：{tail(out_all)}")

# ---------------------------------------------------------------- 14 遗留项
gaps = []
if not (EXPECT / "manual_expect_s03.json").exists():
    gaps.append("S03 同分比拼未做")
if not (ROOT / "scripts" / "import_data.py").exists():
    gaps.append("S11 脏数据导入未做")
if "________" in doc_all:
    gaps.append("封面与分工表姓名学号待填")
record("14 遗留项（不计入通过）", True, "；".join(gaps) if gaps else "无", status="INFO")

# ---------------------------------------------------------------- 汇总
width = max(len(r[0]) for r in rows) + 2
print()
for gate, st, detail in rows:
    print(f"{gate:<{width}}{st:<5}{detail}")
n_pass = sum(1 for r in rows if r[1] == "PASS")
n_fail = sum(1 for r in rows if r[1] == "FAIL")
print("-" * 76)
print(f"通过 {n_pass}，失败 {n_fail}，信息 {len(rows) - n_pass - n_fail}")
if fail_detail:
    print("\n失败明细：")
    for f in fail_detail:
        print("  -", f)
print("=" * 76)
_QC_TMP.cleanup()
sys.exit(0 if n_fail == 0 else 1)
