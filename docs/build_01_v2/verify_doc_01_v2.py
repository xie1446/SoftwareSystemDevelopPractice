# -*- coding: utf-8 -*-
"""核对《01_需求与计划阶段说明书_V2.0.docx》的交付前自检项。"""
from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

ROOT = Path(__file__).resolve().parents[2]
V1 = ROOT / "docs" / "01_需求与计划阶段说明书.docx"
V2 = ROOT / "docs" / "01_需求与计划阶段说明书_V2.0.docx"
DIAG = ROOT / "docs" / "diagrams"

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

fails: list[str] = []
warns: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


d = Document(str(V2))
paras = d.paragraphs
texts = [p.text for p in paras]
full = "\n".join(texts)
tbl_text = "\n".join(c.text for t in d.tables for r in t.rows for c in r.cells)
alltext = full + "\n" + tbl_text
tables = d.tables

# 1. 版本日期页眉
check("V2.0" in tables[0].rows[3].cells[1].text, "文档信息表版本为 V2.0")
check("2026 年 12 月 21 日" in tables[0].rows[9].cells[1].text, "文档信息表日期为 2026-12-21")
hdr = "\n".join(p.text for s in d.sections for p in s.header.paragraphs)
check("V2.0" in hdr and "GZ-ZK-SRS-001" in hdr, f"页眉含 V2.0 与基线编号（实际：{hdr.strip()!r}）")

# 2. 章节与附录顺序
heads = [(p.style.name, p.text.strip()) for p in paras if p.style.name.startswith("Heading 1")]
h1 = [h[1] for h in heads]
print("H1:", h1)
expect_h1_start = ["1", "2", "3", "4", "5", "6", "7", "8"]
check(len(h1) == 13, f"Heading1 共 13 个（8 章 + 附录 A—E），实际 {len(h1)}")
for i, prefix in enumerate(expect_h1_start):
    check(h1[i].startswith(prefix + " "), f"第 {i+1} 章顺序正确：{h1[i]}")
for i, ap in enumerate(["附录A", "附录B", "附录C", "附录D", "附录E"]):
    check(h1[8 + i].startswith(ap), f"附录顺序 {ap}：{h1[8+i]}")

# 3. 表号与图号
cap_nums = set()
for p in paras:
    m = re.match(r"^表\s?(\d+)\s", p.text.strip())
    if m:
        cap_nums.add(int(m.group(1)))
missing_tables = [i for i in range(1, 37) if i not in cap_nums]
check(not missing_tables, f"原表号 1—36 题注均存在（缺失：{missing_tables}）")
alltext_no_e = full
for t in tables[:-1]:
    alltext_no_e += "\n" + "\n".join(c.text for r in t.rows for c in r.cells)
for code in ("A.1", "A.2", "A.3", "A.4", "B.1", "C.1", "D.1", "D.2", "E.1"):
    check(any(p.text.strip().startswith(f"表{code}") for p in paras), f"附录表题注存在：表{code}")
check(len(tables) == 46, f"表对象共 46 个（封面信息表 + 表 1—表 36 + 附录 9 表），实际 {len(tables)}")
check(any(p.text.strip().startswith("表E.1") for p in paras), "新增表 E.1 题注存在")
fig_caps = [(i, p.text.strip()) for i, p in enumerate(paras) if re.match(r"^图\s?[123]\s", p.text.strip())]
check(len(fig_caps) == 3, f"图 1—图 3 题注存在：{fig_caps}")
check(len(d.inline_shapes) == 3, f"内嵌图片数为 3，实际 {len(d.inline_shapes)}")
for idx, cap in fig_caps:
    # 图题前一段必须是图片（drawing）
    prev_has_drawing = bool(paras[idx - 1]._p.findall(".//" + qn("w:drawing")))
    check(prev_has_drawing, f"{cap[:2]} 题注紧跟图片")

# 4. 表16 UC 与 puml
t16 = tables[16]
uc_rows = [(r.cells[0].text.strip(), r.cells[1].text.strip()) for r in t16.rows[1:]]
check(len(uc_rows) == 18 and uc_rows[0][0] == "UC-01" and uc_rows[-1][0] == "UC-18", f"表16 共 18 个用例，{uc_rows[0][0]}—{uc_rows[-1][0]}")
check(uc_rows[16] == ("UC-17", "分批续跑") and uc_rows[17][0] == "UC-18", f"UC-17/18 续号正确：{uc_rows[16]}, {uc_rows[17][0]}")
puml = (DIAG / "01_usecase.puml").read_text(encoding="utf-8")
for uid, name in uc_rows:
    ok = uid in puml and name in puml
    if not ok:
        check(False, f"用例图源缺 {uid} {name}")
check(all(uid in puml and name in puml for uid, name in uc_rows), "图 1 图源覆盖表16全部 18 个用例编号与名称")
for f in ("01_usecase.png", "01_main_flow.png", "01_gantt.png"):
    check((DIAG / f).exists() and (DIAG / f).stat().st_size > 5000, f"图 PNG 存在且非空：{f}")

# 5. 规则四层闭合：72 条，第5列非空
rule_ids = []
for ti in range(7, 16):
    t = tables[ti]
    check(len(t.columns) == 5, f"表{ti} 为 5 列")
    check("系统落点" in t.rows[0].cells[4].text, f"表{ti} 第5列表头正确")
    for r in t.rows[1:]:
        rid = r.cells[0].text.strip().replace(" ", "")
        rule_ids.append(rid)
        if not r.cells[4].text.strip():
            check(False, f"{rid} 第5列为空")
check(len(rule_ids) == 72 and len(set(rule_ids)) == 72, f"规则共 72 条且不重复，实际 {len(rule_ids)}/{len(set(rule_ids))}")
# 全文 R-XX-NN 出现集合不超出 72 条 (除 R-XX-NN 模板)
found_r = set(re.findall(r"R-[A-Z]{2}-\d{2}", alltext))
check(found_r == set(rule_ids), f"全文规则编号集合等于 72 条（多出：{sorted(found_r - set(rule_ids))}；缺：{sorted(set(rule_ids) - found_r)}）")

# 6. 无彩色字体
with zipfile.ZipFile(V2) as z:
    xml_names = [n for n in z.namelist() if n.startswith("word/") and n.endswith(".xml")]
    color_hits = []
    for n in xml_names:
        x = z.read(n).decode("utf-8", "ignore")
        # rPr 内颜色 / 高亮
        for m in re.finditer(r"<w:rPr\b.*?</w:rPr>", x, re.S):
            if "<w:color" in m.group(0) or "<w:highlight" in m.group(0):
                color_hits.append(n)
                break
check(not color_hits, f"word XML 中 rPr 无 color/highlight（命中：{sorted(set(color_hits))}）")
# 检查正文/表格/图题显式 RGB 非黑
bad_colors = []
for n in ("word/document.xml", "word/styles.xml"):
    with zipfile.ZipFile(V2) as z:
        x = z.read(n).decode("utf-8", "ignore")
    for m in re.finditer(r'w:color w:val="([0-9A-Fa-f]{6})"', x):
        if m.group(1).upper() not in ("000000", "FFFFFF"):
            bad_colors.append((n, m.group(1)))
check(not bad_colors, f"无蓝色或其他彩色字体值（异常：{bad_colors[:5]}）")

# 7. 关键数字
key_bits = [
    "16 名考生", "6 所学校", "11 条计划", "34 个初始名额", "70 条志愿", "14 个有候选轮次", "录取 15 人",
    "5 笔结转", "7 个名额", "净余 19", "K16", "N-01",
    "c7f9ca8ce1e419cb174ec8172861012b7942a2454df856658cb07a4c202df3c9",
    "16.0 s", "264.9 s", "11054", "90000", "7/7",
    "163 passed", "179 passed", "16 passed", "13 项",
    "45 条 API 路径", "62 个操作", "12 个视图", "10 张表", "3 个视图", "25 外键", "15 非唯一索引",
]
for b in key_bits:
    check(b in alltext, f"关键数字/字符串存在：{b}")

# 8. 旧口径残留（带上下文的显式旧基线说明除外）
residual_patterns = [
    r"固定\s?4\s?档", r"固定档数", r"置\s?4\s?中止", r"置\s?status\s?=\s?4", r"状态\s?4\s?中止",
    r"Java\s?17", r"Spring Boot", r"MySQL", r"MyBatis", r"docs/01-requirements", r"docs/ai-log\.md",
    r"2026 年越秀", r"755 分", r"739 分", r"待专项", r"暂未补",
    r"有效计划数", r"转入",
]
for pat in residual_patterns:
    hits = []
    for m in re.finditer(pat, alltext):
        ctx = alltext[max(0, m.start() - 28): m.end() + 28].replace("\n", " ")
        hits.append(ctx)
    # 合法上下文：明确标注旧基线/历史/口径变化/术语表旧称/附录E 原文摘要/Q4 差异说明
    allowed_ctx = ("旧基线", "未落地", "V1.0", "V1", "原“有效计划数”", "改为", "旧稿", "旧称", "未实现", "Q4", "不是 V1.0", "早期遗留", "未使用", "不参与门线", "保留", "原 V1", "原文", "历史", "不是固定 4 档", "非固定 4 档", "毛口径", "设计（原")
    bad = [h for h in hits if not any(a in h for a in allowed_ctx)]
    # 术语表第 5 条 “净有效名额（原“有效计划数”）” 应被允许
    if pat == r"有效计划数" and hits and all(("净有效名额" in h or "旧" in h or "原“" in h) for h in hits):
        bad = []
    check(not bad, f"旧口径残留清零：{pat}（上下文：{bad[:3]}）")

# 9. 双边交叉引用
def extract_docx_text(path: Path) -> str:
    dd = Document(str(path))
    return "\n".join(p.text for p in dd.paragraphs) + "\n" + "\n".join(c.text for t in dd.tables for r in t.rows for c in r.cells)

v2_doc_text = alltext
refs = {}
doc02 = ROOT / "docs" / "02_建模与预测试阶段说明书_V2.0.docx"
if doc02.exists():
    refs["02 V2.0"] = extract_docx_text(doc02)
for fn in ("03_交接说明.md", "04_系统实现与集成说明书.md", "README.md", "阶段三变更说明.md", "验收记录.md", "压测报告.md", "滑档案例.md", "四角色互审.md"):
    p = ROOT / "docs" / fn if fn != "README.md" else ROOT / "README.md"
    if p.exists():
        refs[fn] = p.read_text(encoding="utf-8", errors="ignore")

check(len(refs) >= 4, f"可读取下游文档 {len(refs)} 份：{list(refs)}")
for label, txt in refs.items():
    for pat, name in ((r"R-[A-Z]{2}-\d{2}", "规则号"), (r"S\d{2}", "场景号"), (r"N-\d{2}", "原因码"), (r"UC-\d{2}", "用例号")):
        toks = set(re.findall(pat, txt))
        if name == "场景号":
            # 只核对 01 定义的必测场景 S00—S12；下游文档中的 S13+ 可能是学生/样例编号
            toks = {t for t in toks if t in {f"S{i:02d}" for i in range(13)}}
        # UC- 在 03/04 可能指其他编号体系，仅对 01 场景/规则/原因码严格校验
        if name == "用例号" and label not in ("02 V2.0",):
            continue
        miss = sorted(t for t in toks if t not in v2_doc_text)
        check(not miss, f"{label} 引用的{name}均存在于 01 V2.0（缺：{miss}）")
    # “第一阶段表 n” 引用
    for m in re.finditer(r"第一阶段\s*(?:表\s*|表)(\d+)", txt):
        n = int(m.group(1))
        check(any(p.text.strip().startswith(f"表{n} ") or p.text.strip().startswith(f"表{n}") for p in paras), f"{label} 引用第一阶段表{n} 在 01 V2.0 存在")

# 01 内部交叉引用：正文与规则/材料表（不含附录 E 修订摘要）中的表号引用必须落在已存在题注
existing_caps = {int(m.group(1)) for m in re.finditer(r"^表\s?(\d+)\s", full, re.M)}
scan_text = alltext_no_e.replace("表 1—表 45", "")
bad_refs = []
for m in re.finditer(r"表\s?(\d+)", scan_text):
    n = int(m.group(1))
    if 1 <= n <= 36 and n not in existing_caps:
        bad_refs.append(n)
    elif n > 36:
        bad_refs.append(n)
check(not bad_refs, f"01 正文与表格的表号引用均存在题注（异常：{sorted(set(bad_refs))}）")
# “见图 n” 图号引用存在（不含“视图 25 外键”等词内数字；02 V2.0 图 4 为外部引用）
fig_bad = []
for m in re.finditer(r"(?<!视)图\s?(\d+)", scan_text):
    n = int(m.group(1))
    if 1 <= n <= 3:
        continue
    ctx = scan_text[max(0, m.start() - 12): m.end()]
    if n == 4 and ("02 V2.0 图 4" in ctx or "02 图4" in ctx):
        continue
    fig_bad.append((n, ctx))
check(not fig_bad, f"01 图号引用均有效（图 1—3 或 02 V2.0 图 4；异常：{fig_bad[:3]}）")

# 10. 修订表行数
check(len(tables[-1].rows) == 39, f"表 E.1 为 1 表头 + 38 修订行，实际 {len(tables[-1].rows)}")

# 11. 报告
print("\n==== SUMMARY ====")
print(f"tables={len(tables)} paragraphs={len(paras)} inline_shapes={len(d.inline_shapes)} rules={len(rule_ids)}")
print(f"FAILED={len(fails)}")
for f in fails:
    print("  FAIL:", f)
if fails:
    sys.exit(1)