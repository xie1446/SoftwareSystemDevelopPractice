# -*- coding: utf-8 -*-
"""V2.0 交付前自检：schema/文档同源 diff、字段逐列、旧口径残留、编号连续、关键数字、蓝色留痕。"""
import difflib
import os
import re
import sqlite3
import sys

import docx

sys.stdout.reconfigure(encoding="utf-8")
ROOT = r"D:\VScode项目\SoftwareSystemDevelopPractice"
V1 = os.path.join(ROOT, "docs", "02_建模与预测试阶段说明书_V1.0.docx")
V2 = os.path.join(ROOT, "docs", "02_建模与预测试阶段说明书_V2.0.docx")
SCHEMA = open(os.path.join(ROOT, "sql", "schema.sql"), encoding="utf-8").read()

d1 = docx.Document(V1)
d = docx.Document(V2)
ok_all = True


def rep(name, ok, extra=""):
    global ok_all
    ok_all = ok_all and ok
    print(f"[{'PASS' if ok else 'FAIL'}] {name} {extra}")


# V2 在表27(代码4-9)处插入 1 张表：原表索引 >=40 在 V2 中 +1；附录 A 为最后一张
def tv(o):
    return o if o < 40 else o + 1


# ---------- 1. 3.5 / 3.6 与 sql/schema.sql 逐字 diff
vsec = SCHEMA.find("-- ================================================================ 视图")
tab_part = SCHEMA[:vsec].rstrip()
view_part = SCHEMA[vsec:]
view_part = view_part[view_part.find("DROP VIEW IF EXISTS v_plan_quota"):].rstrip()
i2 = view_part.find("DROP VIEW IF EXISTS v_result_summary")
t22 = d.tables[tv(22)].cell(0, 0).text
t24 = d.tables[tv(24)].cell(0, 0).text
t25 = d.tables[tv(25)].cell(0, 0).text


def diff(a, b):
    la = [x.rstrip() for x in a.strip().splitlines()]
    lb = [x.rstrip() for x in b.strip().splitlines()]
    return list(difflib.unified_diff(la, lb, "docx", "schema", lineterm="", n=0))


ddl = diff(t22, tab_part)
rep("3.5 代码3-1 建表脚本 == schema.sql 表部分", len(ddl) == 0, f"diff={len(ddl)} lines")
dv = diff(t24, view_part[:i2]) + diff(t25, view_part[i2:])
rep("3.6 代码3-2/3-3 三视图 SQL == schema.sql 视图部分", len(dv) == 0, f"diff={len(dv)} lines")

# ---------- 2. 字段表逐列
con = sqlite3.connect(":memory:")
con.executescript(SCHEMA)
tables = ["sys_version", "school", "student", "volunteer", "plan", "zz_qualification", "sim_run", "admission", "bid_log", "transfer_log"]
bad = 0
for tname, ti in zip(tables, range(11, 21)):
    tbl = d.tables[tv(ti)]
    doc_rows = [[c.text.strip() for c in r.cells] for r in tbl.rows[1:]]
    info = con.execute(f"PRAGMA table_xinfo({tname})").fetchall()
    if len(info) != len(doc_rows):
        bad += 1
        print("   count mismatch", tname, len(info), len(doc_rows))
        continue
    for col, row in zip(info, doc_rows):
        name, typ, notnull, pk = col[1], col[2], col[3], col[5]
        exp_null = "否" if notnull or pk else "是"
        if col[6] in (2, 3):  # 生成列 junior_key：表达式 IFNULL(junior_id,'-') 恒非空，文档“可空=否”按语义计
            exp_null = row[2]
        if row[0] != name or row[1].upper() != (typ or "").upper() or row[2] != exp_null:
            bad += 1
            print("   mismatch", tname, name, row[:3])
rep("3.3 十张字段表逐列对上 schema（表名/类型/可空）", bad == 0, f"mismatch={bad}")

# ---------- 3. 编号连续
paras = [p.text.strip() for p in d.paragraphs]
full = "\n".join(paras)
tab_caps = [int(m.group(1)) for t in paras if (m := re.match(r"^表(\d+)\s", t))]
rep("表题号连续 1..51", tab_caps == list(range(1, 52)), f"n={len(tab_caps)} max={max(tab_caps) if tab_caps else 0}")
fig_caps = [t for t in paras if re.match(r"^图\d+\s", t)]
rep("图题号连续 图1..图4", [re.match(r"^图(\d+)", t).group(1) for t in fig_caps] == ["1", "2", "3", "4"], str([c[:26] for c in fig_caps]))
code_caps = [t for t in paras if re.match(r"^代码\s?\d+-\d+", t)]
nums = [re.search(r"代码\s?(\d+-\d+)", t).group(1) for t in code_caps]
rep("代码号连续 3-1—3-3、4-1—4-9、5-1", nums == ["3-1", "3-2", "3-3", "4-1", "4-2", "4-3", "4-4", "4-5", "4-6", "4-7", "4-8", "4-9", "5-1"], str(nums))
refs = sorted(set(re.findall(r"图\s?([1-4])", full)))
rep("正文引用图 1—4 均存在", refs == ["1", "2", "3", "4"], str(refs))
# 每个图题下一段为图片
fig_pos = [i for i, p in enumerate(d.paragraphs) if re.match(r"^图\d+\s", p.text.strip())]
ok_img = all(bool(d.paragraphs[i + 1]._p.xpath(".//*[local-name()='drawing']")) for i in fig_pos)
rep("每个图题后紧跟内嵌图", ok_img, f"fig_pos={fig_pos}")

# ---------- 4. 旧口径残留（正文 + 表；表3 的“V1.0 完整版”列与附录 A 的“原文摘要”列属历史记录，不查）
ap = next((i for i, p in enumerate(d.paragraphs) if p.text.strip().startswith("附录 A")), len(paras))
body_par = [d.paragraphs[i].text for i in range(ap)]
body_tbl = []
for ti, tb in enumerate(d.tables[:-1]):
    for ri, r in enumerate(tb.rows):
        for ci, c in enumerate(r.cells):
            if ti == 3 and ci == 1:
                continue
            body_tbl.append(c.text)
body_text = "\n".join(body_par + body_tbl)
patterns = ["八段", "十二条关系", "暂未补", "置为 4", "置 4", "每批开始前冻结", "K=4", "共八段", "尚未覆盖的场景", "部分覆盖", "另有覆盖", "待专项", "固定 4 档", "S03 与 S08", "146"]
hits = {pt: body_text.count(pt) for pt in patterns if body_text.count(pt) > 0}
rep("旧口径残留清零（正文+非附录表，表3 的 V1.0 列除外）", not hits, f"hits={hits}")

# ---------- 5. 关键数字 / 关键口径
keys = ["净有效 34", "已录取 15", "净余额 19", "14 个", "5 笔", "N-01", "K16", "163 passed", "16 passed", "13 项 PASS", "179 passed", "c7f9ca8c"]
miss = [k for k in keys if k not in body_text]
rep("小数据集与实测关键数字出现", not miss, f"missing={miss}; " + "; ".join(f"{k}={body_text.count(k)}" for k in keys))

# ---------- 6. 行数 / 新增结构
rep("表1 术语 15 行", len(d.tables[1].rows) == 15, f"{len(d.tables[1].rows)}")
rep("表3 改动清单 9 行（表头+8 项）", len(d.tables[3].rows) == 9 and d.tables[3].rows[0].cells[0].text == "项目", f"{len(d.tables[3].rows)}")
rep("6.1 标题/表46 题注/表47 周计划完好", any(t.startswith("6.1  阶段二分工") for t in paras) and "表46 阶段二周计划" in paras and "表47 阶段二里程碑" in paras, "")
rep("6.4/7.2 未受误写影响", any(t.startswith("6.4  自检") for t in paras) and any(t.startswith("7.2  未决事项") for t in paras), "")
rep("表5 关系 15 行且末行 R14", len(d.tables[5].rows) == 15 and d.tables[5].rows[-1].cells[0].text == "R14", f"{len(d.tables[5].rows)}")
rep("表50 接口 10 行且末行运行快照", len(d.tables[tv(63)].rows) == 10 and "运行快照" in d.tables[tv(63)].rows[-1].cells[0].text, f"{len(d.tables[tv(63)].rows)}")
rep("表51 未决 6 行且 Q2—Q5 已关闭", len(d.tables[tv(64)].rows) == 6 and all("已关闭" in d.tables[tv(64)].rows[i].cells[3].text for i in (2, 3, 4, 5)), "")
rep("表2 已删旧口径", "十四条关系" in d.tables[2].rows[1].cells[2].text and "九段" in d.tables[2].rows[3].cells[2].text, "")
rep("表28 已写 K=3 与 264.9 s", "K=3" in d.tables[tv(40)].rows[1].cells[2].text and "264.9" in d.tables[tv(40)].rows[1].cells[2].text, "")
rep("表41 S03/S11 已覆盖", all("已覆盖" in d.tables[tv(41)].rows[i].cells[4].text for i in (4, 12)), "")
rep("4.8.1 标题与 4.8 连续", paras[168].startswith("4.8.1") and paras[163].startswith("4.8"), f"{paras[163][:20]} / {paras[168][:24]}")
rep("5.14 节标题已改", paras[ap - 27].startswith("5.14  专项小例") or any(t.startswith("5.14  专项小例") for t in paras), "")
app = d.tables[-1]
rep("附录A 表 30x5 表头正确且 29 条数据", len(app.rows) == 30 and len(app.columns) == 5 and app.rows[0].cells[0].text == "序号" and app.rows[29].cells[0].text == "29", f"{len(app.rows)}x{len(app.columns)}")

# ---------- 7. 不保留彩色标注：全文无 0000FF，且正文无“蓝色”字样
blue = 0
for p in d.paragraphs:
    blue += sum(1 for r in p.runs if r.font.color is not None and r.font.color.rgb is not None and str(r.font.color.rgb) == "0000FF")
for tb in d.tables:
    for row in tb.rows:
        for c in row.cells:
            for p in c.paragraphs:
                blue += sum(1 for r in p.runs if r.font.color is not None and r.font.color.rgb is not None and str(r.font.color.rgb) == "0000FF")
hdr_txt = " ".join(p.text for s in d.sections for p in s.header.paragraphs)
rep("无蓝色标注（0000FF runs=0，正文无“蓝色”）", blue == 0 and "蓝色" not in body_text and "蓝色" not in hdr_txt, f"blue_runs={blue}, 蓝色={body_text.count('蓝色')}")

# ---------- 8. 图片
rep("内嵌图片 5 张（ER a/b + 主循环 + 续跑 + 状态）", len(d.inline_shapes) == 5, str([(round(s.width.cm, 1), round(s.height.cm, 1)) for s in d.inline_shapes]))
rep("V1.0 未改动（266 段/65 表）", len(d1.paragraphs) == 266 and len(d1.tables) == 65, f"p={len(d1.paragraphs)} t={len(d1.tables)}")
hdr = " ".join(p.text for s in d.sections for p in s.header.paragraphs)
rep("页眉版本号为 V2.0", "V2.0" in hdr and "V1.0" not in hdr, hdr.strip())
print("\nOVERALL:", "PASS" if ok_all else "FAIL")