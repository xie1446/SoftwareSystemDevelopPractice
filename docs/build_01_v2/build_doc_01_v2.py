# -*- coding: utf-8 -*-
"""以 V1.0 为样式模板，生成《01_需求与计划阶段说明书_V2.0.docx》。

用法：
    .venv\\Scripts\\python.exe docs\\build_01_v2\\build_doc_01_v2.py
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from docx.table import Table
from docx.text.paragraph import Paragraph

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "docs" / "01_需求与计划阶段说明书.docx"
OUT = ROOT / "docs" / "01_需求与计划阶段说明书_V2.0.docx"
DIAG = ROOT / "docs" / "diagrams"

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


# ==================================================================== helpers
def set_par_text(p: Paragraph, text: str) -> None:
    """保留段落 pPr 与首个 run 的 rPr，替换整段文字。"""
    runs = p.runs
    if not runs:
        r = p.add_run(text)
        return
    keep = runs[0]._r
    for child in list(p._p):
        if child is keep or child.tag == qn("w:pPr"):
            continue
        p._p.remove(child)
    for child in list(keep):
        if child.tag != qn("w:rPr"):
            keep.remove(child)
    t = OxmlElement("w:t")
    t.set(qn("xml:space"), "preserve")
    t.text = text
    keep.append(t)


def set_cell_text(cell, text: str) -> None:
    ps = cell.paragraphs
    p = ps[0]
    for extra in ps[1:]:
        cell._tc.remove(extra._p)
    set_par_text(p, str(text))


def clone_par_after(anchor_p: Paragraph, template_p: Paragraph, text: str) -> Paragraph:
    new_el = copy.deepcopy(template_p._p)
    anchor_p._p.addnext(new_el)
    np = Paragraph(new_el, anchor_p._parent)
    set_par_text(np, text)
    return np


def clone_par_after_tbl(anchor_tbl, template_p: Paragraph, text: str) -> Paragraph:
    new_el = copy.deepcopy(template_p._p)
    anchor_tbl._tbl.addnext(new_el)
    np = Paragraph(new_el, template_p._parent)
    set_par_text(np, text)
    return np


def ensure_cols(table: Table, n: int) -> None:
    tbl = table._tbl
    grid = tbl.tblGrid
    while len(table.columns) < n:
        gcs = grid.findall(qn("w:gridCol"))
        grid.append(copy.deepcopy(gcs[-1]))
        for tr in tbl.findall(qn("w:tr")):
            tcs = tr.findall(qn("w:tc"))
            tr.append(copy.deepcopy(tcs[-1]))
    while len(table.columns) > n:
        # 删除最后一列
        gcs = grid.findall(qn("w:gridCol"))
        grid.remove(gcs[-1])
        for tr in tbl.findall(qn("w:tr")):
            tcs = tr.findall(qn("w:tc"))
            tr.remove(tcs[-1])


def trim_rows(table: Table, n: int) -> None:
    tbl = table._tbl
    trs = tbl.findall(qn("w:tr"))
    for tr in trs[n:]:
        tbl.remove(tr)


def ensure_rows(table: Table, n: int) -> None:
    tbl = table._tbl
    trs = tbl.findall(qn("w:tr"))
    while len(trs) < n:
        new_tr = copy.deepcopy(trs[-1])
        tbl.append(new_tr)
        trs = tbl.findall(qn("w:tr"))


def set_col_widths(table: Table, widths) -> None:
    table.autofit = False
    tblPr = table._tbl.tblPr
    tblW = tblPr.find(qn("w:tblW"))
    if tblW is None:
        tblW = OxmlElement("w:tblW")
        tblPr.append(tblW)
    tblW.set(qn("w:type"), "dxa")
    tblW.set(qn("w:w"), str(int(round(sum(widths) * 567))))
    gcs = table._tbl.tblGrid.findall(qn("w:gridCol"))
    for gc, w in zip(gcs, widths):
        gc.set(qn("w:w"), str(int(round(w * 567))))
    for row in table.rows:
        for i, w in enumerate(widths):
            if i < len(row.cells):
                row.cells[i].width = Cm(w)
    # 固定列宽布局
    layout = tblPr.find(qn("w:tblLayout"))
    if layout is None:
        layout = OxmlElement("w:tblLayout")
        tblPr.append(layout)
    layout.set(qn("w:type"), "fixed")


def fill_table(table: Table, headers, rows, widths) -> None:
    ensure_cols(table, len(headers))
    trim_rows(table, 1 + len(rows))
    ensure_rows(table, 1 + len(rows))
    for j, h in enumerate(headers):
        set_cell_text(table.rows[0].cells[j], h)
    for i, row in enumerate(rows, 1):
        for j, val in enumerate(row):
            set_cell_text(table.rows[i].cells[j], val)
    set_col_widths(table, widths)


def replace_figure(p: Paragraph, img_path: Path, width_cm: float) -> None:
    if not img_path.exists():
        raise FileNotFoundError(img_path)
    for child in list(p._p):
        if child.tag == qn("w:pPr"):
            continue
        p._p.remove(child)
    p.add_run().add_picture(str(img_path), width=Cm(width_cm))


# ==================================================================== open
doc = Document(str(SRC))
paras = list(doc.paragraphs)
tables = list(doc.tables)
assert len(tables) == 45, f"V1.0 应有 45 张表，实际 {len(tables)}"
assert len(paras) == 245, f"V1.0 应有 245 段，实际 {len(paras)}"


def repl(idx: int, new: str, expect: str) -> None:
    old = paras[idx].text
    assert expect in old, f"P{idx} 校验失败：期望包含 {expect!r}，实际 {old[:60]!r}"
    set_par_text(paras[idx], new)


# ==================================================================== 文档信息表 T0
t0 = tables[0]
assert "V1.0" in t0.rows[3].cells[1].text
set_cell_text(t0.rows[3].cells[1], "V2.0 / 规则基线编号 GZ-ZK-SRS-001 不变（依据已完成系统回写）")
assert "2026 年 12 月 8 日" in t0.rows[9].cells[1].text
set_cell_text(t0.rows[9].cells[1], "2026 年 12 月 21 日")

# 页眉：原模板页眉为空，V2.0 写入版本号与规则基线编号（黑色 8.5 磅，右对齐）
sec = doc.sections[0]
hdr_p = sec.header.paragraphs[0]
for r in list(hdr_p.runs):
    r._r.getparent().remove(r._r)
hr = hdr_p.add_run("需求与计划阶段说明书 V2.0　|　规则基线：GZ-ZK-SRS-001（R-XX-NN）")
hr.font.size = Pt(8.5)
hr.font.name = "宋体"
hr._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "宋体")
hr.font.color.rgb = RGBColor(0, 0, 0)
from docx.enum.text import WD_ALIGN_PARAGRAPH
hdr_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT

# ==================================================================== 正文段落替换
repl(5, "本文件按《软件系统开发实践课程设计任务书》编写，作为课程设计第一阶段检查材料提交；文中规则编号（如 R-TD-02）在后续设计、测试与代码注释中继续沿用。V2.0（2026-12-21）以当前已完成的系统、sql/schema.sql、engine/、backend/、frontend/、tests/ 与实测输出为唯一事实来源，对全文逐条回写：规则基线仍为 GZ-ZK-SRS-001（R-XX-NN），规则编号与条文本意不变；正文、表格与图题统一使用默认黑色字体，不做蓝色或其他彩色标注，全部改动留痕见附录 E。", "本文件按")

repl(26, "（6）任务书附录 A/B/C/D：分配汇总表、规则样例库与阶段模板；任务书原件未随仓库入库，附录 B 的现实案例在 V2.0 标注为“教学改写 / 非真实政策”并列入 Q2 待核对。", "（6）任务书附录 A")
clone_par_after(
    paras[26], paras[5],
    "（7）docs/02_建模与预测试阶段说明书_V2.0.docx：ER 图、表结构、核心流程伪代码、小数据集与人工预期（2026-12-21）；（8）docs/03_交接说明.md：阶段二到阶段三的接口与数据口径；（9）docs/04_系统实现与集成说明书.md：现行系统实现、D-01—D-28 与测试证据；（10）docs/阶段三变更说明.md：第 9—13 节为现行口径；（11）docs/验收记录.md、docs/压测报告.md、docs/滑档案例.md、docs/四角色互审.md：实跑验收、15 万压测、对照实验与互审记录；（12）README.md、sql/schema.sql、engine/、backend/app/、frontend/src/、scripts/、tests/ 与 tests_qa/：代码与测试现场。",
)

repl(28, "本说明书规则基线仍为 GZ-ZK-SRS-001（R-XX-NN）。V1.0 冻结第 3 章全部规则，作为后续设计、编码与测试的基线；V2.0（2026-12-21）是依据已完成的阶段三系统对现状做的回写，不改变规则编号与条文本意：与现行实现存在差异的条目按“设计（规则条文）→ 实现变更 → 依据（阶段三变更说明第 9—13 节 / D-xx / 文件：函数）”逐条记入表 7—表 15 第 5 列与附录 E，冲突处理以规则基线加阶段三变更说明第 9—13 节现行口径为准。规则如需变更，仍走 6.6 的规则变更单并同步更新受影响的用例、必测场景、测试与代码注释；禁止只在代码中改动而不回写文档。本文档中标注“本组约定”的条目属于任务书未规定、由本组自行确定的实现口径，已在 2.5 表 5 写明结论。", "V1.0 冻结")
clone_par_after(
    paras[28], paras[28],
    "版本记录：V1.0（2026-12-08，规则基线冻结稿，8 章 + 附录 A—D，表 1—表 45、图 1—图 3）；V2.0（2026-12-21，按已完成系统回写，8 章与附录 A—D 编号不变，新增附录 E 修订对照表，续号新增 UC-17、UC-18）。V1.0→V2.0 改动摘要：① 文档信息表与页眉版本改为 V2.0、编制日期 2026-12-21，参考文件补齐本组后续文档；② 2.3—2.6 与表 2—表 6 按现行规则与仓库实际交付回写，A1—A10 写结论并单列未关闭 Q1—Q4；③ 72 条规则逐条补“系统落点（schema / engine / tests）”第 5 列，按 effective_ctrl、净有效名额、续跑、快照、P-01—P-12、V-01—V-08 等现行口径改写；④ 图 1—图 3 用 PlantUML 重绘，用例续号 UC-17/18 并同步表 16、图 1 与附录 E，表 17—表 20 按真实代码行为改写；⑤ 表 21—表 27 按 12 视图 / 45 API 路径 / 62 操作、10 表 3 视图、15 万实测、N-01—N-10 与现行技术栈重写；⑥ 第 6—8 章与附录 A—C 按实际数据重核（附录 B 标教学改写，附录 D 留占位），第 8 章改为“结论 → 依据 → 反例”；⑦ 全文默认黑色，改动仅在附录 E 留痕。",
)

repl(32, "本项目的成功标准有五条，缺一不可：", "成功标准有五条")
repl(33, "① 五条系统约束 C1—C5 在每次运行后自动断言成立：C1 每名考生每次模拟最多录取一次；C2 每条计划录取人数不超过净有效名额；C3 每条录取记录均对应有效志愿并满足资格与分数要求；C4 初始名额 + 调入 − 调出 = 已录取 + 余额（计划、学校、批次三级）；C5 汇总统计与明细一致。实测：engine/check.py 共 7 条断言（C1、C2、C3、C4-计划、C4-学校、C4-批次、C5），小数据集与 15 万压测均 7/7 PASS（docs/压测报告.md）。", "C2")
repl(34, "② 12 个必测场景 S00—S12 与最低测试示例全部有“人工预期—系统实际”对照记录：S00 为金标准（tests/test_s00_gold.py）；主数据集覆盖 S05、S06、S08、S09、S10（tests/expect/manual_expect_v1.json）；专项小例覆盖 S01、S02、S03、S04、S07（tests/expect/manual_expect_s*.json）；S11 脏数据导入（tests/fixtures/s11 + tests/test_s11_dirty_import.py）；S12 重跑一致性（scripts/rerun_check.py）。scripts/compare_expect.py 逐格零差异。", "C3")
repl(35, "③ 同一快照、同一参数重跑，录取名单、录取顺序、计划余额与统计值逐条一致：scripts/rerun_check.py 实测 admission 15、bid_log 22、transfer_log 5、summary 8 四类逐条一致；tests/test_rerun_deterministic.py::test_rerun_same_snapshot_is_identical 与 tests/test_precheck_reason_rerun.py::test_rerun_creates_mode2_run_with_same_result 覆盖 engine.rerun。", "C4")
repl(36, "④ 15 万考生、150 所公办高中、500 所初中的模拟数据可完成一次完整投档并满足时限：当前 data/zk_big.db 预检 16.0 s、完整投档 264.9 s（11054 轮、录取 90000 人、C1—C5 7/7 PASS），低于 10 分钟上限并达到 5 分钟目标（docs/压测报告.md、scripts/stress_test.py）。", "C5")
repl(37, "⑤ 必做五项功能可用，未录取原因可解释，统计结果可导出：backend 实测 45 条 API 路径 / 62 个操作、frontend 12 个视图；F-01—F-18 与 F-20 已实现，F-19（可选权限与审计）未实现；N-01—N-10 原因码与 summary、details、plans、students、reasons、score_distribution、inversion 七类 CSV/XLSX 导出均有 tests / tests_qa 覆盖（表 21、表 22、表 25）。", "② 12 个必测场景")
repl(38, "小数据集基线（data/zk_sim.db 与 tests/expect/manual_expect_v1.json）：16 名考生、6 所学校（2 所初中 + 4 所高中）、11 条计划、34 个初始名额、70 条志愿；14 个有候选轮次、录取 15 人、5 笔结转合计 7 个名额；净有效 34 = 已录取 15 + 净余 19；K16（598 分）判 N-01；data_hash=c7f9ca8ce1e419cb174ec8172861012b7942a2454df856658cb07a4c202df3c9。", "③ 同一快照")
repl(39, "测试基线（2026-12-21 实跑）：pytest tests backend/tests 共 163 passed（tests/ 52 项 + backend/tests/ 111 项）；tests_qa 16 passed；scripts/qc_all.py 13 项 PASS（其中全量 pytest 179 passed = 163 + 16）；scripts/compare_expect.py 对 manual_expect_v1 与 s01/s02/s03/s04/s07 零差异；scripts/rerun_check.py 四类逐条一致。", "④ 15 万考生")
repl(40, "V2.0 的验收只看两条：逻辑严谨（规则—约束—代码—测试四层闭合，数字处处自洽，交叉引用真实存在）与图文正确（图 1—图 3 与表 16、表 29、表 30、engine 一致，图源齐全且中文正常显示）；本阶段的成功标准仍为规则条目无歧义、用例覆盖全部必做功能、分工与进度可执行、风险有对应措施、检查材料齐备且能被逐条核对。", "⑤ 必做五项功能")
repl(41, "V2.0 的改动留痕统一在附录 E 表 E.1 修订对照表；正文与表格不做蓝色或其他彩色标注；未关闭事项单列为 Q1—Q4（表 5、7.1、附录 D），不混入正文冒充已实现。", "本阶段的成功标准")

repl(46, "招生计划的切分顺序固定为：先切第一批（有自招资格时取总计划的 10%），再从总计划中切 50% 作为名额分配，剩余部分为第三批统招。名额分配的基数是总计划，不是“扣掉自招后的剩余”，任务书给出的 400 人例子可验证这一点。出现小数时一律向下取整（本组约定 A1，已关闭）。现行实现由 backend/app/services/catalog_service.py:split_plan_quota 执行，schema 以 ck_plan_map、ck_plan_mb 与 uk_plan(year, ver, school_id, batch, category, junior_key) 约束，precheck P-02 复核切分自洽。", "招生计划的切分顺序")
repl(53, "批次与计划的结构还有两条硬约束：同一高中可以有多个批次的计划，但统招接收批次只能在第三批或第四批中选一个；只有第三批招生的高中才允许设置第一批、第二批计划，第四批高中仅设第四批统招计划。现行实现以 schema 约束 ck_school_batch、ck_plan_map 与运行预检 P-04 阻断；数据导入校验另见 V-01—V-08（表 15）。配置错误时不允许运行。", "批次与计划的结构")
repl(57, "下列条目是任务书未明确、但实现时必须做出选择的地方。截至 2026-12-21，V1.0 列出的 A1—A10 已全部关闭并在系统中固化（表中给出结论与落点）；仍未关闭的事项以 Q1—Q4 单列在表末，不混入已确认假设。", "下列条目是任务书未明确")
repl(58, "表5 假设关闭结论与待确认事项（截至 2026-12-21）", "表5 假设与待确认事项")
repl(60, "任务书把开发过程分为四个阶段，并规定了每阶段应完成的工作与检查材料。本表把四个阶段与本组 2026-12-21 的实际产出对应起来；阶段一的产出为本文档 V2.0（原 V1.0 保留）及附录 E，全部材料的责任人与状态见 7.1 表 34（D-01—D-24）。", "任务书把开发过程")
repl(62, "注：阶段时间以任课教师通知为准；表中周次为建议排期，详见 6.2 表 29、表 30 与图 3；历史排期不改写，实施状态按事实标注（W1—W6 已实现，独立第二台新机换机复现与演示脚本见 Q3 待确认）。", "注：阶段时间")

# 第 3 章导语
repl(66, "本章共 72 条规则：R-PL-01—R-PL-10、R-GR-01—R-GR-08、R-ZZ-01—R-ZZ-07、R-TD-01—R-TD-12、R-TF-01—R-TF-05、R-JZ-01—R-JZ-07、R-TJ-01—R-TJ-10、R-YX-01—R-YX-08、R-JY-01—R-JY-05。V2.0 为表 7—表 15 每条规则增设第 5 列“系统落点（实现与测试证据）”：70 条已实现；R-PL-10 主体已实现（停用生效与历史保护），可选的操作人/时间留痕未实现；R-YX-08（可选操作审计）未实现。无编造的规则编号、字段、约束名或原因码。", "每条规则包含三个要素")
repl(68, "规则冲突时按以下顺序取用：任务书原文 > 任课教师书面答疑 > 本文档 2.5 表 5 的已关闭结论 A1—A10 > 阶段三变更说明第 9—13 节现行口径与 docs/04 的 D-01—D-28 > 组内实现约定。任何一级的结论都要写入文档或答疑记录，不得以“代码里已经是这样”为理由解释规则。规则条文与实现存在出入的，在表 7—表 15 第 5 列与附录 E 写清“设计（规则条文）→ 实现变更 → 依据（阶段三变更说明第 n 节 / D-xx / 文件：函数）”，规则编号与条文本意不改；冲突处理以规则基线加阶段三变更说明第 9—13 节现行口径为准。", "规则冲突时按以下顺序")
repl(70, "计划切分是全部投档的前提。本组把“总计划如何切成三批”和“名额如何落到初中”固化为可校验的公式，避免各人按不同理解各算一套。现行实现：catalog_service.split_plan_quota 按 10% / 50% 向下取整切分；schema 以 ck_plan_map、ck_plan_mb、uk_plan(year, ver, school_id, batch, category, junior_key) 约束；precheck P-02 复核切分自洽；计划停用保护已实现（R-PL-10 可选留痕未实现）。", "计划切分是全部投档的前提")
repl(73, "梯度区间是把连续总分映射为离散优先级的唯一依据。规则的关键在边界：等于梯度线归入较高梯度，低于 L 直接退出，且 L 与 G1 必须是投档前确定的参数。现行实现为参数化档数：K=⌈(G1−L)/Δ⌉，总档数 K+1，末档下界为 L，不是固定 4 档（engine/candidate.py:validate_params、grad_bounds、grad_of；precheck P-01）；一、二批门线由 engine/batch.py:effective_ctrl 取 max(L, plan.ctrl_line)，三、四批取 L，ctrl_b1—b4 仅兼容保留。", "梯度区间是把连续总分")
repl(76, "一批只有一道门槛、一个志愿、一份校内排名，不参与梯度循环。把“分数只作门槛、排名决定顺序”写清楚，可避免误用二至四批的排序逻辑。现行实现：schema ck_plan_map 与 precheck P-04 保证只有第三批统招高中可设一批计划；engine/batch.py:ZZ_SQL 按 qual_status=1、志愿 1 指向该校、总分 ≥ max(L, plan.ctrl_line) 过滤并按 z.rank_no 升序试投。", "一批只有一道门槛")
repl(79, "这是系统的核心。规则必须明确调度单位是“梯度—志愿序号—计划”的轮次，而不是“考生”；同时把名额隔离、满额即止与一人一次写成硬条件。现行实现：第一至四批串行；第一批按计划逐校单循环；第二至四批执行“梯度 g=1..K+1 → 志愿 k=1..上限 → 计划 plan_id 升序”三重循环，候选由单条 SQL_ROUND 一次取回并按 total_score DESC、tie_no ASC、student_id ASC 排序；二批按（学校，初中）解析唯一子计划；入轮前余额 ≤ 0 整轮记 N-07 且不计轮次；scope 0—4 与续跑见 R-YX-02 与 UC-17。", "这是系统的核心")
repl(82, "同分序号只在同一总分内起作用，是排序的最后一道确定性保障。规则要同时约束生成、校验与排序三处，否则同一份数据在不同实现中会排出不同顺序。现行实现：schema uk_stu_tie(year, ver, total_score, tie_no)、precheck P-06 与 candidate.SQL_ROUND 三段排序；生成规则为选做（R-TF-02），已由 scripts/gen_bigdata.py 使用 seed 与组内洗牌实现。", "同分序号只在同一总分内")
repl(85, "结转是唯一会改变计划数量的环节，也是最容易重复加名额的地方。规则要规定时点、来源、去向、流水与幂等键。现行实现：engine/transfer.py:run_transfer 仅在 scope ∈ {0,2,3} 的第二批结束、第三批开始前调用一次；按学校分组，来源计划按 (batch, plan_id) 升序，目标为该校启用的第三批 TK 计划；以 transfer_log 主键 (run_id, from_plan_id, to_plan_id) + INSERT OR IGNORE 幂等，并写 TRANS 日志；无独立“结转”接口。", "结转是唯一会改变计划数量")
repl(88, "最低录取分与末位考生来自两个不同的计算口径，混用会直接答错任务书的检查问题。统计层级必须与计划层级一致，不能把学校总体与分批计划合并计算。现行实现：视图 v_result_summary 按学校×批次聚合且只统计 p.status=1，min_score 与 last_* 分列；计划级由 stats_repo.plan_stat 同口径计算；空组输出“无”（R-TJ-04）；倒挂分析由 /api/stats/inversion 提供（R-TJ-10）。", "最低录取分与末位考生")
repl(91, "本系统的可信度依赖“输入可冻结、结果可重跑”。规则把快照、版本、互斥与回滚写成运行的前提条件，而不是事后补日志。现行实现：engine/precheck.py P-01—P-12 分级，阻塞项命中即置 status=3 且不写明细；C1—C5 断言失败删除本次 run_id 的 admission、bid_log、transfer_log 并置 status=3；运行前写 input_run_{run_id}.db，运行中写 progress_{run_id}.json，成功后写 run_{run_id}.db 与 meta 至 data/run_snapshots/；历史回看优先读只读快照；重置走 POST /api/runs/reset（先备份至 data/backup/，再清空四表与快照）；sim_run.status 实现只写 0—3，4 为保留值（D-05）；运行状态流转与续跑亦见 02 V2.0 图 4 与 4.8 节，本图不重复绘制。", "本系统的可信度")
repl(94, "校验分阻断与警告两级：放行脏数据会污染结果，过度拦截又会挡住合法数据。规则明确每类问题的级别与处理方式。现行实现：导入校验 V-01—V-08 由 scripts/check_data.py 与 import_service 执行（V-01、V-02、V-03、V-04、V-06、V-07 阻塞；V-05、V-08 警告）；运行预检 P-01—P-09 阻塞、P-10—P-12 警告；V-08 警告在运行预检中由 P-03 升级为阻塞。", "校验分阻断与警告两级")

# 第 4 章
repl(104, "图1 系统用例图（18 个用例，按主参与者分列）", "图1 系统用例图")
repl(105, "这张图约束了什么：① 参与者只有数据管理员、投档操作员、查询与检查人员三类；② 图内 18 个用例与表 16 的 UC-01—UC-18 编号、名称逐项一致，不重不漏；③ 左列为数据准备（UC-01—UC-07），中列为投档执行与运行治理（UC-08—UC-11、UC-16—UC-18），右列为查询、统计与实验（UC-12—UC-15）；④ 用例间先后依赖由表 17—表 20 的事件流约束，图中不引入 include/extend 关系；⑤ 用例图源为 docs/diagrams/01_usecase.puml，由 PlantUML 渲染 PNG 嵌入。", "用例按参与者分三列")
repl(109, "下列四个用例覆盖了规则最密集、最容易出错的四个环节：投档主循环、名额结转、结果解释与滑档对照。其余用例的流程在原型界面与表 7—表 15 的落点列中直接体现，不再逐一展开。", "下列四个用例")
repl(112, "图2 投档执行主流程与三重循环结构（engine/batch.py）", "图2 投档执行主流程")
repl(113, "这张图约束了什么：① 四批严格按 1→2→3→4 串行；② 第一批按计划逐校以考核排名单循环；第二至四批执行“梯度（g=1..K+1）→ 志愿（k=1..上限）→ 计划（plan_id 升序）”三重循环；③ 结转只在第二批结束、第三批开始前执行一次，scope 0/2/3 触发；④ 预检阻塞或 C1—C5 断言失败时 status=3，断言失败删除本次 run_id 的 admission、bid_log、transfer_log；⑤ 主流程由 engine/batch.py:execute、_run_scope_loop、run_batches 落地，scope 0—4 与续跑由 UC-17 承接；图源为 docs/diagrams/01_main_flow.puml。", "流程的要点有三")
repl(118, "第 4.3 节的用例清单已带“关联规则”列；V2.0 进一步把 72 条规则的落点写入表 7—表 15 第 5 列，并在 docs/04 第 10 章给出规则—测试矩阵。原计划附表《规则与测试追溯矩阵》独立 XLSX 未生成（表 34 D-02 未实现），内容已并入上述表列。后续测试用例标题必须包含所验证的规则编号（如 TC-S01-R-GR-07），使测试报告、缺陷单与代码提交信息能够回到同一条规则上。", "第 4.3 节的用例清单")

# 第 5 章
repl(121, "任务书列出的五项必做功能与本清单的对应关系是：（1）基础数据管理 → F-01—F-07；（2）投档执行 → F-08—F-11、F-17；（3）结果查询 → F-12、F-13；（4）统计输出 → F-14—F-16；（5）高分滑档案例构造与对照 → F-18。现行实现核对（2026-12-21）：F-01—F-18 与 F-20 均已实现，落到 backend 实测 45 条 API 路径 / 62 个操作与 frontend 12 个视图；F-19（权限与审计，可选）未实现，仅 sim_run.oper 记录发起人；F-16 倒挂分析与 F-18 滑档实验已实现。", "任务书列出的五项必做功能")
repl(126, "任务书要求至少覆盖七类实体或等价关系。下表按 sql/schema.sql 与 02 V2.0 第 3.3—3.6 节回写为 10 张表，字段名、类型、主键、外键、唯一键、生成列 junior_key 与关键 CHECK 约束均与建表脚本一致，不另立口径；3 个视图的统计口径在表后单独列出。建表脚本需在连接上执行 PRAGMA foreign_keys=ON 使外键生效，全部约束由 scripts/qc_all.py 的 P01—P02 复核（10 表、3 视图、25 外键、15 非唯一索引）。", "任务书要求至少覆盖七类实体")
repl(128, "数据量级以现场实测为准：15 万规模 data/zk_big.db 含 150000 名考生、150 所高中、500 所初中、16760 条计划（主计划与二批子计划合计）、90000 个初始名额、1200600 条志愿；scripts/stress_test.py 实测预检 16.0 s、data_hash 3.25 s、完整投档 264.9 s（11054 轮、录取 90000 人、C1—C5 7/7 PASS，docs/压测报告.md）。这一量级决定了两条实现取向：投档按“批次—梯度—志愿—计划”用单条 SQL_ROUND 集合取数，日志只记决策点；查询与导出按运行快照分页读取。小数据集 data/zk_sim.db 为 16 名考生 / 2 所初中 / 4 所高中 / 11 条计划 / 34 个初始名额 / 70 条志愿，用于人工预期对照。", "数据量级按任务书加分项")
repl(129, "数据版本是“可重复运行”的载体：sys_version 以（year, ver）标识版本，data_hash 按当前版本参数与表内容计算 SHA-256；每次导入、修改、停用或实验后重算，运行只引用版本号与哈希，不引用“当前数据库状态”。历史版本只读可查；重跑前校验 data_hash 非空且一致，否则返回 409 E-RUN-HASH。运行开始前保存与该 run_id 绑定的输入快照 input_run_{run_id}.db，成功提交后保存 run_{run_id}.db 与 meta 至 data/run_snapshots/；快照与主库分离，重置前先备份整库至 data/backup/。", "数据版本是“可重复运行”的载体")
repl(135, "判定顺序固定由 engine/reason.py:judge（批量版 judge_many 同序）执行：① 已有录取记录 → N-09（轨迹中录取后的后续志愿标 EXITED / N-09）；② 总分 < L → N-01，优先于全部志愿与排名类原因；③ 按批次 1→4、每批按志愿序号升序逐志愿：该批无有效志愿先记回退 N-04 并继续；找不到计划时二批判 N-05、其他批判 N-06；一批先查自招资格，无有效资格判 N-03；分数低于门线（一、二批 max(L, plan.ctrl_line)，三、四批 L）判 N-02；计划已录满则以该计划 bid_log 首条 quota_after=0 的 (batch, grad, vol) 为 filled，严格早于当前志愿判 N-07，否则判 N-08，首个有效志愿即返回。④ 四批均无有效志愿返回 N-04；循环无命中时以 N-10 兜底（正常数据不可达）。边界：bid_log 只记决策点 ADMIT / REJECT / TRANS；轨迹对无日志的志愿用 _derive_reason 推导原因，evidence=derived，quota_before/after/seq_no 为 null；有日志时 evidence=bid_log。", "判定顺序固定为")
repl(143, "任务书规定五条系统约束（C1—C5），本组把它们写成每次运行后自动执行、失败即清空本次明细并置运行失败的断言；engine/check.py 共 7 条断言（C1、C2、C3、C4-计划、C4-学校、C4-批次、C5），小数据集与 15 万压测均 7/7 PASS。12 个必测场景与最低测试示例 S00 来自任务书，V2.0 按现状标注：S00 金标准（tests/test_s00_gold.py::test_s00_gold）；主数据集覆盖 S05、S06、S08、S09、S10（tests/expect/manual_expect_v1.json + tests/test_smallset_engine.py）；专项小例覆盖 S01、S02、S03、S04、S07（tests/expect/manual_expect_s*.json + tests/test_scenarios.py）；S11 脏数据导入（tests/fixtures/s11 + tests/test_s11_dirty_import.py）；S12 重跑一致性（scripts/rerun_check.py + tests/test_rerun_deterministic.py）。S00—S12 全部已覆盖；预期文件 written_at 先于运行，不得用系统输出反充预期。", "12 个必测场景来自任务书")
repl(146, "任务书要求自行选择开发语言、框架与数据库，并说明理由、保证能够复现运行。下表按 2026-12-21 仓库代码、requirements.txt、frontend/package.json 与 deploy/ 实际技术栈回写，删除与现行实现不符的旧基线选型（V1.0 中的 Java 17 + Spring Boot + MySQL + MyBatis 未落地）。系统当前为 45 条 API 路径 / 62 个操作（FastAPI OpenAPI 实测；docs/04 第 1.1 节记录的 43/60 为新增 /api/plans/generate 与 /api/meta/versions/{year}/{ver}/first-gradient 之前的时点）。", "任务书要求自行选择开发语言")
repl(147, "表27 技术选型（现行实现，2026-12-21 核对）", "表27 技术选型")
repl(148, "复现要求与现状：README 写明依赖版本、初始化顺序、样例数据来源与种子、启动命令、演示入口与已知限制；本地复现按 README 快速开始执行 scripts/init_db.py → scripts/seed.py → scripts/check_data.py → engine/batch.py（或 scripts/stress_test.py）→ scripts/compare_expect.py → scripts/rerun_check.py → pytest。容器化部署执行根目录“启动Docker部署.bat”（deploy/docker-compose.yml：backend 8000 映射宿主 8001，nginx 80 映射 8080，卷 ../data:/app/data，带 healthcheck；停止用“停止Docker部署.bat”）。2026-12-21 实测：pytest tests backend/tests 163 passed，tests_qa 16 passed，scripts/qc_all.py 13 项 PASS（全量 pytest 179 passed），compare_expect 零差异，rerun_check 四类一致；Docker 容器复验通过（D-06），独立第二台新机换机复现与演示脚本列入 Q3 待确认。注：02 V2.0 第 3.1 节“与阶段一表 27 列的 MySQL 8.0 相比”是对 V1.0 基线选型的承接说明；V2.0 表 27 已按实际实现的 SQLite 回写，02 文档不改，语义差异在附录 E 记明。禁止把数据库文件、真实个人信息与密钥提交到仓库；样例数据由生成器按种子重建。", "复现要求：README 必须写明")

# 第 6—7 章
repl(158, "图3 阶段进度与里程碑（排期基线与实施状态，与表29/表30一致）", "图3 阶段进度与里程碑")
clone_par_after(
    paras[158], paras[105],
    "这张图约束了什么：① 周次 W1—W6 与日期取自表 29，阶段条与任务一一对应；② MS1—MS8 的编号、日期与名称取自表 30，不另立里程碑；③ 排期是建议基线，不因 V2.0 回写改写历史排期，实施状态以表 29、表 30 新增列为准；④ 图 3 为按事实生成的表格型甘特图，图源为 docs/diagrams/01_gantt.puml，由 PlantUML 渲染 PNG 嵌入。",
)
repl(164, "仓库实际目录与职责：docs/（01 V1.0 与 V2.0、02 V1.0 与 V2.0、03 交接说明、04 系统实现与集成说明书、阶段三变更说明、验收记录、压测报告、滑档案例、四角色互审，以及 diagrams/ 图源与 build_v2/、build_01_v2/ 构建脚本）；sql/（schema.sql：10 表、3 视图、25 外键、15 非唯一索引）；engine/（batch、precheck、candidate、transfer、reason、quota、check 七个模块）；backend/app/（FastAPI 服务、路由、校验与快照）；frontend/src/（Vue 3 前端 12 个视图与 router/index.ts）；scripts/（init_db、seed、import_data、compare_expect、rerun_check、qc_all、gen_bigdata、stress_test 等）；tests/（52 项）、backend/tests/（111 项）、tests_qa/（16 项）、tests/expect/ 与 tests/fixtures/s11；data/（运行库、run_snapshots/、backup/、experiments/）；deploy/（docker-compose.yml、Dockerfile.backend、Dockerfile.frontend、nginx.conf、entrypoint.sh）；根目录 README.md、requirements.txt、启动Docker部署.bat、停止Docker部署.bat。", "仓库目录建议")
repl(168, "评审节点固定为五个：规则评审（W1 末，M1 主持）、数据模型评审（W2 末，M2 主讲）、预测试准入评审（W3 末，M3 演示）、代码评审（持续，PR 制）、交付评审（W6 中，全员）。每次评审留下结论、待办与责任人，模板见附录 D；实际互审与验收记录见 docs/四角色互审.md 与 docs/验收记录.md（附录 D 会议/签署截至 2026-12-21 仍为空模板，列入 Q2）。", "评审节点固定为五个")
repl(173, "规则变更走规则变更单（RCR），流程固定为五步：提出（说明触发事实与影响范围）→ 评估（列出受影响的规则、用例、场景、测试与代码）→ 决策（M1 与相关角色确认，涉及口径的须有教师答复）→ 实施（同步改文档、测试与代码，禁止只改一处）→ 验证（重跑相关场景）。阶段三的实际变更已汇总于 docs/阶段三变更说明.md 第 9—13 节与 docs/04 的 D-01—D-28；V2.0 不新增规则变更单，仅按已完成系统回写现状并在附录 E 逐条留痕。", "规则变更走规则变更单")
repl(174, "变更影响面按“规则编号 → 用例 → 必测场景 → 测试用例 → 代码模块 → 报告章节”逐项勾选；本阶段实际通过 docs/04 的 D-01—D-28 记录阶段三产出与偏差（V2.0 在表 34 续号补 D-13—D-24）。旧运行快照不随规则说明回写而改变，历史结果仍按旧快照解释，新运行使用同一规则基线 + 当前参数的版本。", "变更影响面按")
repl(176, "每周两次例会：周一 30 分钟排期，周五 30 分钟复盘；每次会议只产出三样东西——结论、待办、责任人。教师答疑与评审记录按 docs/四角色互审.md 与 docs/验收记录.md 的实际记录归档，避免“口头理解”分叉；附录 D 会议与签署为待确认模板（Q2），不编造会议内容或签字。", "每周两次例会")
repl(180, "使用记录落在 docs/04_系统架构与代码实现_提示词.md 与 docs/四角色互审.md：按日期、环节、工具、提示要点、采用内容、人工修改与验证方式记录；旧稿所称 docs/ai-log.md 未入库。涉及投档核心逻辑的生成代码，由 M3 逐行讲解并补注释，评审时能回答“为什么这个循环在外层”。设计报告设“AI 使用说明”一节，按环节列出，不夸大也不隐瞒。", "使用记录写入")
repl(183, "下表按 2026-12-21 仓库实际交付更新。状态只使用“已实现 / 未实现 / 待确认”三种；材料统一放在仓库 docs/ 目录（无旧稿所称 docs/01-requirements），命名与编号一致；D-02 独立 XLSX 追溯矩阵未生成，其内容已并入表 7—表 15 第 5 列与 docs/04 第 10 章。", "下表是本阶段应提交")
repl(186, "自检表逐条对应任务书要求，标出 V2.0 落实位置与 2026-12-21 证据。状态只使用“已实现 / 未实现 / 待确认”三种，不用“部分完成”；任务书原件与评分标准原表未随仓库入库，条款文字沿用 V1.0 转录并列入 Q2 待核对（含小集计划人数 1—6 与转录“每计划 1—3 人”的字面差异 Q4）。", "自检表逐条对应")
repl(190, "表36 评分项与本阶段对应动作（V2.0 证据位置）", "表36 评分项")
repl(191, "三条红线需要提前避免：一是核心流程出现重复录取、超额录取或梯度志愿顺序错误，这类问题必须先修复再谈界面；二是用系统输出反充人工预期，或补造提交记录，一经发现整项测试分归零；三是把学校录取最低分当作投档条件，使规则自我循环。V2.0 的落实证据：C1—C5 7/7 PASS（engine/check.py，小集与 15 万压测）；compare_expect 逐格零差异（tests/expect/manual_expect_v1.json 与 manual_expect_s*.json）；tests/test_s00_gold.py 与 S01—S12 覆盖；参数化门槛与计划控制线不由录取结果回写（R-GR-01、R-PL-07、precheck P-03）。", "三条红线需要提前避免")

# 第 8 章
repl(193, "任务书列出五道检查问题，用于判断组内是否真正理解规则。下列回答按“结论 → 依据（规则编号 / 文件：函数 / 数据）→ 反例”重核，引用数据以 2026-12-21 现场命令与 tests/expect 为准。附录 B 的 6 个现实案例在 V2.0 标注为教学改写 / 非真实政策，仅作规则理解，不作为验收依据；本组可复核例证为 S00 金标准、16 人小数据集、data/case_slide.db 滑档案例与 S01—S12。", "任务书列出五道检查问题")

repl(195, "结论：不能。投档的优先序是“批次 → 梯度 → 志愿序号 → 分数（同分序号）”，分数只在同一批次、同一梯度、同一志愿轮次、同一计划内部用于排序（R-GR-07、R-TD-02、R-TD-07）。按总分从高到低逐人扫描全部志愿，等于把分数提到梯度与志愿序号之上，改变了规则定义的调度单位。", "结论：因为投档的优先序")
repl(196, "依据：engine/batch.py:run_batches 以批次 → 梯度 g=1..K+1 → 志愿 k=1..上限 → 计划 plan_id 升序推进，每轮通过 engine/candidate.py:fetch_round_candidates 的单条 SQL_ROUND 取候选并按 total_score DESC、tie_no ASC、student_id ASC 排序；tests/test_scenarios.py::test_s01_grad_before_volunteer、test_s02_volunteer_before_score 与 tests/test_s00_gold.py::test_s00_gold 验证。反例：S00 金标准中 A 校第三批 2 个名额，甲 690 分（同分序号 5）第一志愿、乙 710 分（同分序号 9）第二志愿且第一志愿校 B 名额为 0；按规则先处理志愿 1 录甲（顺序号 1），再处理志愿 2 录乙（顺序号 2），最低分 690、末位考生乙 710 分志愿 2。若按总分逐人扫描，顺序会变成乙、甲（名额 1 个时乙会挤掉甲），末位考生与顺序号全部改变。", "反例：把任务书最低测试示例")
repl(197, "机制原因：规则的调度单位是“梯度—志愿—计划”轮次；逐人扫描以考生为单位，无法表达“所有考生第 k 志愿处理完才进入第 k+1 志愿”，且二批子计划按（高中，所属初中）隔离，跨池回溯会破坏“一人一次”。本组用 S00 金标准与 S02 场景固化这一反例。", "机制原因：")

repl(199, "结论：名额分配按（高中，生源初中）拆成独立子计划，考生只能竞争自己所属初中获得的子计划，不同初中的名额不得互相挤占（R-PL-05、R-TD-04、R-TD-05）。去掉所属初中，就等于把定向配额改成全校共享，直接违反规则。", "结论：名额分配是")
repl(200, "依据：schema plan 以 junior_key = IFNULL(junior_id,'-') STORED 参与唯一键 uk_plan(year, ver, school_id, batch, category, junior_key)，二批计划由 ck_plan_mb 强制 junior_id 非空；engine/candidate.py:fetch_round_candidates 在二批以 (school_id, junior_id) 为键构造 plans_by_key，只向对应子计划投档；engine/transfer.py 按来源计划逐个结转，不跨初中调剂；precheck P-11 对“考生初中有对应子计划”给警告。", "后果有三")
repl(201, "反例与例证：若把二批名额当作学校一个池子，高分初中考生会占满名额，弱初中子计划形同虚设，且“各子计划最低分与三批统招最低分”的倒挂分析（R-TJ-10）失去统计单元；结转也无法按子计划余额逐笔重算。tests/test_scenarios.py::test_s07_quota_isolation 与 tests/expect/manual_expect_s07.json 验证两所初中子计划独立排序、余额与最低分互不影响，compare_expect 零差异。", "例证：任务书附录 A2")

repl(203, "结论：不一定。最低录取分是该计划已录取考生总分的最小值；末位考生是按实际录取顺序（投档日志 ADMIT 的最大 log_id）最后录取的人。末位考生的分数不会低于最低录取分，但完全可能高于它（R-TJ-01—R-TJ-03）。", "结论：不一定")
repl(204, "依据：视图 v_result_summary 分别输出 min_score（MIN(total_score)）、min_score_tie_no（最低分录取者中按 seq_no DESC、log_id DESC、student_id DESC 取首名的同分序号）、last_student / last_score / last_vol_no / last_tie_no / last_student_tie_no（按 ADMIT 日志 log_id DESC、seq_no DESC、student_id DESC 取首名）；计划级 stats_repo.plan_stat 同口径。反例（S00 金标准）：A 校第三批 2 个名额，甲（JIA）690 分同分序号 5 志愿 1 顺序号 1 先录，乙（YI）710 分同分序号 9 志愿 2 顺序号 2 后录；故 min_score=690、min_score_tie_no=5，last_student=YI、last_score=710、last_vol_no=2、last_tie_no=9。若把最低分考生当末位，会错报甲 690 分志愿 1，顺序号与统计对不上（tests/test_s00_gold.py::test_s00_gold）。", "原因：同一计划会在多个")
repl(205, "两者也可能相等：滑档案例 data/case_slide.db 中 C 校第四批最低分与末位均出现在 685 分（调整志愿前最低分 685、末位 S19 685 分同分序号 2 志愿 1，最低分同分序号与末位同分序号仍分字段存储）；无人录取时最低分、最低分同分序号、末位考生全部输出“无”（R-TJ-04，backend/tests/test_audit_fixes.py::test_four_level_empty_groups_all_show_no、test_min_score_tie_and_last_student_consistency）。", "两者也可能相等")

repl(207, "结论：靠循环嵌套顺序保证——第二至四批外层是梯度 g=1..K+1（高→低），中层是志愿序号 k=1..上限（小→大），最内层是该批计划按 plan_id 升序；只有同一批次、同一梯度、同一志愿序号、同一计划内才按总分降序、同分序号升序、考生编号升序排序（R-GR-07、R-TD-02、R-TD-06、R-TF-04）。第一批为例外：按计划逐校以考核排名单循环（R-ZZ-05）。", "结论：靠三重循环")
repl(208, "依据：engine/candidate.py:fetch_round_candidates 用单条 SQL_ROUND 按批次取候选，门线由 engine/batch.py:effective_ctrl 计算（一、二批 max(L, plan.ctrl_line)，三、四批 L），输出按 total_score DESC, tie_no ASC, student_id ASC 排序；engine/batch.py:run_batches 按 g→k→plan_id 顺序逐计划取候选试投。反例：若把志愿或计划放到梯度外层，低梯度第一志愿会先于高梯度后续志愿处理，违反 R-GR-07；若只在计划内按总分排序而不按梯度分轮，梯度优先被破坏。tests/test_scenarios.py::test_s04_boundary_scores 验证等于梯度线归入高档、低于 L 退出。", "说明：对任意两名考生")
repl(209, "例证：tests/test_scenarios.py::test_s01_grad_before_volunteer 构造 S01（高梯度考生志愿 2 与低梯度考生志愿 1 竞争，高梯度先处理），test_s02_volunteer_before_score 构造 S02（同梯度 690 分考生志愿 1 先于 700 分考生志愿 2 处理），两份 manual_expect_s01/s02.json 与系统结果零差异。反例：若把两层顺序调换（志愿在外、梯度在内），S01 的低梯度第一志愿会抢走高梯度名额，测试立即失败。", "例证：附录 B 小 H")

repl(211, "结论：倒挂确实存在——某初中通过名额分配进入某高中的最低分，可能高于该高中第三批统招的最低分（R-TJ-10）。它不是规则错误，而是“子计划小池子 + 定向配额”的结果。", "结论：倒挂是真实存在")
repl(212, "口径与依据：/api/stats/inversion 与 stats_service 只比较同年度、同一高中、已启用的二批子计划最低分与该校三批统招最低分，仅取已有录取的计划，差值 > 0 标记倒挂；不得跨批次、跨类别比较，不得用学校总体最低分代替计划级最低分。", "成因：名额分配子计划")
repl(213, "实测数据（小数据集 data/zk_sim.db 2027-V1，共 5 行正差）：H1-C1 子计划最低 690 对 H1 三批统招 610，差 +80；H1-C2 722 对 610，差 +112；H2-C1 698 对 661，差 +37；H2-C2 670 对 661，差 +9；H3-C1 675 对 628，差 +47；H3-C2 无二批录取、H4 仅四批招生，均不列入。调整志愿亦可改变倒挂结果：滑档案例 S05_ADJUST 后 B 校三批最低分 695→700、C 校四批最低分 685→680，受影响 11 人（docs/滑档案例.md）。附录 B 的现实年度案例无公开来源，仅作教学改写，不作本项证据。", "数据：任务书附录 A2")
repl(214, "实现：统计页 Stats.vue 的“倒挂分析”视图调用 /api/stats/inversion，输出差值、子计划规模、末位考生与最低分同分序号；解释时同时给出池规模与志愿结构，避免把统计现象误读为录取错误。反例：拿某校二批所有子计划合并后的最低分与三批比较（例如 H2 合并后为 670），会掩盖 C1 子计划 +37 与 C2 +9 的差异；跨批次或跨类别比较会制造假倒挂。", "实现：统计页设")

# 附录 A—D
repl(216, "本附录给出三组可直接用于人工推演的算例：计划如何切分、梯度区间如何生成与边界如何归属、结转如何从两批剩余汇入第三批。算例只用整数分，并与现行 engine 函数及 schema 视图口径逐项复算；小数据集实测为 16 名考生 / 6 所学校（2 所初中 + 4 所高中）/ 11 条计划 / 34 个初始名额 / 70 条志愿，14 个有候选轮次、录取 15 人、5 笔结转合计 7 个名额，净有效 34 = 已录取 15 + 净余 19，K16（598 分）判 N-01，data_hash=c7f9ca8ce1e419cb174ec8172861012b7942a2454df856658cb07a4c202df3c9。", "本附录给出三组")
repl(221, "以 2026 年参数为例：G1=712、Δ=40、L=492。区间数 K 取 (G1−L)/Δ 向上取整，本题为 (712−492)/40=5.5，向上取整得 6，加第一档共 7 档。公式在 engine/candidate.py:validate_params / grad_bounds 中实现为 K=ceil((G1−L)/Δ)，总档数 K+1，末档下界为 L；低于 492 不参与任何批次。", "以 2026 年参数为例")
repl(226, "B 校总计划 400：一批 40、二批 200（分给三所初中甲/乙/丙 80/70/50）、三批 160。一批录取 36 人，剩 4 调出；二批三个子计划分别录取 78、70、45，剩 2、0、5，合计调出 7；二批结束后、三批开始前一次结转：来源计划调出合计 11，三批统招计划调入 11，净有效名额 160+11=171，录取 168 后净余 3。", "B 校总计划 400")
repl(228, "对账结论（净口径）：逐计划与校、批次合计均成立：一批 40−4=36=36+0；二批 200−7=193=193+0；三批 160+11−0=171=168+3；全口径 400+11−11=400=397+3；计划级 40=36+4、200=193+7、171=168+3。重复执行 engine/transfer.py:run_transfer 时因 transfer_log 主键 (run_id, from_plan_id, to_plan_id) 与 INSERT OR IGNORE 幂等，调入仍为 11，不会叠加为 22。", "对账结论：逐计划校验")
repl(229, "附录B 规则样例库（转引教学案例，非真实政策数据）", "附录B 规则样例库")
repl(230, "下列案例转引自任务书附录 B 的推演实例（本表摘 6 例），只保留与本课程规则直接相关的部分，使用 2026 年参数（G1=712、Δ=40、L=492）。截至 2026-12-21，任务书原件与案例公开出处均未随仓库入库，表 B.1 全部标注为“教学改写 / 非真实政策”，不作为本组验收数据；真实可复核的例证见第 8 章与附录 C。", "下列案例取自任务书附录 B")
repl(231, "表B.1 规则样例库（转引自任务书附录 B；教学改写 / 非真实政策，待核对）", "表B.1 规则样例库")
repl(232, "使用方式：这些案例仅用于理解规则与设计人工预期，不得作为验收依据或冒充真实录取数据；若需核对，以任务书原件或教育行政部门公开数据为准（Q2）。本组验收使用 S00 金标准、16 人小数据集与 data/case_slide.db 滑档案例，所有预期由 tests/expect/*.json 在运行前落盘。", "使用方式：在建模阶段")
repl(234, "任务书要求手工构造至少两个因志愿填报不合理导致高分考生滑档的实例，分别体现“某批次未录取”与“全部批次结束后仍未录取”；其中至少一个要体现：同一梯度内，低分考生因志愿靠前被某校录取，而高分考生因该校志愿靠后落选，且未被该批其他志愿录取。系统已把该要求落地为 F-18 / UC-15：预置 S05_ADJUST、S03_RESCUE，并在 data/experiments/ 的整库副本上执行对照实验（backend/tests/test_experiments.py）。", "任务书要求手工构造")
repl(235, "变量控制：① 规则参数、招生计划、其他考生的成绩与志愿全部固定；② 只允许修改目标考生的志愿序列；③ 两次运行使用同一数据版本的副本（实验库复制到 data/experiments/，重算实验库 data_hash，主库不动），运行号不同；④ 目标考生的成绩、同分序号、所属初中不得改；⑤ 若其他考生结果发生变化，必须逐条列出并解释，不得只挑对结论有利的记录。", "变量控制：①")
repl(237, "数据集规模与预测试一致：2 所初中、4 所高中（三批 3 所、四批 1 所）、16 名考生；实测 11 条计划、单条计划 1—6 个初始名额（不是 V1.0 转录的“每计划 1—3 人”，差异列 Q4）、34 个初始名额、70 条志愿，参数 L=600、G1=720、Δ=40（K=⌈(720−600)/40⌉=3，总档数 4）。每个实验必须留下数据表（计划、考生、资格、志愿）、人工预期 tests/expect/manual_expect_v1.json、两次运行结果与差异清单（data/experiments/report_*.json）。", "数据集规模与预测试一致")
repl(238, "验收断言：① 目标考生结果与预期一致；② 两次运行除“其他考生差异清单”所列条目外，其余记录逐条一致；③ 差异清单中每一条都能指出来源（该生退出或进入导致的名额与轮次变化）；④ 实验记录带时间戳，人工预期文件 written_at 早于运行结果；⑤ 系统实测 S05_ADJUST 受影响 11 人、S03_RESCUE 受影响 5 人，主库志愿与运行记录保持不变（docs/滑档案例.md）。", "验收断言：①")
clone_par_after(
    paras[238], paras[235],
    "C.2 15 万规模压测配置与实测：scripts/gen_bigdata.py 的参数默认值为 L=500、G1=620、Δ=40（K=⌈(620−500)/40⌉=3，总档数 4）；当前 data/zk_big.db 使用 --base-g1 650 --grad-cnt 4 重建（L=500、G1=650、Δ=40，K=4，总档数 5），规模为 150000 名考生 / 150 所高中 / 500 所初中 / 16760 条计划 / 90000 个初始名额 / 1200600 条志愿，data_hash=df0ba429a0e7a84f9b52cb08183b741d59c80a9f030473be34da9976570b376c。scripts/stress_test.py 在副本上顺序执行 5 项：预检 16.0 s、data_hash 3.25 s、完整投档 264.9 s（11054 轮、录取 90000 人、C1—C5 7/7 PASS）、compare_expect 0.05 s、rerun_check 5.65 s；均满足完整投档 ≤ 10 分钟目标（docs/压测报告.md）。",
)
clone_par_after(
    paras[238], paras[235],
    "C.3 对照实验系统落地：预置 S05_ADJUST 将 S05（715 分）的三批 B 校志愿前移至志愿 1，S05 由第四批 C 校录取转为第三批 B 校录取；B 校三批最低分 695→700（末位 S09 695 分同分序号 1 志愿 1 → S08 700 分同分序号 1 志愿 1），C 校四批最低分 685→680（末位 S19 685 分同分序号 2 志愿 1 → S20 680 分同分序号 3 志愿 1），受影响 11 人。预置 S03_RESCUE 为 S03（725 分）增加三批 B 校第二志愿，使其由全批未录（N-08）转为 B 校三批录取，受影响 5 人。实验库与报告写入 data/experiments/，主库不动；详见 docs/滑档案例.md 与 backend/tests/test_experiments.py。",
)

repl(240, "会议记录只保留能改变实现的结论。每次会议后由 M1 整理，24 小时内入库，并在群内回读确认。截至 2026-12-21，附录 D 会议记录仍为空模板（表 D.1 空白），实际互审与验收过程见 docs/四角色互审.md、docs/验收记录.md；不得编造会议内容、参会人或签字，列入 Q2 待确认。", "会议记录只保留")
repl(242, "评审签署用于确认本阶段成果已被组内与教师查看。签署不等于认可全部内容，未解决的异议应写入意见栏并转为待办。截至 2026-12-21，表 D.2 姓名、意见、日期与签字均为空白占位（Q2 待确认），不得代签。", "评审签署用于确认")

# ==================================================================== 插图替换
replace_figure(paras[103], DIAG / "01_usecase.png", 14.0)
replace_figure(paras[111], DIAG / "01_main_flow.png", 14.5)
replace_figure(paras[157], DIAG / "01_gantt.png", 16.0)

# ==================================================================== 表格：表1—表6
t1 = tables[1]
assert "有效计划数" in t1.rows[3].cells[0].text
set_cell_text(t1.rows[3].cells[0], "净有效名额（原“有效计划数”）")
set_cell_text(t1.rows[3].cells[1], "初始名额 + 调入名额 − 调出名额，结转后确定；计划级由 QuotaBook 与 v_plan_quota 维护；不是初始名额，也不是已录取人数")
set_cell_text(t1.rows[3].cells[2], "用初始名额算完成率会高估；调出名额从来源计划扣除，不再计入来源计划净有效名额")
assert "运行快照" in t1.rows[13].cells[0].text
set_cell_text(t1.rows[13].cells[0], "数据版本")
set_cell_text(t1.rows[13].cells[1], "同一（年度，版本号）下冻结的参数与数据内容；data_hash 为按版本参数与表内容计算的 SHA-256，导入/修改/实验后重算")
set_cell_text(t1.rows[13].cells[2], "运行只引用版本号与哈希，不引用“当前数据库状态”；重跑前校验 data_hash 非空且一致")
extra_t1 = [
    ("运行快照与进度", "运行开始前保存 input_run_{run_id}.db，运行中写 progress_{run_id}.json，成功后写 run_{run_id}.db 与 meta 至 data/run_snapshots/；历史回看优先读只读快照", "快照与主库是两份文件；重置运行数据前先备份整库至 data/backup/"),
    ("分批续跑", "从上一已完成运行续跑下一批（scope 2/3/4），前序须 status=2、同年同版且 max(completed_batches)=scope−1；写入新 run_id，不覆盖原运行", "续跑不是修改原运行；原运行明细由运行快照保留"),
    ("数据哈希", "sys_version.data_hash，对当前版本参数与表内容规范化计算的 SHA-256；重跑与续跑须与输入快照记录一致", "哈希不一致拒绝重跑（409 E-RUN-HASH）；P-12 仅警告普通运行"),
    ("门线（计划控制线）", "一、二批每计划门槛 = max(L, plan.ctrl_line)（未设置取 L）；三、四批门槛 = L；sys_version.ctrl_b1—b4 仅兼容保留", "不能把校线当投档前提；误用 ctrl_b1—b4 抬高门槛违反 R-PL-07"),
]
ensure_rows(t1, 1 + 13 + len(extra_t1))
for k, (a, b, c) in enumerate(extra_t1, start=14):
    set_cell_text(t1.rows[k].cells[0], a)
    set_cell_text(t1.rows[k].cells[1], b)
    set_cell_text(t1.rows[k].cells[2], c)
set_col_widths(t1, [3.2, 8.4, 4.4])

set_col_widths(tables[2], [2.6, 13.4])
set_col_widths(tables[3], [2.0, 5.6, 1.8, 6.6])

# 表3：第三批统招计划描述统一为净口径（不写“+ 转入”）
for row in tables[3].rows[1:]:
    if "三批" in row.cells[0].text and "转入" in row.cells[3].text:
        set_cell_text(row.cells[3], "总计划 − 一批 − 二批（结转后由本校一、二批净余额一次调入）")

# 统一“转入”为“调入”的口径表述（表9、10、12）
_sub = {
    "一并转入第三批": "一并调入第三批",
    "不转入第四批": "不调入第四批",
    "低估转入数": "低估调入数",
    "转入指定批次": "调入指定批次",
    "目标计划、转入数": "目标计划、调入数",
    "一次性转入本校第三批统招计划": "一次性调入本校第三批统招计划",
}
for ti in (9, 10, 12, 18):
    for row in tables[ti].rows[1:]:
        for ci, cell in enumerate(row.cells):
            txt = cell.text
            if "转入" in txt:
                for a, b in _sub.items():
                    txt = txt.replace(a, b)
                if txt != cell.text:
                    set_cell_text(cell, txt)

# C2、C4 约束句统一净口径
repl(139, "C2 每条计划录取人数不超过净有效名额；", "C2 每条计划")
repl(141, "C4 初始名额 + 调入 − 调出 = 已录取 + 净余额（计划、学校、批次三级）；", "C4 初始名额")

t4 = tables[4]
fill_table(t4, ["范围内", "范围外"], [[
    "基础数据管理：高中、初中、考生、招生计划（含二批子计划）、自主招生资格、志愿、年度参数的录入、修改、批量导入（V-01—V-08）与运行前预检（P-01—P-12）；\n"
    "投档执行：按批执行（scope_batch 1—4）、完整运行（scope=0）、分批续跑（continue_from 2/3/4 继承前序明细）、进度与余额展示、二批后三批前一次名额结转与流水；\n"
    "结果查询：考生去向与志愿轨迹（evidence=bid_log/derived）、按高中/初中/批次/计划查名单与余额、原因码 N-01—N-10 与最终原因；\n"
    "统计输出：净有效名额、录取数、完成率、未录取原因分布、学校×批次最低分/末位考生、倒挂分析、7 类 CSV/XLSX 导出；\n"
    "案例实验：预置 S05_ADJUST、S03_RESCUE 与自定义志愿调整，复制实验库重算 data_hash 并完整重跑比对；\n"
    "运行治理：年度与数据版本、data_hash、输入/运行快照与历史回看、只读锁定与运行互斥、重跑（mode=2、rerun_of）、备份后重置（POST /api/runs/reset）、可复现模拟数据生成。",
    "不做真实考试报名、身份认证与细粒度权限；操作审计（R-YX-08、F-19）未实现，仅在 sim_run.oper 记录发起人；\n"
    "不做户籍、随迁、跨区、加分、参考科目等级等政策判定；\n"
    "不做名额电脑派位、特长生测试、面试与综合成绩计算；\n"
    "不做退档、放弃录取、报到注册与补录；\n"
    "不做移动端原生应用与多租户；\n"
    "不做规则可视化配置引擎：规则以代码实现并参数化，参数限于 L、G1、Δ（K=⌈(G1−L)/Δ⌉ 自动校验）与各计划 ctrl_line；sys_version.ctrl_b1—b4 仅兼容保留，不参与门线计算。",
]], [8.0, 8.0])

t5 = tables[5]
rows5 = [
    ("A1", "计划切分取整", "向下取整；切分后校验一批 + 二批 + 三批 = 总计划；已由 catalog_service.split_plan_quota 与 precheck P-02 实现", "已关闭；catalog_service.py、docs/02 V2.0 3.3"),
    ("A2", "G1 自动生成（选做）", "按有效考生总分前 n=⌈0.1N⌉ 名生成建议线，人工确认后写入 sys_version.base_g1；POST /api/meta/suggest-g1 与 System.vue 已实现", "已关闭；R-GR-06、backend catalog_service"),
    ("A3", "二批志愿指向无子计划高中", "导入校验 V-05 给警告并保留行；投档判定 N-05；不阻断导入", "已关闭；scripts/check_data.py、engine/reason.py:judge"),
    ("A4", "同分序号随机生成（选做）", "scripts/gen_bigdata.py 按 seed 分组洗牌生成 1..m 同分序号，可重复生成", "已关闭；R-TF-02、tests/test_upgrade_engine.py"),
    ("A5", "计划控制线缺省与下限", "未设置（NULL 或 0）取 L；低于 L 在导入给警告 V-08，运行预检 P-03 阻断；门线由 effective_ctrl 统一", "已关闭；R-PL-07、engine/batch.py:effective_ctrl"),
    ("A6", "总分范围", "整数 0—810；schema ck_stu_score 与应用校验双重限制", "已关闭；sql/schema.sql、tests/test_s11_dirty_import.py"),
    ("A7", "校区分组", "不设校区字段，校名按完整文本保存，按 school_id 唯一", "已关闭；sql/schema.sql school"),
    ("A8", "部署方式", "Docker Compose（backend 8000→8001、nginx 80→8080、卷 ../data:/app/data、healthcheck）；容器复验通过 D-06", "已关闭；deploy/、docs/验收记录.md；独立第二台新机见 Q3"),
    ("A9", "计划类别", "仅 ZZ（一批）、MB（二批）、TK（三/四批）；schema ck_plan_cat 与 ck_plan_map 强制", "已关闭；sql/schema.sql plan"),
    ("A10", "第三/四批接收方式", "由 school.recv_batch（3 或 4）唯一决定；schema ck_school_batch 与 precheck P-04 阻断", "已关闭；sql/schema.sql school、engine/precheck.py"),
    ("Q1", "成员姓名、学号、实际人数与贡献签字", "表 28 保留 M1—M4 角色与贡献基线；姓名、学号、人数与签字待 M1 汇总，不编造", "待确认；docs/四角色互审.md、6.1 表 28"),
    ("Q2", "任务书原件、附录 B 公开来源、附录 D 会议与签署", "任务书原件与六个案例来源未入库；附录 B 标“教学改写 / 非真实政策”；附录 D 会议与签署为空模板", "待确认；附录 B、附录 D、docs/验收记录.md"),
    ("Q3", "独立第二台新机换机复现、演示脚本与个人工作说明", "Docker 容器复验已有记录（D-06）；第二台新机复现、演示脚本与个人说明未见交付记录", "待确认；docs/验收记录.md、7.1 表 34"),
    ("Q4", "小数据集计划名额与任务书字面差异", "实测单计划 1—6 个初始名额；V1.0 转录任务书为“每计划 1—3 人”，任务书原件未入库，以已交付 02 V2.0 与 manual_expect_v1 为准待核对", "待确认；tests/expect/manual_expect_v1.json、附录 C"),
]
fill_table(t5, ["编号", "事项", "结论 / 当前处理", "状态与实现落点"], rows5, [1.0, 4.2, 7.8, 3.0])

t6 = tables[6]
rows6 = [
    ("需求与计划", "范围说明、用例、规则清单、成员分工、阶段进度与主要风险", "本文档 V2.0 第 1—8 章与附录 A—E；原 V1.0 保留；72 条规则落点并入表 7—表 15 第 5 列；无独立追溯矩阵 XLSX（D-02 未实现）", "已实现（W1，2026-12-08 V1.0 / 2026-12-21 V2.0）"),
    ("建模与预测试", "ER 图、数据库设计、核心流程或伪代码、小数据输入与人工预期", "docs/02_建模与预测试阶段说明书_V2.0.docx；sql/schema.sql；tests/expect/manual_expect_v1.json；docs/03_交接说明.md", "已实现（W2—W3）"),
    ("实现与集成", "可运行系统、规则模块、数据导入生成、查询统计及 Git 协作记录", "engine/、backend/app/、frontend/src/、scripts/；docs/04_系统实现与集成说明书.md；docs/阶段三变更说明.md；docs/验收记录.md；Git 提交历史", "已实现（W4—W5；Git tag 尚未打，见 6.3 表 31）"),
    ("测试与交付", "预期与实际对照、边界及异常测试、部署说明、演示与个人工作说明", "tests/、backend/tests/、tests_qa/、tests/expect/；scripts/compare_expect.py、rerun_check.py、qc_all.py；deploy/ 与 README.md；docs/压测报告.md、docs/滑档案例.md、docs/四角色互审.md；演示脚本与个人说明待确认（Q3）", "已实现；演示脚本/个人说明与第二台新机复现待确认（Q3）"),
]
fill_table(t6, ["阶段", "应完成的工作与检查材料（任务书）", "本组对应产出（2026-12-21 仓库实际）", "状态与时间"], rows6, [1.7, 4.3, 7.2, 2.8])

# ==================================================================== 表格：表7—表15 规则清单
rule_override = {
    "R-PL-07": "计划控制线（门线）：一批、二批计划可单独设置 ctrl_line；未设置（NULL 或 0）时取 L，低于 L 不得作为门槛；三、四批不设校线，以 L 为门槛。门线在投档前由 engine.batch.effective_ctrl 计算：一、二批 max(L, plan.ctrl_line)，三、四批 L。sys_version.ctrl_b1—b4 仅兼容保留，不参与门线。",
    "R-PL-08": "净有效名额 = 初始名额 + 调入名额 − 调出名额；调入只发生在二批结束后的一次校级结转，调出从来源计划扣除；不得由录取结果反写初始名额。计划级由 QuotaBook 与 v_plan_quota 维护。",
    "R-PL-10": "计划停用（可选）：停用的计划不参与投档但保留在快照中；停用须记录操作人与时间，不得物理删除。现行实现：停用/启用保护与历史引用校验已实现（已有历史运行引用的计划只能停用），操作人/时间留痕未实现。",
    "R-GR-06": "G1 生成（选做）：按全体有效考生总分降序取前 n=⌈0.1N⌉ 名，G1 取第 n 名分数；第 n 与第 n+1 名同分时取该分数并纳入同分者；须声明取整与边界处理。现行实现：POST /api/meta/suggest-g1 计算建议线，人工确认后写入 sys_version.base_g1，投档时不动态计算。",
    "R-TD-01": "批次串行：严格按 1→2→3→4 执行，前一批未结束不得开始下一批；进入投档前一次性装载计划余额账本（QuotaBook，按初始名额；分批续跑按前序明细重建），批内只在该账本扣减或调增，批末随明细落库。",
    "R-TD-02": "批次内循环：第二至四批 for 梯度（g=1..K+1，高→低）→ for 志愿序号（1→上限）→ for 该批计划（plan_id 升序）→ 对候选按（总分降序，同分序号升序，考生编号升序）录取至满额；第一批不进入梯度循环，按计划逐校以考核排名升序单循环试投。",
    "R-TD-03": "合格判定：同时满足 ①未录取 ②总分 ≥ L 且 ≥ 计划门线（一、二批 max(L, ctrl_line)，三、四批 L） ③志愿 k 指向该计划所在高中（二批按所属初中解析子计划） ④余额 > 0（入轮前余额已为 0 整轮记 N-07；轮内用尽后续记 N-08） ⑤二批时属于该子计划对应初中。",
    "R-TD-04": "二批计划解析：志愿只记目标高中，投档时按（高中，考生所属初中）解析唯一子计划；无对应子计划则记无效志愿并判 N-05（二批志愿高中在本初中无子计划）。",
    "R-TD-08": "轮次内顺序无关：同一梯度、同一志愿序号下，各计划候选集合互不相交（一名考生在同一批次同一志愿序号只对应一所高中/一个计划；二批按高中+初中唯一键保证唯一）；计划按 plan_id 升序处理，遍历顺序不影响结果；P-02/P-04 阻断多计划异常，不设“命中多个计划”异常分支。",
    "R-TD-12": "批内轨迹完整：bid_log 只记决策点（ADMIT、REJECT、TRANS）；计划已满或志愿靠后的落选在引擎中记 REJECT 与 N-07/N-08；对无日志的志愿，轨迹查询从录取结果与计划满额轮次推导原因，并标 evidence=derived、quota_before/after 为空。",
    "R-JZ-01": "结转时点：第一批与第二批全部结束后执行一次（scope∈{0,2,3} 的二批结束、三批开始前），第三批投档前完成；第四批不触发。",
    "R-JZ-05": "幂等：同一运行内重复结转不得重复加名额，幂等键为（运行号，来源计划，目标计划），以 INSERT OR IGNORE 落地；重跑须新建运行（mode=2、rerun_of=原运行）并清空本次明细后重算；重置运行数据走 POST /api/runs/reset（先备份整库到 data/backup/ 再清空四表与快照），status=4 为保留值，不用于重置。",
    "R-JZ-06": "守恒断言：初始 + 调入 − 调出 = 已录取 + 剩余（净口径）；计划级调出记在来源计划、调入记在目标计划；学校级与批次级净调出 = 0（学校调入合计 = 调出合计）；按计划、学校、批次三级由 C4 各断言一次。",
    "R-TJ-06": "完成率：已录取人数 ÷ 净有效名额（初始 + 调入 − 调出；分母为 0 时返回空值），未完成计划单列净余额，不得用初始名额或毛有效名额作分母。",
    "R-TJ-08": "未录取原因分布：按原因码统计人数与占比，可下钻到考生清单；原因码为 N-01—N-10；导出批量提供 summary、details、plans、students、reasons、score_distribution、inversion 七类，不提供单考生轨迹导出。",
    "R-YX-01": "预检清单（12 项）：阻塞级 P-01 数据版本与参数合法、P-02 计划切分自洽、P-03 控制线不低于 L、P-04 统招接收批次与计划关系合法、P-05 志愿序号连续、P-06 同分序号唯一、P-07 自招排名唯一、P-08 计划余额未被占用、P-09 无并行运行；警告级 P-10 计划不为零宽、P-11 考生初中有对应子计划、P-12 数据哈希一致。阻塞项命中即置运行 status=3，不写明细。",
    "R-YX-02": "运行粒度：支持完整运行（scope_batch=0）、单批执行（1—4）与分批续跑（scope=2/3/4 且前序 status=2、同年度同版本、max(prev_batches)=scope−1）；每次运行生成唯一 run_id 并记录 scope_batch、param_json（含 completed_batches）、mode（1 普通/2 重跑）与 rerun_of；续跑写入新运行号，不覆盖前序运行。",
    "R-YX-03": "快照：每次运行开始前保存与 run_id 绑定的输入快照 input_run_{run_id}.db（含元数据）；运行中写 progress_{run_id}.json；成功后写完整运行快照 run_{run_id}.db 与 meta 到 data/run_snapshots/；历史回看优先读只读快照。",
    "R-YX-04": "输入冻结：已完成运行的输入不得静默修改；修改须新建数据版本并重算 data_hash，旧运行只读可查；运行中或版本被占用时写操作返回 409 E-CONFLICT，P-09 复核无并行运行。",
    "R-YX-05": "结果可复现：同数据版本、同参数、同 data_hash 重跑，录取集合、顺序、余额与统计逐条一致；重跑前校验 data_hash 非空且一致，否则 409 E-RUN-HASH；禁止依赖无排序查询。",
    "R-YX-06": "运行互斥与回滚：同一版本不得并行两次运行（预检 P-09 与 409 E-CONFLICT）；预检阻塞置 status=3 且不写明细；C1—C5 断言失败时删除本次 run_id 的 admission、bid_log、transfer_log 并置 status=3，remark 记录“断言失败：…（已回滚本次运行的明细）”；已提交的前序运行不受影响。",
    "R-YX-08": "操作审计（可选，未实现）：记录关键操作人、时间、对象与结果；当前无独立审计表或日志，仅 sim_run.oper 记录发起人，F-19 未实现。",
    "R-JY-01": "阻断级错误：导入校验 V-01 高中缺接收批次/初中带批次、V-02 同分序号在同分内重复、V-03 考生所属初中不存在或非 J 类、V-04 志愿序号不连续或超上限、V-06 计划切分之和不等于总计划、V-07 一批计划落在无自招资格高中；运行预检阻塞级 P-01—P-09；任一未清零拒绝入库或阻断运行。",
    "R-JY-02": "警告级问题：导入校验 V-05 二批志愿指向高中无对应初中子计划、V-08 计划控制线低于 L（仅警告）；运行预检警告级 P-10 计划不为零宽、P-11 考生初中有对应子计划、P-12 数据哈希一致；警告不阻断导入，但 V-08 在运行预检中由 P-03 升级为阻塞。",
    "R-JY-03": "导入规范：固定列模板、UTF-8 编码、必填项校验、重复导入策略（拒绝/覆盖/新建版本）、错误定位到行与字段。现行实现：import_service 按 CSV 模板解析，阻断错误整批回滚（tests/test_s11_dirty_import.py::test_s11_mixed_dirty_batch_rolls_back_all）。",
    "R-JY-04": "校验报告：输出错误清单（级别、对象、字段、原因、建议），阻断级未清零不得入库/运行；预检报告将摘要写入 sim_run.remark，明细在运行详情与 /api/precheck 展示。",
}

ev = {
    # 表7 计划与名额
    "R-PL-01": "schema ck_school_batch（高中 recv_batch∈{3,4}、初中 NULL）、ck_school_zz；precheck P-04；tests/test_smallset_engine.py::test_smallset_constraints；已实现",
    "R-PL-02": "catalog_service.split_plan_quota；precheck P-02；tests/test_upgrade_engine.py::test_gen_bigdata_7_bands_and_plan_constraints；已实现",
    "R-PL-03": "catalog_service.split_plan_quota 向下取整；schema ck_plan_quota；precheck P-02；tests/test_smallset_engine.py；已实现（A1 已关闭）",
    "R-PL-04": "schema ck_plan_map（TK 仅 3/4 批）与 ck_school_batch；precheck P-04；tests/test_smallset_engine.py::test_smallset_constraints；已实现",
    "R-PL-05": "plan.junior_key 生成列 + ck_plan_mb + uk_plan；precheck P-02；tests/test_scenarios.py::test_s07_quota_isolation；已实现",
    "R-PL-06": "schema uk_plan(year, ver, school_id, batch, category, junior_key)，junior_key=IFNULL(junior_id,'-') STORED；tests/test_smallset_engine.py；已实现",
    "R-PL-07": "差异：设计（一二批计划控制线≥L、三四批不设校线）→ 实现（门线统一由 engine/batch.py:effective_ctrl 计算：一/二批 max(L, plan.ctrl_line)、三/四批 L；ctrl_b1—b4 仅兼容保留，不参与门线；precheck P-03 校验版本 ctrl_b1—b4 与每 plan ctrl_line 均不低于 L）→ 依据（阶段三变更说明第 9 节、D-05、docs/04；engine/batch.py:effective_ctrl；tests/test_upgrade_engine.py::test_ctrl_b_fields_do_not_raise_plan_threshold、test_precheck_reason_rerun.py::test_precheck_blocks_when_ctrl_below_L、test_zz_plan_ctrl_line_blocks_under_threshold）；已实现",
    "R-PL-08": "差异：设计（原按毛有效名额计算）→ 实现（净有效名额=初始+调入−调出；QuotaBook 与 v_plan_quota 维护；调出从来源计划扣减）→ 依据（阶段三变更说明第 11—12 节、docs/04；schema v_plan_quota；engine/quota.py；tests/test_audit_fixes.py::test_overview_transfer_net_quota_conserved）；已实现",
    "R-PL-09": "schema ck_v_batch、ck_v_no（1—6）与 PRIMARY KEY(student_id,batch,vol_no)；批次上限 1/3/6/6 由导入校验 V-04 与 precheck P-05 执行；tests/test_s11_dirty_import.py；已实现",
    "R-PL-10": "差异：设计（停用不参与投档、保留快照、记录操作人与时间）→ 实现（停用/启用保护与历史引用校验已实现：已有历史运行引用的计划只能停用；可选操作人/时间留痕未实现）→ 依据（阶段三变更说明第 9 节、docs/04；backend catalog_service disable 校验；backend/tests/test_audit_fixes.py::test_disable_plan_draft_precheck_and_engine_exclusion、test_referenced_plan_can_only_be_disabled）；主体已实现，可选留痕未实现",
    # 表8 控制线与梯度
    "R-GR-01": "schema ck_ver_line、ck_ver_grad；engine/candidate.py:validate_params；precheck P-01；tests/test_upgrade_engine.py::test_validate_params_and_grad_bounds_7_bands；已实现",
    "R-GR-02": "差异：设计（K 取 ceil((G1−L)/Δ)，末档下界 L）→ 实现（K=ceil((G1−L)/Δ) 参数化，总档数 K+1，非固定 4 档；grad_bounds 最后一档 [L, ...)）→ 依据（engine/candidate.py:load_params/validate_params/grad_bounds；precheck P-01；tests/test_upgrade_engine.py::test_validate_params_and_grad_bounds_7_bands、test_gen_bigdata_5_bands_and_invalid_params）；已实现",
    "R-GR-03": "engine/candidate.py:grad_of；tests/test_scenarios.py::test_s04_boundary_scores；已实现",
    "R-GR-04": "engine/candidate.py:grad_of / SQL_ROUND 过滤 score≥L；tests/test_scenarios.py::test_s04_boundary_scores；已实现",
    "R-GR-05": "engine/batch.py:effective_ctrl；tests/test_upgrade_engine.py::test_ctrl_b_fields_do_not_raise_plan_threshold；已实现",
    "R-GR-06": "差异：设计（选做）→ 实现（已实现：按前 10% 有效考生计算建议线，人工确认写入 base_g1）→ 依据（R-GR-06；backend catalog_service、POST /api/meta/suggest-g1、frontend System.vue）；已实现（选做）",
    "R-GR-07": "engine/batch.py:run_batches 循环顺序；tests/test_scenarios.py::test_s01_grad_before_volunteer、test_s02_volunteer_before_score；已实现",
    "R-GR-08": "tests/test_upgrade_engine.py::test_validate_params_and_grad_bounds_7_bands；precheck P-01；schema ck_ver_line；已实现",
    # 表9 自主招生
    "R-ZZ-01": "schema ck_plan_map；precheck P-04；tests/test_smallset_engine.py::test_smallset_constraints；已实现",
    "R-ZZ-02": "schema zz_qualification（PK(student_id, school_id)、qual_status）；engine/batch.py:ZZ_SQL；tests/test_smallset_engine.py；已实现",
    "R-ZZ-03": "schema volunteer（batch=1 上限 1，P-05 校验）；engine/batch.py:ZZ_SQL；已实现",
    "R-ZZ-04": "engine/batch.py:ZZ_SQL floor_line = effective_ctrl(1, ctrl_line, L)；precheck P-03；tests/test_precheck_reason_rerun.py::test_zz_plan_ctrl_line_blocks_under_threshold；已实现",
    "R-ZZ-05": "schema uk_zz_rank(school_id, rank_no)；precheck P-07；engine/batch.py:ZZ_SQL ORDER BY rank_no ASC；tests/test_smallset_engine.py；已实现",
    "R-ZZ-06": "engine/candidate.py:SQL_ROUND 排除 admission 已录考生；schema admission PK(run_id, student_id)；tests/test_smallset_engine.py、tests/test_s00_gold.py；已实现",
    "R-ZZ-07": "engine/transfer.py:run_transfer（来源含 batch=1 剩余）；manual_expect_v1.json；已实现",
    # 表10 第二至四批投档
    "R-TD-01": "差异：设计（每批开始前冻结该批计划余额）→ 实现（进入投档前一次装载 QuotaBook；续跑从继承明细重建；批内内存扣减、批末落库）→ 依据（阶段三变更说明第 10—12 节、docs/04；engine/batch.py:execute/continue_run；tests/test_upgrade_engine.py::test_small_engine_quota_before_logs_continuous）；已实现",
    "R-TD-02": "差异：设计（二至四批三重循环）→ 实现（二至四批 梯度→志愿→计划三重循环；第一批按计划单循环，按 rank_no 升序）→ 依据（阶段三变更说明第 10 节、docs/04；engine/batch.py:_run_scope_loop/run_batches；tests/test_scenarios.py::test_s01、test_s02）；已实现",
    "R-TD-03": "engine/batch.py:effective_ctrl/run_batches；engine/candidate.py:fetch_round_candidates；tests/test_scenarios.py::test_s04_boundary_scores；已实现",
    "R-TD-04": "engine/candidate.py:fetch_round_candidates 以 (school, junior) 映射；schema junior_key/uk_plan；engine/reason.py:judge 判 N-05；tests/test_scenarios.py::test_s07_quota_isolation；已实现",
    "R-TD-05": "engine/candidate.py:fetch_round_candidates 按子计划独立取候选；engine/transfer.py 逐来源计划结转；tests/test_scenarios.py::test_s07_quota_isolation；已实现",
    "R-TD-06": "engine/quota.py:QuotaBook.take；engine/batch.py:_admit/_log；tests/test_s00_gold.py::test_s00_gold、test_scenarios.py::test_s02；已实现",
    "R-TD-07": "engine/candidate.py:SQL_ROUND 单条集合查询；engine/batch.py:run_batches；tests/test_scenarios.py::test_s01、test_s02；已实现",
    "R-TD-08": "差异：设计（命中多个计划时按计划编号升序并记异常）→ 实现（P-02/P-04 阻断冲突，uk_plan 与二批 (school, junior) 唯一保证候选互不相交；计划按 plan_id 升序处理，不设多计划异常分支）→ 依据（阶段三变更说明第 10 节；sql/schema.sql uk_plan；engine/candidate.py:fetch_round_candidates；tests/test_upgrade_engine.py::test_round_candidates_match_per_plan_queries）；已实现",
    "R-TD-09": "engine/candidate.py:SQL_ROUND 排除已录；schema admission PK(run_id, student_id)；tests/test_check_negative.py；已实现",
    "R-TD-10": "engine/reason.py:judge/judge_many；tests/test_precheck_reason_rerun.py::test_reason_codes_cover_the_table；已实现",
    "R-TD-11": "engine/transfer.py:run_transfer 仅来源 batch 1/2、目标 batch 3；tests/test_smallset_engine.py::test_transfer_never_touches_batch4_school；已实现",
    "R-TD-12": "差异：设计（每个志愿都记日志）→ 实现（bid_log 只记决策点 ADMIT/REJECT/TRANS；无日志志愿由 _derive_reason 推导并标 evidence=derived、quota 为 null）→ 依据（阶段三变更说明第 13 节、docs/04；engine/batch.py:_log；engine/reason.py；backend query_service.student_track；backend/tests/test_queries.py::test_track_unadmitted_reason_is_derived、test_track_admitted_then_exited）；已实现",
    # 表11 同分序号
    "R-TF-01": "schema uk_stu_tie(year, ver, total_score, tie_no)、ck_stu_tie；precheck P-06；import 校验 V-02；tests/test_s11_dirty_import.py；已实现",
    "R-TF-02": "scripts/gen_bigdata.py 按 seed 分组洗牌生成；tests/test_upgrade_engine.py::test_gen_bigdata_7_bands_and_plan_constraints；已实现（选做）",
    "R-TF-03": "schema student.tie_no NOT NULL；import 校验 V-02 / P-06；tests/test_s11_dirty_import.py::test_s11_duplicate_tie_no_blocked；已实现",
    "R-TF-04": "engine/candidate.py:SQL_ROUND ORDER BY total_score DESC, tie_no ASC, student_id ASC；tests/test_scenarios.py::test_s03_same_score_tie_breaker；已实现",
    "R-TF-05": "schema v_result_summary 的 min_score_tie_no 与 last_tie_no / last_student_tie_no 分列；backend stats_repo.plan_stat 同口径；backend/tests/test_audit_fixes.py::test_min_score_tie_and_last_student_consistency；已实现",
    # 表12 名额结转
    "R-JZ-01": "engine/batch.py:_run_scope_loop 在 scope∈{0,2,3} 二批后三批前调用 run_transfer；tests/test_precheck_reason_rerun.py::test_continue_run_four_steps_equals_full_run；已实现",
    "R-JZ-02": "engine/transfer.py:run_transfer 按 school 收集 batch 1/2 来源且 book.remain>0 的计划；tests/test_smallset_engine.py::test_transfer_group_order_and_repeated_execution；已实现",
    "R-JZ-03": "engine/transfer.py:run_transfer 只取 batch=3 启用 TK 计划为目标；tests/test_smallset_engine.py::test_transfer_never_touches_batch4_school；已实现",
    "R-JZ-04": "schema transfer_log（run_id, from_plan_id, to_plan_id, school_id, from_remain, amount, seq_no, created_at）；engine/transfer.py；tests/test_smallset_engine.py；已实现",
    "R-JZ-05": "差异：设计（幂等键+重跑新建运行号或安全重置）→ 实现（INSERT OR IGNORE 幂等；重跑 mode=2/rerun_of 原运行；重置 POST /api/runs/reset 先备份至 data/backup/ 再清空四表与快照；status=4 保留不用于重置）→ 依据（阶段三变更说明第 9、12 节、D-05；schema transfer_log PRIMARY KEY；engine/batch.py:rerun；backend/app/services/run_service.py:reset；tests/test_smallset_engine.py::test_transfer_group_order_and_repeated_execution）；已实现",
    "R-JZ-06": "差异：设计（计划级转出为 0）→ 实现（计划级允许转出，净有效=初始+调入−调出；学校级与批次级净转出=0；计划/学校/批次三级 C4）→ 依据（阶段三变更说明第 11—12 节、docs/04；engine/check.py C4-plan/C4-school/C4-batch；tests/test_check_negative.py::test_baseline_all_pass、test_each_assertion_has_teeth）；已实现",
    "R-JZ-07": "engine/transfer.py 仅向 batch=3 目标写入；engine/batch.py 四批不触发结转；tests/test_smallset_engine.py::test_transfer_never_touches_batch4_school；已实现",
    # 表13 统计与结果口径
    "R-TJ-01": "schema v_result_summary min_score；backend repositories/stats.py；tests/test_audit_fixes.py::test_min_score_tie_and_last_student_consistency；已实现",
    "R-TJ-02": "schema v_result_summary last_student/last_score/last_vol_no/last_tie_no（按 ADMIT 最大 log_id）；backend stats_repo.plan_stat；tests/test_audit_fixes.py::test_min_score_tie_and_last_student_consistency；已实现",
    "R-TJ-03": "schema v_result_summary 分列 min_score 与 last_*；backend stats_repo；tests/test_s00_gold.py；已实现",
    "R-TJ-04": "schema v_result_summary COALESCE(...,'无')；backend/tests/test_audit_fixes.py::test_four_level_empty_groups_all_show_no；已实现",
    "R-TJ-05": "backend stats_service / /api/stats/overview、levels、plans；frontend Stats.vue；已实现（学校×批次、批次×类别、计划级分开）",
    "R-TJ-06": "差异：设计（原以毛有效名额作分母）→ 实现（净有效名额=初始+调入−调出；v_plan_quota.rate=ROUND(admitted/NULLIF(eff,0),4)）→ 依据（阶段三变更说明第 12 节；schema v_plan_quota；tests/test_audit_fixes.py::test_overview_transfer_net_quota_conserved）；已实现",
    "R-TJ-07": "backend stats_service 分数分布 /api/stats/score-distribution；frontend Stats.vue；tests_qa；已实现",
    "R-TJ-08": "backend stats_service 原因分布 /api/stats/reasons 与下钻 /api/stats/reasons/{code}/students；exports_service 7 类导出（无单考生轨迹导出）；tests_qa；已实现",
    "R-TJ-09": "backend exports_service 首行写运行号/参数/data_hash；tests/test_audit_fixes.py::test_all_exports_meta_line_has_real_hash_and_matches_xlsx；已实现",
    "R-TJ-10": "backend stats_service /api/stats/inversion；schema v_result_summary + plan 级；frontend Stats.vue；已实现",
    # 表14 运行治理
    "R-YX-01": "差异：设计（笼统预检清单）→ 实现（P-01—P-12 共 12 项，P-01—P-09 阻塞、P-10—P-12 警告；阻塞置 status=3 不写明细）→ 依据（阶段三变更说明第 9—10 节；engine/precheck.py；tests/test_precheck_reason_rerun.py::test_precheck_baseline_all_pass、test_precheck_blocks_when_ctrl_below_L、test_precheck_p08_sees_existing_admissions）；已实现",
    "R-YX-02": "差异：设计（单批/多批/完整）→ 实现（scope 0—4；续跑 scope 2/3/4，前序 status=2、同版本、max(prev_batches)=scope−1；param_json 记 continue_from/completed_batches；新 run_id）→ 依据（阶段三变更说明第 9—13 节、docs/04；schema sim_run.scope_batch/param_json/mode/rerun_of；engine/batch.py:continue_run；tests/test_precheck_reason_rerun.py::test_continue_run_four_steps_equals_full_run）；已实现",
    "R-YX-03": "backend/app/services/snapshot_store.py（input_run_{run_id}.db、progress_{run_id}.json、run_{run_id}.db、meta）；backend/tests/test_audit_fixes.py::test_input_snapshot_bound_to_run_and_failure_aborts；已实现",
    "R-YX-04": "engine/precheck.py P-09；backend core/lock.py 与 409 E-CONFLICT；backend/tests/test_data_switch.py::test_use_blocks_when_run_running；已实现",
    "R-YX-05": "engine/batch.py:rerun（mode=2、rerun_of、data_hash 校验）；scripts/rerun_check.py；tests/test_rerun_deterministic.py；已实现",
    "R-YX-06": "差异：设计（失败整体回滚或标记失败）→ 实现（预检阻塞置 3 不写明细；断言失败 DELETE 本次 run_id 三表并置 3；服务层互斥返回 409）→ 依据（阶段三变更说明第 9 节；engine/batch.py:execute；engine/check.py:verify；backend/tests/test_audit_fixes.py::test_rerun_failure_rolls_back_and_preserves_old；tests/test_check_negative.py）；已实现",
    "R-YX-07": "scripts/gen_bigdata.py（seed、规模、分数与志愿分布、参数）；README/压测报告记录 data_hash；tests/test_upgrade_engine.py::test_gen_bigdata_7_bands_and_plan_constraints；已实现",
    "R-YX-08": "未实现（可选，F-19）：无审计表与操作日志；仅 sim_run.oper 记录发起人；README 未实现可选项；不得将 oper 当作完整审计",
    # 表15 数据导入与校验
    "R-JY-01": "差异：设计（笼统阻断项）→ 实现（导入 V-01、V-02、V-03、V-04、V-06、V-07 阻塞并整批回滚；运行预检 P-01—P-09 阻塞）→ 依据（阶段三变更说明第 9 节；scripts/check_data.py；backend/app/services/import_service.py；tests/test_s11_dirty_import.py；tests/test_precheck_reason_rerun.py）；已实现",
    "R-JY-02": "差异：设计（警告级问题清单）→ 实现（导入 V-05、V-08 警告；运行预检 P-10—P-12 警告；V-08 在运行预检由 P-03 升级阻塞）→ 依据（scripts/check_data.py；engine/precheck.py；tests/test_precheck_reason_rerun.py::test_precheck_10_warns、test_precheck_blocks_when_ctrl_below_L）；已实现",
    "R-JY-03": "backend app/services/import_service.py；backend/tests/test_imports.py；tests/test_s11_dirty_import.py::test_s11_cli_rejects_dirty_and_accepts_clean；已实现",
    "R-JY-04": "import_service 错误报告；engine/precheck.py:remark；/api/precheck；tests/test_s11_dirty_import.py；已实现",
    "R-JY-05": "scripts/gen_bigdata.py 生成虚构数据；README；无真实个人信息入库；已实现",
}

expected_ids = []
for prefix, n in (("PL", 10), ("GR", 8), ("ZZ", 7), ("TD", 12), ("TF", 5),
                  ("JZ", 7), ("TJ", 10), ("YX", 8), ("JY", 5)):
    expected_ids += [f"R-{prefix}-{i:02d}" for i in range(1, n + 1)]
assert set(ev) == set(expected_ids), ("证据字典键不符", set(expected_ids) - set(ev), set(ev) - set(expected_ids))
assert set(rule_override) <= set(expected_ids)

seen = []
for ti in range(7, 16):
    table = tables[ti]
    ensure_cols(table, 5)
    set_cell_text(table.rows[0].cells[4], "系统落点（实现与测试证据）")
    for row in table.rows[1:]:
        rid = row.cells[0].text.strip().replace(" ", "")
        assert rid in ev, f"未找到规则 {rid!r}"
        seen.append(rid)
        if rid in rule_override:
            set_cell_text(row.cells[1], rule_override[rid])
        set_cell_text(row.cells[4], ev[rid])
    set_col_widths(table, [1.25, 6.2, 2.0, 3.15, 3.4])
assert set(seen) == set(expected_ids) and len(seen) == 72, (len(seen), set(expected_ids) ^ set(seen))

diff_text = (
    "规则基线到现行实现的差异处理：以下条目均按“设计（规则条文）→ 实现变更 → 依据”记录于表 7—表 15 第 5 列与附录 E，规则编号不改、条文本意不变的以规则基线 + 阶段三变更说明第 9—13 节现行口径为准："
    "① 门线：R-PL-07 规定一、二批计划控制线 ≥ L、三、四批以 L 为门槛；实现统一由 engine.batch.effective_ctrl 计算 max(L, plan.ctrl_line) / L，sys_version.ctrl_b1—b4 仅兼容保留（阶段三变更说明第 9 节、D-05、tests/test_upgrade_engine.py::test_ctrl_b_fields_do_not_raise_plan_threshold）。"
    "② 净口径：R-PL-08、R-JZ-06、R-TJ-06 由毛口径改为“净有效名额=初始+调入−调出=已录取+净余额”，计划级允许转出、学校/批次净转出为 0（C4 三级断言，engine/check.py）。"
    "③ 续跑与运行粒度：R-YX-02 由单批/连续多批细化为 scope_batch 0—4 + continue_from（新 run_id，前序 status=2 且 max(completed_batches)=scope−1；engine/batch.py:continue_run、UC-17）。"
    "④ 重置与状态：R-JZ-05 的“安全重置”落地为 POST /api/runs/reset（先备份至 data/backup/ 再清空 transfer_log、bid_log、admission、sim_run 与快照），状态只写 0—3，4 为保留值（D-05）；重跑为新建 mode=2、rerun_of 的运行（engine/batch.py:rerun，test_rerun_deterministic.py）。"
    "⑤ 预检与回滚：R-YX-01 细化为 P-01—P-12（P-01—P-09 阻塞、P-10—P-12 警告）；R-YX-06 预检阻塞置 status=3 且不写明细，C1—C5 断言失败删除本次 run_id 三表并置 3（engine/batch.py:execute、engine/check.py）。"
    "⑥ 日志边界：R-TD-12 的“批内轨迹完整”落地为 bid_log 只记决策点 ADMIT/REJECT/TRANS；无日志志愿由 query_service._derive_reason 推导并标 evidence=derived、quota 为 null（阶段三变更说明第 13 节、backend/tests/test_queries.py）。"
    "⑦ 待确认与未实现：R-PL-10 可选操作人/时间留痕未实现（主体停用保护已实现）；R-YX-08 操作审计未实现（F-19 可选）；R-TD-08 不再设“多计划命中”异常分支，改由 P-02/P-04 与 uk_plan 阻断。"
)
clone_par_after_tbl(tables[15], paras[68], diff_text)

# ==================================================================== 表格：表16 用例清单
t16 = tables[16]
assert len(t16.rows) == 17 and "UC-16" in t16.rows[-1].cells[0].text
ensure_rows(t16, 19)
uc17 = ["UC-17", "分批续跑", "投档操作员", "P1", "F-09、F-17", "R-YX-02、R-YX-03、R-YX-06、R-JZ-03"]
uc18 = ["UC-18", "重置运行数据与快照备份", "投档操作员", "P1", "F-17", "R-YX-03、R-YX-04、R-JZ-05"]
for j, v in enumerate(uc17):
    set_cell_text(t16.rows[17].cells[j], v)
for j, v in enumerate(uc18):
    set_cell_text(t16.rows[18].cells[j], v)
set_col_widths(t16, [1.4, 4.6, 2.8, 1.6, 1.8, 3.8])

# ==================================================================== 表格：表17—表20 关键用例
uc_labels = ["项目", "用例名称", "参与者", "目标", "前置条件", "触发", "主流程", "分支与异常", "后置条件", "验收断言", "关联规则"]
assert [r.cells[0].text.strip() for r in tables[17].rows] == uc_labels

uc17_rows = {
    "项目": "UC-09",
    "用例名称": "执行批次投档",
    "参与者": "投档操作员",
    "目标": "按 scope_batch 0—4 执行指定批次或完整四批，产出录取、投档日志与结转流水，并通过 C1—C5 断言。",
    "前置条件": "年度版本存在且 status=1；同版本无其他运行中运行；预检无阻塞项；如为续跑，前序运行 status=2、同年同版且 max(prev_batches)=scope−1（由 UC-17 处理）。",
    "触发": "投档操作员在投档控制台选择版本与范围（0 完整 / 1—4 单批），填写操作人后发起运行（POST /api/runs）。",
    "主流程": "1 服务置 sim_run status=1 并保存 input_run_{run_id}.db 输入快照；engine.execute 执行预检 P-01—P-12，警告 P-10—P-12 仅记录。\n"
    "2 装载参数 load_params（L、G1、STEP、K=⌈(G1−L)/Δ⌉、CTRL）与启用计划（学校/计划/二批初中均启用），建立 QuotaBook 初始余额账本。\n"
    "3 scope∈{0,1} 执行第一批：按 plan_id 升序逐个计划，ZZ_SQL 取资格有效、总分 ≥ max(L, plan.ctrl_line)、志愿 1 指向该校的考生按 rank_no 升序试投；成功写 admission 与 ADMIT、seq_no+1，余额用尽后余下候选写 REJECT / N-08。\n"
    "4 scope∈{0,2} 执行第二批：三重循环（梯度 g=1..K+1 → 志愿 k=1..3 → 计划 plan_id 升序）；fetch_round_candidates 用单条 SQL_ROUND 取全批候选，二批按 (school, junior) 解析唯一启用子计划，门线 max(L, plan.ctrl_line)，排序 total_score DESC、tie_no ASC、student_id ASC；入轮前余额 ≤ 0 的整组写 REJECT / N-07 且不计轮次；否则 rounds+1 逐人 take，失败记 N-08，成功写 admission 与 ADMIT。\n"
    "5 scope∈{0,2,3} 在第二批结束、第三批开始前调用 run_transfer 一次（UC-10）；重复执行受 transfer_log 主键幂等保护。\n"
    "6 scope∈{0,3} 执行第三批、scope∈{0,4} 执行第四批：三重循环（梯度 1..K+1 → 志愿 1..6 → 计划），门线 L，排序与判定同第二批；第三、四批余缺不互转。\n"
    "7 engine/check.py:verify 执行 C1—C5 共 7 条断言；全部通过后 status=2、remark=预检摘要，服务端落盘 run_{run_id}.db 与 meta。",
    "分支与异常": "A 预检存在阻塞项：status=3、remark=precheck.remark，不写任何明细。\n"
    "B C1—C5 断言失败：DELETE 本次 run_id 的 admission、bid_log、transfer_log；status=3 并记录“断言失败：…（已回滚本次运行的明细）”。\n"
    "C 同版本已有运行中运行或版本被占用：返回 409 E-CONFLICT，不新建运行。\n"
    "D 续跑顺序不合法或前序哈希不一致：409 E-RUN-SEQUENCE / E-RUN-HASH（UC-17）。\n"
    "E 单批运行 scope=1—4 只执行对应范围；scope=2、3 含结转，scope=3 重放结转幂等；第四批不结转。",
    "后置条件": "sim_run 终态为 2 或 3；成功时三表明细与运行快照落盘；失败时本次明细清空且不污染历史运行；progress_{run_id}.json 含 batch_start / round / batch_end / transfer_done / finished 等事件。",
    "验收断言": "tests/test_s00_gold.py::test_s00_gold、tests/test_scenarios.py（S01—S04、S07）、tests/test_smallset_engine.py、tests/test_precheck_reason_rerun.py::test_continue_run_four_steps_equals_full_run、tests/test_check_negative.py 全部通过；小数据集 14 轮、录取 15 人、5 笔结转 7 个名额。",
    "关联规则": "R-TD-01—R-TD-12、R-ZZ-04—R-ZZ-07、R-GR-07、R-JZ-01—R-JZ-07、R-YX-01—R-YX-06",
}
t17 = tables[17]
for r in t17.rows[1:]:
    key = r.cells[0].text.strip()
    set_cell_text(r.cells[1], uc17_rows[key])
set_col_widths(t17, [2.6, 13.4])

uc18_rows = {
    "项目": "UC-10",
    "用例名称": "执行名额结转",
    "参与者": "投档操作员（间接；由引擎自动触发）",
    "目标": "将各校第一批、第二批未完成名额一次性调入本校第三批统招计划，并留下可审计、幂等的结转流水。",
    "前置条件": "已进入第二批结束、第三批开始前的时点；scope∈{0,2,3}；计划集与 QuotaBook 已加载；运行未失败。",
    "触发": "无需独立按钮；engine.batch._run_scope_loop 在 scope∈{0,2,3} 的二批后三批前自动调用 engine.transfer.run_transfer。",
    "主流程": "1 只取 batch=3 的启用 TK 计划作为目标，并按其 school_id 分组。\n"
    "2 对每所学校，取本校 batch∈{1,2} 的启用计划且 book.remain>0 作为来源，按 (batch, plan_id) 升序。\n"
    "3 计算 amount=book.remain(src)；以 (run_id, from_plan_id, to_plan_id) 为幂等键执行 INSERT OR IGNORE 写入 transfer_log，记录 from_remain、amount、seq_no。\n"
    "4 仅当插入成功（rowcount>0）时：book.add_transfer_out(src, amount)、book.add_transfer_in(target, amount)，并写 bid_log 一条 TRANS（batch=3、grad_no=0、vol_no=0、quota_before/after 为目标余额变化，student_id=NULL）；幂等命中则跳过且不重复加额、不重复计数。\n"
    "5 返回本次实际新增结转列表，余额由 check.verify 的 C4 断言守恒。",
    "分支与异常": "A 学校无启用的三批目标计划：该校不结转。\n"
    "B 目标不存在或来源 remain≤0：跳过来源。\n"
    "C 重复执行命中 transfer_log 主键：跳过，不重复加名额、不写重复 TRANS。\n"
    "D 非法超出来源余额：QuotaBook 抛 ValueError，由调用方回滚事务。\n"
    "E 第三、四批余缺不互转，第四批学校不接收结转。",
    "后置条件": "transfer_log 每笔 (run_id, from_plan_id, to_plan_id) 恰一行；来源计划 transfer_out、目标计划 transfer_in 与净有效名额同步；学校净转出为 0（C4-school），批次净转出为 0（C4-batch）。",
    "验收断言": "tests/test_smallset_engine.py::test_transfer_group_order_and_repeated_execution、test_transfer_never_touches_batch4_school；manual_expect_v1.json 5 笔合计 7 个名额（H1: 2 笔共 2；H2: 1 笔 2；H3: 2 笔共 3）；C4 三条断言通过。",
    "关联规则": "R-JZ-01—R-JZ-07、R-TD-11、R-PL-08、R-YX-02",
}
t18 = tables[18]
for r in t18.rows[1:]:
    key = r.cells[0].text.strip()
    set_cell_text(r.cells[1], uc18_rows[key])
set_col_widths(t18, [2.6, 13.4])

uc19_rows = {
    "项目": "UC-12",
    "用例名称": "查询考生去向与志愿轨迹",
    "参与者": "查询与检查人员",
    "目标": "查明某考生在每个批次、每个志愿上的处理结论、原因码、顺序号、余额变化与证据来源（bid_log / derived）。",
    "前置条件": "运行存在且可查询：open_run_conn 优先读取 run_{run_id}.db 只读快照；主库最新运行且无快照时可回退运行表；仅运行中占位且无快照的查询返回 409 E-RUN-SNAPSHOT；考生存在。",
    "触发": "在“考生轨迹”页选择运行与考生，或 GET /api/students/{student_id}/track?run_id=...。",
    "主流程": "1 query_service.student_track 校验运行可查询并打开运行快照连接。\n"
    "2 读取考生档案、版本参数并用 grad_of 计算梯度。\n"
    "3 读 admission（至多一条）；读该生全部志愿按 batch、vol_no 排序。\n"
    "4 逐批（1→4）逐志愿解析计划（二批按 (school, junior) 唯一启用子计划；其他批按 batch/school/category 且 parent_id IS NULL），读取 bid_log 决策记录，输出 conclusion（ADMITTED / REJECTED / EXITED）、reason_code、seq_no、quota_before/after、evidence（bid_log / derived）。\n"
    "5 已录取后的后续志愿标 EXITED、N-09；对无日志的志愿调用 _derive_reason 按 judge 同序推导原因码，quota_before/after/seq_no 返回 null；未录取考生输出 final_reason=judge。\n"
    "6 页面展示梯度、批次、志愿、计划、结论、原因码、顺序号与证据标记；结果来自只读快照。",
    "分支与异常": "A 运行不存在：404 E-NOT-FOUND。\n"
    "B 历史占位运行无快照：409 E-RUN-SNAPSHOT。\n"
    "C 考生不存在：404。\n"
    "D 作废考生（status=0）未录取：不调用 judge，final_reason=null。\n"
    "E 某批未填志愿：note=“未填报该批志愿”；无单考生轨迹导出接口，需页面查看或使用批量导出（summary/details/plans/students）。",
    "后置条件": "只读查询，不修改任何运行数据；页面可据此解释每个志愿的结论与证据来源。",
    "验收断言": "backend/tests/test_queries.py::test_track_unadmitted_reason_is_derived、test_track_admitted_then_exited；tests/test_precheck_reason_rerun.py::test_reason_codes_cover_the_table。",
    "关联规则": "R-TD-10、R-TD-12、R-TF-04、R-YX-03",
}
t19 = tables[19]
for r in t19.rows[1:]:
    key = r.cells[0].text.strip()
    set_cell_text(r.cells[1], uc19_rows[key])
set_col_widths(t19, [2.6, 13.4])

uc20_rows = {
    "项目": "UC-15",
    "用例名称": "高分滑档对照实验",
    "参与者": "查询与检查人员（操作），系统（复制实验库并重跑）",
    "目标": "在只改目标考生志愿的前提下复制整库重跑，给出目标生前后变化、其他考生差异清单与学校×批次线变化。",
    "前置条件": "基准库存在可运行版本与基础运行（预置实验使用 data/case_slide.db）；目标考生有效（status=1）；目标志愿通过校验。",
    "触发": "在“滑档对照”页选择预置实验 S05_ADJUST 或 S03_RESCUE，或填写 base_run_id、目标考生与新志愿后运行（POST /api/experiments 或 /api/experiments/presets/{preset_id}）。",
    "主流程": "1 experiment_service.run_experiment 复制运行库到 data/experiments/exp_{uuid}/exp.db，主库不动。\n"
    "2 校验新志愿（E-VAL-001）：目标考生须有效；批次志愿序号从 1 连续且不超上限；学校存在且启用；第四批高中不得填 1—3 批；1—3 批只能填第三批高中；第一批只能填有自招资格的第三批高中；二批志愿高中须有对应初中子计划。\n"
    "3 在实验库删除目标考生原志愿并写入新志愿，重算该版本 data_hash。\n"
    "4 在实验库创建新运行并完整执行四批（含预检与 C1—C5）。\n"
    "5 比对基准与实验结果：目标考生前后结论、其他考生差异清单、学校×批次最低分/末位变化、受影响人数；生成 conclusion 与 experiment_id/data_hash，报告写至 data/experiments/report_{exp_id}.json。\n"
    "6 页面展示调整前后双栏、差异清单与结论。",
    "分支与异常": "A 预置不存在：404 E-NOT-FOUND。\n"
    "B 志愿非法：400 E-VAL-001 并指出具体行。\n"
    "C 基准运行不存在：业务错误，不写实验报告。\n"
    "D 实验失败不修改主库；实验库与报告保留在 data/experiments/ 供复查。",
    "后置条件": "主库志愿、成绩、计划、其他考生与运行记录保持不变；新增实验库与报告；结论可追到具体考生与学校×批次。",
    "验收断言": "backend/tests/test_experiments.py::test_preset_s05_adjust_volunteer_improves_result、test_preset_s03_rescue_unadmitted_student；docs/滑档案例.md（S05_ADJUST 影响 11 人、S03_RESCUE 影响 5 人）。",
    "关联规则": "R-TD-07、R-GR-07、R-TD-02、R-TJ-03",
}
t20 = tables[20]
for r in t20.rows[1:]:
    key = r.cells[0].text.strip()
    set_cell_text(r.cells[1], uc20_rows[key])
set_col_widths(t20, [2.6, 13.4])

# ==================================================================== 表格：表21 功能清单
t21 = tables[21]
rows21 = [
    ("F-01", "学校信息管理", "高中/初中增删改查、统招接收批次、自招标志、停用保护；/api/schools；校验校名与引用关系", "已实现", "UC-01"),
    ("F-02", "招生计划管理", "计划 CRUD、/api/plans/preview 切分预览、二批子计划、停用保护；schema ck_plan_map/uk_plan", "已实现", "UC-02"),
    ("F-03", "考生与同分序号", "考生 CRUD、总分 0—810、同分序号同分内唯一、作废筛选；/api/students", "已实现", "UC-03"),
    ("F-04", "自主招生资格", "资格名单、qual_status、校内考核排名唯一；/api/qualifications；precheck P-07", "已实现", "UC-04"),
    ("F-05", "志愿管理", "按考生与批次维护志愿、序号连续与上限（1/3/6/6）、二批无子计划警告；/api/volunteers", "已实现", "UC-05"),
    ("F-06", "批量导入与校验报告", "CSV 模板导入（考生/学校/计划/志愿等）、V-01—V-08 行级校验、阻断整批回滚、错误定位行与字段；/api/imports", "已实现", "UC-06"),
    ("F-07", "模拟数据生成器", "参数/种子生成 500 初中、150 高中、15 万考生；/api/data/generate 与 scripts/gen_bigdata.py", "已实现", "UC-07"),
    ("F-08", "运行前预检", "P-01—P-12（阻塞/警告分级）、/api/precheck 与运行前自动预检，阻塞置 status=3", "已实现", "UC-08"),
    ("F-09", "批次投档引擎", "scope 0—4、continue_from 续跑；engine/batch.py 四批串行、一批单循环、二至四批三重循环、单条 SQL_ROUND 取数", "已实现", "UC-09、UC-17"),
    ("F-10", "名额结转引擎", "engine/transfer.py 二批后三批前一次结转、按校分组、INSERT OR IGNORE 幂等、TRANS 流水", "已实现", "UC-10"),
    ("F-11", "进度与余额看板", "progress_{run_id}.json、/api/runs/{run_id}/progress 轮询与 last_round；余额见结果/计划名单", "已实现", "UC-11"),
    ("F-12", "考生去向与轨迹", "/api/students/{student_id}/track；逐志愿结论、原因码、evidence=bid_log|derived、quota 变化", "已实现", "UC-12"),
    ("F-13", "名单与余额查询", "/api/runs/{run_id}/result、/api/schools/{id}/result、/api/juniors/{id}/result、/api/plans/{id}/admissions；净有效名额口径", "已实现", "UC-13"),
    ("F-14", "统计报表", "/api/stats/overview、levels、plans、reasons、score-distribution；净有效、完成率、最低分/末位", "已实现", "UC-14"),
    ("F-15", "结果导出", "/api/exports/{kind}：summary、details、plans、students、reasons、score_distribution、inversion 七类 CSV/XLSX；公式注入中和", "已实现", "UC-14"),
    ("F-16", "倒挂分析", "/api/stats/inversion：同校二批子计划最低分对三批统招最低分，差值>0 标记", "已实现", "UC-14"),
    ("F-17", "快照与版本管理", "/api/meta/versions（含 /first-gradient 与建议线）、/api/runs/{id}/progress、rerun、reset；输入/运行快照、data_hash、历史只读回看", "已实现", "UC-16、UC-18"),
    ("F-18", "滑档对照实验", "/api/experiments/presets、/api/experiments；预置 S05_ADJUST、S03_RESCUE，复制实验库重跑，差异清单", "已实现", "UC-15"),
    ("F-19", "权限与审计（可选）", "未实现：无登录/角色鉴权与独立审计表，仅 sim_run.oper 记录发起人", "未实现", "—"),
    ("F-20", "部署与初始化", "scripts/init_db.py、seed.py、check_data.py；deploy/docker-compose.yml + Nginx + healthcheck；启停 bat；README", "已实现", "—（系统级）"),
]
fill_table(t21, ["编号", "功能", "现行实现要点（路由 / 模块）", "状态", "用例"], rows21, [1.2, 2.7, 7.9, 1.5, 2.7])

# ==================================================================== 表格：表22 主要页面
t22 = tables[22]
rows22 = [
    ("数据管理（Data.vue）", "/data", "版本参数与建议线、学校/计划/考生/资格/志愿维护、CSV 导入向导、预检；新增/编辑/删除/停用/切分预览/生成数据/切换数据", "F-01—F-07"),
    ("投档控制台（Console.vue）", "/console", "选版本与 scope（0—4）、填写操作人、预检、按批/完整运行、续跑（continue_from 确认前序运行号）、进度条、最近运行列表", "F-08—F-11、F-17"),
    ("运行记录（Runs.vue）", "/runs", "运行列表：run_code、scope、mode、status、oper、耗时、是否快照可查；进入详情/对比入口", "F-17"),
    ("结果总览（RunDetail.vue）", "/runs/:id", "单次运行摘要、预检与 C1—C5 结果、进度事件、录取/未录取名单、失败重跑与快照信息", "F-09、F-11、F-17"),
    ("结果查询（Results.vue）", "/results", "按运行查看计划余额（初始/调入/调出/净有效/已录/净余）、学校×批次最低分与末位、净口径合计对账", "F-13、F-14"),
    ("学校录取结果（SchoolResult.vue）", "/schools/:id/result", "按学校×批次展示计划与净有效名额、录取名单、最低分/末位考生，可跳转计划名单", "F-13"),
    ("初中录取结果（JuniorResult.vue）", "/juniors/:id/result", "按生源初中展示二批子计划名单、净余额、最低分/末位，核对名额隔离", "F-13"),
    ("考生轨迹（Track.vue）", "/students/:id/track", "选运行与考生：梯度、各批志愿、结论、原因码、顺序号、evidence=bid_log/derived、quota 变化、最终原因", "F-12"),
    ("计划名单（PlanDetail.vue）", "/plans/:id", "单计划录取名单（seq_no）、最低分/末位、调入/调出流水、净有效名额与净余额", "F-13、F-16"),
    ("统计（Stats.vue）", "/stats", "总览、层级汇总、分数分布、原因码分布与下钻、倒挂分析；切换历史运行快照对比；7 类 CSV/XLSX 导出", "F-14—F-16"),
    ("滑档对照（Experiment.vue）", "/experiment", "预置 S05_ADJUST / S03_RESCUE、自定义基准运行与目标生新志愿；调整前后双栏、差异清单、批次线变化与结论", "F-18"),
    ("系统（System.vue）", "/system", "版本与 G1 建议线、数据切换/生成、备份与“重置运行表”（POST /api/runs/reset，二次确认）、运行环境与接口说明", "F-17、F-20"),
]
fill_table(t22, ["视图名称", "路由路径", "关键内容与主要操作", "对应功能"], rows22, [2.7, 3.0, 7.2, 3.1])
clone_par_after_tbl(
    tables[22], paras[124],
    "页面核对：frontend/src/router/index.ts 共 12 个视图、12 条业务路由（另有 / 重定向与 404 兜底），与 backend 实测 45 条 API 路径 / 62 个操作对应；System.vue 对“重置运行表”提供二次确认，Console.vue 对续跑显示将衔接的前序运行号，RunDetail.vue 提供失败重跑入口，Runs.vue 标示“快照可查/无快照”。docs/04 第 1.1 节记录的 43 路径 / 60 操作为新增 /api/plans/generate、/api/meta/versions/{year}/{ver}/first-gradient 之前的时点，本表以 2026-12-21 代码实测为准。",
)

# ==================================================================== 表格：表23 核心实体（10 表）
t23 = tables[23]
rows23 = [
    ("sys_version（年度参数与版本）",
     "year INTEGER, ver INTEGER, base_l INTEGER, base_g1 INTEGER, grad_step INTEGER DEFAULT 40, grad_cnt INTEGER, ctrl_b1—b4 INTEGER, zz_rate INTEGER DEFAULT 10, p2_rate INTEGER DEFAULT 50, seed INTEGER, scale_cfg TEXT, data_hash TEXT, status INTEGER DEFAULT 0, remark TEXT, created_at TEXT, published_at TEXT",
     "PK(year, ver)；CHECK ck_ver_line（base_l>0 且 base_l<base_g1 且 grad_step>0）、ck_ver_grad（grad_cnt≥1）、ck_ver_rate（zz_rate、p2_rate 0—100）；grad_cnt 须等于 K=⌈(base_g1−base_l)/grad_step⌉（P-01 校验）；ctrl_b1—b4 仅兼容保留，不参与门线；data_hash 为重跑校验依据"),
    ("school（高中 / 初中）",
     "school_id TEXT, school_name TEXT, school_type TEXT, district TEXT, recv_batch INTEGER, zz_flag INTEGER DEFAULT 0, total_quota INTEGER, status INTEGER DEFAULT 1, created_at TEXT",
     "PK(school_id)；CHECK ck_school_type（H/J）、ck_school_batch（H 须 recv_batch∈{3,4} 且 total_quota 非空；J 的 recv_batch、total_quota 均为 NULL）、ck_school_zz（zz_flag∈{0,1} 且仅 H 可为 1）；status=1 为启用"),
    ("student（考生）",
     "student_id TEXT, name TEXT, junior_id TEXT, total_score INTEGER, tie_no INTEGER, year INTEGER, ver INTEGER, status INTEGER DEFAULT 1, created_at TEXT",
     "PK(student_id)；FK junior_id→school、FK(year,ver)→sys_version；UNIQUE uk_stu_tie(year, ver, total_score, tie_no)；CHECK ck_stu_score（0—810）、ck_stu_tie（tie_no≥1）"),
    ("volunteer（志愿）",
     "student_id TEXT, batch INTEGER, vol_no INTEGER, school_id TEXT, valid_flag INTEGER DEFAULT 1, invalid_reason TEXT, created_at TEXT",
     "PK(student_id, batch, vol_no)；FK student_id、school_id；CHECK ck_v_batch（batch 1—4）、ck_v_no（vol_no 1—6）；批次上限 1/3/6/6 与连续性由导入校验 V-04、precheck P-05 校验；valid_flag=0 保留行并记录 invalid_reason"),
    ("plan（招生计划与子计划）",
     "plan_id INTEGER PK AUTOINCREMENT, year INTEGER, ver INTEGER, school_id TEXT, batch INTEGER, category TEXT, junior_id TEXT, parent_id INTEGER, init_quota INTEGER, ctrl_line INTEGER, status INTEGER DEFAULT 1, created_at TEXT, junior_key TEXT 生成列",
     "FK school_id、junior_id、parent_id、 (year,ver)→sys_version；生成列 junior_key = IFNULL(junior_id,'-') STORED；UNIQUE uk_plan(year, ver, school_id, batch, category, junior_key)；CHECK ck_plan_cat（ZZ/MB/TK）、ck_plan_map（ZZ→批1、MB→批2、TK→批3/4）、ck_plan_mb（MB ⇔ junior_id 非空）、ck_plan_quota（init_quota≥0）；ctrl_line≥L 由 P-03 校验（一、二批）、三、四批不设校线；parent_id 仅历史兼容，新接口拒绝非空（D-22）"),
    ("zz_qualification（自主招生资格）",
     "student_id TEXT, school_id TEXT, qual_status INTEGER DEFAULT 1, rank_no INTEGER, score_snapshot INTEGER, created_at TEXT",
     "PK(student_id, school_id)；FK student_id、school_id；UNIQUE uk_zz_rank(school_id, rank_no) 保证同校考核排名唯一；CHECK ck_zz_rank（rank_no≥1）、ck_zz_status（qual_status∈{0,1}）；precheck P-07 复核"),
    ("sim_run（模拟运行）",
     "run_id INTEGER PK AUTOINCREMENT, run_code TEXT, year INTEGER, ver INTEGER, scope_batch INTEGER DEFAULT 0, param_json TEXT, mode INTEGER DEFAULT 1, rerun_of INTEGER, status INTEGER DEFAULT 0, oper TEXT, started_at TEXT, finished_at TEXT, remark TEXT, created_at TEXT",
     "UNIQUE uk_run_code；FK(year,ver)→sys_version、rerun_of→sim_run；CHECK ck_run_scope（scope_batch 0—4）、ck_run_mode（mode∈{1,2}）、ck_run_status（status IN (0,1,2,3,4)；实现只写 0—3，4 为保留值 D-05）；param_json 含 L/G1/STEP/K、continue_from、completed_batches；status：0 待运行、1 运行中、2 成功、3 失败"),
    ("admission（录取结果）",
     "run_id INTEGER, student_id TEXT, plan_id INTEGER, batch INTEGER, grad_no INTEGER, vol_no INTEGER, seq_no INTEGER, total_score INTEGER, tie_no INTEGER, admitted_at TEXT",
     "PK(run_id, student_id)（C1 数据库级落地）；UNIQUE uk_adm_seq(run_id, plan_id, seq_no)；FK run_id、plan_id、student_id；CHECK ck_adm_seq（seq_no≥1）、ck_adm_grad（grad_no≥1）、ck_adm_vol（vol_no 1—6）"),
    ("bid_log（投档日志）",
     "log_id INTEGER PK AUTOINCREMENT, run_id INTEGER, batch INTEGER, grad_no INTEGER, vol_no INTEGER, plan_id INTEGER, student_id TEXT, action TEXT, reason_code TEXT, quota_before INTEGER, quota_after INTEGER, seq_no INTEGER, created_at TEXT",
     "FK run_id、plan_id、student_id；CHECK ck_log_action（action IN ('ADMIT','REJECT','SKIP','FREEZE','TRANS')；引擎只写 ADMIT/REJECT/TRANS）、ck_log_quota（quota_before/after≥0）；只记决策点，无日志志愿在轨迹中标 evidence=derived"),
    ("transfer_log（结转流水）",
     "run_id INTEGER, from_plan_id INTEGER, to_plan_id INTEGER, school_id TEXT, from_remain INTEGER, amount INTEGER, seq_no INTEGER, created_at TEXT",
     "PK(run_id, from_plan_id, to_plan_id) 为幂等键（INSERT OR IGNORE）；FK run_id、from_plan_id、to_plan_id、school_id；CHECK ck_tr_amount（amount>0）、ck_tr_self（from_plan_id<>to_plan_id）"),
]
fill_table(t23, ["实体 / 表名", "字段与类型（sql/schema.sql）", "主键、外键、唯一键、生成列与 CHECK 约束"], rows23, [2.3, 8.0, 5.7])
clone_par_after_tbl(
    tables[23], paras[129],
    "三个视图（sql/schema.sql，与 02 V2.0 3.6 一致，不另立口径）：① v_plan_quota 对全量 plan LEFT JOIN transfer_log 调入/调出与 admission 录取计数，列含 plan_id、year、ver、school_id、batch、category、junior_id、init_quota、transfer_in、transfer_out、eff_quota=init_quota+transfer_in−transfer_out、admitted、remain=eff_quota−admitted、rate=ROUND(admitted/NULLIF(eff_quota,0),4)、booked_remain（与 remain 同式），不按 status 过滤；② v_bid_detail 为 admission JOIN plan、student、school（高中与初中），列含 run_id、student_id、student_name、junior_name、batch、grad_no、vol_no、plan_id、school_id、school_name、category、junior_id、seq_no、total_score、tie_no，仅列已录取明细；③ v_result_summary 按 (year, ver, school_id, batch) 聚合且只统计 p.status=1 的计划，输出 plan_cnt、eff_quota、admitted、remain、min_score=MIN(total_score)（空组“无”）、min_score_tie_no（最低分录取者中按 seq_no DESC、log_id DESC、student_id DESC 取首名的同分序号）、last_student / last_score / last_vol_no / last_tie_no / last_student_tie_no（按 ADMIT 日志的 MAX(log_id)，同 log_id 依次按 seq_no DESC、student_id DESC 取首名；空组均为“无”）；计划级统计由 stats_repo.plan_stat 按同口径计算。",
)

# ==================================================================== 表格：表24 非功能需求
t24 = tables[24]
rows24 = [
    ("规模与性能", "15 万考生 / 150 高中 / 500 初中规模下完整投档 ≤ 10 分钟（目标 5 分钟）", "实测 data/zk_big.db：150000 考生、16760 计划、90000 初始名额、1200600 志愿；预检 16.0 s、data_hash 3.25 s、完整投档 264.9 s（11054 轮、录取 90000 人、C1—C5 7/7 PASS）", "docs/压测报告.md、scripts/stress_test.py、data/zk_big.db 实测"),
    ("确定性", "同一输入快照、同参数、同 data_hash 重跑，录取集合、顺序、余额与统计逐条一致", "rerun_check.py 实测 admission 15、bid_log 22、transfer_log 5、summary 8 四类逐条一致；差异数 0", "scripts/rerun_check.py；tests/test_rerun_deterministic.py::test_rerun_same_snapshot_is_identical"),
    ("可审计", "每次运行留存输入/运行快照、决策日志与结转流水，C1—C5 成立", "小集：输入/运行快照与 meta、bid_log 22 行（ADMIT 15、REJECT 2、TRANS 5）、transfer_log 5 行、summary 8 组；schema 10 表 3 视图 25 外键 15 非唯一索引", "backend snapshot_store.py；scripts/qc_all.py P01—P02；data/run_snapshots/"),
    ("可解释", "未录取原因覆盖 N-01—N-10，轨迹标明证据来源", "S00 与 S01—S12 全通过；轨迹 evidence=bid_log 或 derived；judge 与 judge_many 同序同码", "engine/reason.py:judge；tests/test_precheck_reason_rerun.py::test_reason_codes_cover_the_table；backend/tests/test_queries.py"),
    ("可复现部署", "一条命令完成容器化启动并带健康检查，README 给出本地复现步骤", "Docker Compose（backend 8000→8001、nginx 80→8080、卷 ../data:/app/data、healthcheck）；容器复验通过 D-06；本地 README 快速开始可复跑", "deploy/docker-compose.yml、启动Docker部署.bat、停止Docker部署.bat、README.md、docs/验收记录.md；独立第二台新机待 Q3"),
    ("易用性", "投档、查结果、定位考生轨迹、导出报表四步可达；关键操作有确认与进度提示", "12 个视图、12 条业务路由、45 API 路径 / 62 操作；Console.vue 续跑确认、System.vue 重置二次确认、RunDetail.vue 失败重跑入口", "frontend/src/router/index.ts、frontend/src/views/；FastAPI OpenAPI 实测（2026-12-21）"),
    ("兼容性", "现代桌面 Chrome/Edge；运行时版本固定可查", "Python 3.12.14、SQLite 3.53.1（要求 3.40+，PRAGMA foreign_keys=ON）、Node 22；Chrome/Edge 可用", "requirements.txt、backend/requirements.txt、frontend/package.json、README.md"),
    ("数据合规与安全", "全部数据虚构；仓库/数据库/导出不含真实个人信息；导出文本做公式注入中和", "gen_bigdata 生成虚构姓名；导出首行写入运行号/参数/data_hash；CSV/XLSX 文本字段中和 = + - @；tests_qa 安全注入测试通过", "scripts/gen_bigdata.py；tests_qa；backend/tests/test_audit_fixes.py::test_all_exports_meta_line_has_real_hash_and_matches_xlsx"),
    ("可维护性", "规则编号—代码模块—测试用例可追溯；测试与质量检查一键可跑", "72 条规则均有第 5 列落点（70 已实现、R-PL-10 可选留痕未实现、R-YX-08 未实现）；pytest tests backend/tests 163 passed，tests_qa 16 passed，qc_all 13 项 PASS（全量 pytest 179 passed）", "表 7—表 15 第 5 列、scripts/qc_all.py、2026-12-21 实跑输出"),
]
fill_table(t24, ["类别", "目标值", "实测值", "证据（命令 / 文件）"], rows24, [1.8, 3.6, 5.3, 5.3])

# ==================================================================== 表格：表25 原因码
t25 = tables[25]
rows25 = [
    ("N-01", "总分低于最低控制线 L", "judge 第 2 步：score < L；在已录取判定之后立即返回，优先于所有志愿与排名类原因", "考生级；最高优先（N-09 例外）", "engine/reason.py:judge/_judge_ctx；小集 K16（598）→N-01；tests/test_smallset_engine.py"),
    ("N-02", "未达计划控制线（门线）", "找到计划且资格满足后：batch 1/2 判 score < max(L, plan.ctrl_line)；batch 3/4 判 score < L", "志愿级；一批先查 N-03 再判 N-02", "engine/reason.py:judge；engine/batch.py:effective_ctrl；tests/test_precheck_reason_rerun.py::test_zz_plan_ctrl_line_blocks_under_threshold"),
    ("N-03", "自主招生资格不符", "仅 batch=1：zz_qualification 无记录或 qual_status≠1；先于 N-02 判定", "志愿级；仅第一批", "engine/reason.py:judge；schema zz_qualification；engine/batch.py:ZZ_SQL"),
    ("N-04", "未填报任何有效志愿", "某批无 valid_flag=1 志愿时记回退；四批均无有效志愿则返回 N-04", "考生级回退；后续批次若命中具体原因则优先具体原因", "engine/reason.py:judge（return fallback or 'N-10'）；tests/test_precheck_reason_rerun.py::test_reason_codes_cover_the_table"),
    ("N-05", "二批志愿高中在本初中无子计划", "batch=2：按 (school, 考生 junior) 找不到启用的二批子计划（学校、初中、计划均需 status=1）", "志愿级；先于 N-02；导入 V-05 仅警告", "engine/reason.py:_plan_of/judge；schema uk_plan/junior_key；scripts/check_data.py V-05"),
    ("N-06", "志愿高中无对应计划", "batch=1/3/4：找不到启用且 parent_id IS NULL 的对应类别（ZZ/TK）计划", "志愿级；先于 N-03/N-02；P-04 阻断配置冲突", "engine/reason.py:_plan_of/judge；schema ck_plan_map；engine/precheck.py P-04"),
    ("N-07", "轮次已过、计划余额耗尽", "以该计划 bid_log 首条 quota_after=0 的 (batch, grad_no, vol_no) 为 filled；若 filled 严格早于考生该志愿 (batch, my_grad, vol_no) 返回 N-07；入轮前 remain≤0 的整组候选同样记 N-07 且不计轮次", "志愿级；与 N-08 以 filled 比较区分", "engine/reason.py:_filled_round/judge；engine/batch.py:_log；tests/test_s00_gold.py、tests/test_scenarios.py::test_s02"),
    ("N-08", "同轮竞争淘汰（同轮名额用尽）", "计划存在、资格与分数满足但未录取，且 filled 不早于当前 (batch, my_grad, vol_no)；含同一轮内排在后面的候选", "志愿级；首个有效志愿即返回", "engine/reason.py:judge；engine/batch.py:_log；tests/test_scenarios.py::test_s03_same_score_tie_breaker、tests/test_s00_gold.py"),
    ("N-09", "已录取（前批或前志愿已录）", "judge 第 1 步查 admission 返回 N-09；轨迹中录取后的后续志愿标 EXITED、N-09", "录取标记；统计“未录取原因分布”不含 N-09", "engine/reason.py:judge；backend query_service.student_track；backend/tests/test_queries.py::test_track_admitted_then_exited"),
    ("N-10", "其他 / 兜底", "四批遍历结束仍无具体命中且无 N-04 回退时 return fallback or 'N-10'；正常一致数据下不可达", "考生级兜底；不得用于替代具体原因", "engine/reason.py:judge 第 105 行；tests/test_precheck_reason_rerun.py::test_reason_codes_cover_the_table"),
]
fill_table(t25, ["编号", "原因", "判定条件（engine/reason.py:judge 顺序）", "层级与优先级", "系统落点"], rows25, [1.2, 2.8, 7.5, 2.6, 1.9])

# ==================================================================== 表格：表26 必测场景
t26 = tables[26]
assert len(t26.rows) == 14 and len(t26.columns) == 5
ensure_cols(t26, 7)
set_cell_text(t26.rows[0].cells[5], "当前状态")
set_cell_text(t26.rows[0].cells[6], "证据位置与验证方式")
s26_ev = {
    "S00": ("已覆盖（金标准）", "tests/test_s00_gold.py::test_s00_gold（s00_db）"),
    "S01": ("已覆盖（专项小例）", "tests/test_scenarios.py::test_s01_grad_before_volunteer + tests/expect/manual_expect_s01.json"),
    "S02": ("已覆盖（专项小例）", "tests/test_scenarios.py::test_s02_volunteer_before_score + tests/expect/manual_expect_s02.json"),
    "S03": ("已覆盖（专项小例）", "tests/test_scenarios.py::test_s03_same_score_tie_breaker + tests/expect/manual_expect_s03.json"),
    "S04": ("已覆盖（专项小例）", "tests/test_scenarios.py::test_s04_boundary_scores + tests/expect/manual_expect_s04.json"),
    "S05": ("已覆盖（主数据集 + 滑档案例）", "tests/expect/manual_expect_v1.json + tests/test_smallset_engine.py + docs/滑档案例.md；backend/tests/test_experiments.py"),
    "S06": ("已覆盖（主数据集）", "tests/expect/manual_expect_v1.json + tests/test_smallset_engine.py::test_smallset_matches_manual_expect"),
    "S07": ("已覆盖（专项小例）", "tests/test_scenarios.py::test_s07_quota_isolation + tests/expect/manual_expect_s07.json"),
    "S08": ("已覆盖（主数据集）", "tests/expect/manual_expect_v1.json + tests/test_smallset_engine.py::test_transfer_group_order_and_repeated_execution"),
    "S09": ("已覆盖（主数据集）", "tests/expect/manual_expect_v1.json + tests/test_smallset_engine.py::test_smallset_engine"),
    "S10": ("已覆盖（主数据集 + S00）", "tests/expect/manual_expect_v1.json + tests/test_s00_gold.py::test_s00_gold"),
    "S11": ("已覆盖（脏数据导入）", "tests/fixtures/s11 + tests/test_s11_dirty_import.py + backend/tests/test_imports.py::test_s11_api_dirty_students_all_blocked"),
    "S12": ("已覆盖（重跑一致性）", "scripts/rerun_check.py + tests/test_rerun_deterministic.py::test_rerun_same_snapshot_is_identical"),
}
for row in t26.rows[1:]:
    sid = row.cells[0].text.strip()
    st, evtxt = s26_ev[sid]
    set_cell_text(row.cells[5], st)
    set_cell_text(row.cells[6], evtxt)
set_col_widths(t26, [0.9, 2.2, 4.2, 2.4, 1.7, 1.7, 2.9])

# ==================================================================== 表格：表27 技术选型
t27 = tables[27]
rows27 = [
    ("语言 / 运行时", "Python 3.12.14（后端与脚本）；Node 22（前端构建）", "后端 .venv；前端 Vite 6 构建产物由 Nginx 托管", "requirements.txt、frontend/package.json、README.md"),
    ("数据库", "SQLite 3.53.1（要求 3.40+），单文件库，连接时 PRAGMA foreign_keys=ON；10 表、3 视图、25 外键、15 非唯一索引", "sql/schema.sql、scripts/init_db.py、scripts/qc_all.py", "schema.sql 头注、docs/02 V2.0 3.1、scripts/qc_all.py P01—P02"),
    ("数据访问", "Python 标准库 sqlite3 + 手写 SQL；投档候选查询用单条集合式 SQL_ROUND；未使用 ORM（requirements.txt 中 SQLAlchemy/alembic 为早期遗留，业务代码未 import）", "engine/candidate.py:SQL_ROUND；engine/transfer.py；backend repos", "requirements.txt、backend/requirements.txt、docs/04 6.2"),
    ("后端框架", "FastAPI 0.165.2 + Pydantic 2.14.4 + Uvicorn 0.56.0；45 条 API 路径 / 62 个操作（另有 /api/health）", "backend/app/main.py、api/routers/*、services/*", "backend/requirements.txt、OpenAPI 2026-12-21 实测；docs/04 第 1.1 节记录 43/60 为新增两个端点前的时点"),
    ("前端框架", "Vue 3.5 + TypeScript 5.7 + Vite 6 + Element Plus 2.9 + ECharts 5.6 + Pinia 3 + Vue Router 4.5；12 个视图", "frontend/package.json、frontend/src/router/index.ts、views/*.vue", "package.json；路由与视图实测"),
    ("测试与质量工具", "pytest 9.2.0 + FastAPI TestClient / httpx；tests/ 52 项、backend/tests/ 111 项、tests_qa/ 16 项；qc_all、compare_expect、rerun_check", "scripts/qc_all.py、compare_expect.py、rerun_check.py、stress_test.py", "2026-12-21 实跑：163 passed + 16 passed；qc_all 13 项 PASS（179 passed）"),
    ("部署方式", "Docker Compose：backend 8000→宿主 8001，nginx 80→宿主 8080，卷 ../data:/app/data，healthcheck；本地 uvicorn:8000 + Vite:5173", "deploy/docker-compose.yml、Dockerfile.backend、Dockerfile.frontend、nginx.conf、entrypoint.sh；启动Docker部署.bat、停止Docker部署.bat", "deploy/、README.md、docs/验收记录.md（容器复验 D-06；独立新机 Q3）"),
    ("版本管理", "Git；当前 `git tag` 输出为空，尚未打标签；答辩前按交付提交打 v1.0；远程仓库链接未核实", "分支与提交规范见表 31", "git tag / git log 实测（2026-12-21）"),
    ("文档工具", "python-docx 生成 Word；PlantUML 渲染 PNG 图源（01 图源目录 docs/diagrams/）", "docs/build_v2/、docs/build_01_v2/、docs/diagrams/01_{usecase,main_flow,gantt}.{puml,png}", "docs/diagrams/、docs/build_01_v2/build_doc_01_v2.py"),
]
fill_table(t27, ["层次", "现行选型与版本", "运行 / 部署落点", "依据与核对说明"], rows27, [1.8, 6.9, 4.4, 2.9])

# ==================================================================== 表格：表29—表36
t29 = tables[29]
rows29 = [
    ("W1", "12.08—12.14", "需求与计划", "规则梳理与答疑、范围与用例、分工与排期、风险与材料", "本文档 V1.0、附表、答疑记录", "M1", "已实现：01 V1.0 于 2026-12-08 生成，V2.0 于 2026-12-21 回写；原附表追溯矩阵并入表 7—表 15 第 5 列（无独立 XLSX，D-02 未实现）"),
    ("W2", "12.15—12.21", "建模与预测试（一）", "ER 图与表结构、DDL、小数据集设计", "ER 图、建表脚本、小数据集 v1", "M2", "已实现：sql/schema.sql、02 V2.0 与 docs/diagrams/er_model_*.png、tests/expect/manual_expect_v1.json"),
    ("W3", "12.22—12.28", "建模与预测试（二）", "逐轮人工推演、伪代码、最小骨架、预测试评审", "人工预期文件、伪代码、评审记录", "M3", "已实现：02 V2.0 第 4—5 章、tests/expect/manual_expect_v1.json、docs/03_交接说明.md、docs/验收记录.md；排期为建议基线，不回溯改写"),
    ("W4", "12.29—01.04", "实现与集成（一）", "数据层与导入、生成器、一批与二批投档", "单批投档可跑 + 单元测试", "M3", "已实现：sql/schema.sql、engine/precheck.py、engine/batch.py、scripts/init_db.py、tests/ 52 项"),
    ("W5", "01.05—01.11", "实现与集成（二）", "结转、三/四批、查询轨迹、统计导出、滑档实验、界面", "完整流程联调通过", "M4", "已实现：engine/transfer.py、backend/app（45 路径/62 操作）、frontend 12 视图、tests/test_experiments.py"),
    ("W6", "01.12—01.18", "测试与交付", "12 场景对照、边界异常、大数据演示、部署与演示材料", "测试报告、部署文档、演示脚本", "M4", "已实现：compare_expect 零差异、rerun_check 一致、15 万压测（docs/压测报告.md）、Docker 容器复验 D-06；独立第二台新机换机复现与演示脚本待确认（Q3）"),
]
fill_table(t29, ["周次", "日期（建议）", "阶段", "关键任务", "产出与检查点", "负责", "实施状态与证据（截至 2026-12-21）"], rows29, [1.1, 1.9, 1.8, 3.9, 3.0, 0.9, 3.4])

t30 = tables[30]
rows30 = [
    ("MS1", "12.14", "规则基线冻结", "本文档 V1.0 组内评审通过；疑点清单已提交教师", "已实现：01 V1.0 2026-12-08，V2.0 2026-12-21 回写；规则编号与基线不变"),
    ("MS2", "12.18", "数据模型评审", "ER 图覆盖任务书七类实体；DDL 可在空库执行；唯一键与约束齐全", "已实现：schema.sql 10 表/3 视图/25 外键/15 索引；qc_all P01—P02 PASS；03 交接说明"),
    ("MS3", "12.21", "小数据集与人工预期落盘", "2 初中、4 高中、16 考生、每计划 1—3 人；逐轮推演完成并带时间戳", "已实现：16 考生/2 初中/4 高中/11 计划/34 初始名额；实际每计划 1—6 人，与“1—3 人”字面差异列 Q4"),
    ("MS4", "12.28", "预测试通过", "最低测试示例与 S01、S02、S04、S07 场景结果与人工预期一致", "已实现：tests/test_s00_gold.py、tests/test_scenarios.py；compare_expect 零差异（tests/expect/manual_expect_s00/s01/s02/s04/s07）"),
    ("MS5", "01.04", "单批与结转可跑通", "一批、二批、结转、三批在小数据集上完整可跑且可重复", "已实现：tests/test_smallset_engine.py::test_transfer_group_order_and_repeated_execution；14 轮、15 人录取、5 笔结转 7 名额"),
    ("MS6", "01.11", "全功能联调", "查询轨迹、统计导出、倒挂分析与滑档实验可用", "已实现：backend/tests/、frontend 12 视图；test_experiments.py、docs/滑档案例.md"),
    ("MS7", "01.15", "测试与部署完成", "12 场景对照完成；换机复现成功；演示脚本可独立执行", "已实现：S00—S12 覆盖、pytest 163 + tests_qa 16 passed、qc_all 13 项 PASS、Docker 容器复验 D-06；独立第二台新机换机复现与演示脚本待确认（Q3）"),
    ("MS8", "01.18", "交付与答辩", "代码、报告、测试材料、演示与个人说明齐备", "待确认：代码、报告与测试材料已入库；D-04 姓名学号/签字、D-12 签署、演示脚本与个人说明待补齐（Q1、Q2、Q3）"),
]
fill_table(t30, ["编号", "日期", "里程碑", "通过判据", "实施状态与证据（截至 2026-12-21）"], rows30, [0.9, 1.1, 2.7, 4.5, 6.8])

# 表31：只改“标签”一行
t31 = tables[31]
for r in t31.rows[1:]:
    if r.cells[0].text.strip() == "标签":
        set_cell_text(r.cells[1], "计划在 MS1、MS4、MS6、MS8 打 v0.1、v0.4、v0.6、v1.0；现状（2026-12-21）：`git tag` 输出为空，尚未打任何标签，答辩前按交付提交补打 v1.0；远程仓库链接未核实，不追改历史提交。")

t32 = tables[32]
rows32 = [
    ("需求与计划", "规则清单无未登记的“待定”；用例覆盖全部必做功能；分工与进度到人到日；风险有责任人与应对；检查材料齐备", "已实现：72 条规则全部给出落点（70 已实现、R-PL-10 可选留痕未实现、R-YX-08 未实现）；18 个用例覆盖必做功能（新增 UC-17/18）；角色与进度到人到周，姓名学号待 M1 汇总（Q1）；风险表 33 带当前状态；表 34 列出 D-01—D-24"),
    ("建模与预测试", "ER 图可建库；小数据集与人工预期先落盘并带时间戳；最低示例与至少 4 个场景通过；伪代码经评审", "已实现：02 V2.0 图 1/图 2 与 sql/schema.sql 可空库执行；manual_expect_v1.json written_at 先于运行；S00 与 S01—S12 全通过；compare_expect 零差异；docs/验收记录.md 留存评审结果"),
    ("实现与集成", "单批与完整运行可跑；C1—C5 断言通过；查询与统计可用；核心模块有单测；提交历史可查", "已实现：scope 0—4 与续跑可跑；C1—C5 7/7 PASS（小集与 15 万）；45 API 路径/62 操作、12 视图与 7 类导出可用；pytest tests backend/tests 163 passed；git log 可查"),
    ("测试与交付", "12 个场景对照完成；边界与异常覆盖；换机复现成功；部署文档与演示脚本可独立执行", "已实现：S00—S12 全覆盖、tests_qa 16 passed、qc_all 13 项 PASS（179 passed）、Docker 容器复验 D-06、README 快速开始可跑；独立第二台新机换机复现与演示脚本待确认（Q3），签署待确认（Q2）"),
]
fill_table(t32, ["阶段", "完成定义（DoD）", "当前证据（截至 2026-12-21）"], rows32, [1.6, 6.4, 8.0])

t33 = tables[33]
t33_status = {
    "RSK-01": "已关闭：A1—A10 全部关闭（表 5）；P-01 校验 K=⌈(G1−L)/Δ⌉",
    "RSK-02": "已关闭：tests/test_scenarios.py::test_s01、test_s02；SQL_ROUND 单轮取候选",
    "RSK-03": "已关闭：transfer_log 主键 + INSERT OR IGNORE；test_transfer_group_order_and_repeated_execution；C4",
    "RSK-04": "已关闭：plan.junior_key + uk_plan + SQL_ROUND 按 (school, junior)；test_s07_quota_isolation",
    "RSK-05": "已关闭：uk_stu_tie、P-06、S03、S11 测试",
    "RSK-06": "已应对：v_result_summary 分列 min_score_tie_no 与 last_*；test_min_score_tie_and_last_student_consistency；例证改用 S00 与滑档案例（附录 B 仅教学改写）",
    "RSK-07": "已关闭：15 万压测 264.9 s、11054 轮、90000 录取、C1—C5 7/7 PASS（docs/压测报告.md）",
    "RSK-08": "已应对：G1 建议线与滑档实验已实现；F-19 未实现；排期历史不改，实施状态见表 29/表 30",
    "RSK-09": "已应对：Git 提交按规范执行；当前 git tag 为空，答辩前补 v1.0；远程链接待核实",
    "RSK-10": "已关闭：manual_expect_*.json 带 written_at；compare_expect 零差异、rerun_check 一致、qc_all 复跑通过",
    "RSK-11": "已应对：docs/04_系统架构与代码实现_提示词.md 与 docs/四角色互审.md 记录 AI 使用与人工复核；核心算法注释与讲解留存",
    "RSK-12": "已应对：Docker Compose + 启停 bat + 版本锁定；容器复验 D-06；独立第二台新机待 Q3",
    "RSK-13": "已应对：README 快速开始、data/backup/ 备份与重置、data/run_snapshots/；演示脚本待 Q3",
}
t33 = tables[33]
ensure_cols(t33, 7)
set_cell_text(t33.rows[0].cells[6], "当前状态与依据（截至 2026-12-21）")
for r in t33.rows[1:]:
    rid = r.cells[0].text.strip()
    set_cell_text(r.cells[6], t33_status[rid])
set_col_widths(t33, [0.9, 3.4, 1.5, 0.9, 2.4, 0.8, 6.1])

# 表34 检查材料
t34 = tables[34]
rows34 = [
    ("D-01", "需求与计划说明书", "本文档 V2.0 第 1—8 章 + 附录 A—E；原 V1.0 保留", "DOCX", "M1", "已实现（2026-12-21）"),
    ("D-02", "规则与测试追溯矩阵", "原计划独立 XLSX；V2.0 已将 72 条规则落点并入表 7—表 15 第 5 列与 docs/04 第 10 章", "—", "M1", "未实现（独立 XLSX）；内容已并入文档"),
    ("D-03", "用例模型", "图 1、18 个用例（原 16 + UC-17/18）、表 16—表 20", "文档第 4 章", "M1、M4", "已实现"),
    ("D-04", "成员分工与贡献占比", "6.1 表 28 + 签字确认单", "签字扫描", "M1", "待确认（姓名学号待 M1 汇总，Q1）"),
    ("D-05", "阶段进度与里程碑", "6.2 图 3、表 29、表 30", "文档内", "M1", "已实现"),
    ("D-06", "风险登记册", "6.5 表 33（13 项 + 当前状态）", "文档内", "M1", "已实现"),
    ("D-07", "检查问题书面回答", "第 8 章五问", "文档内", "M1、M3", "已实现"),
    ("D-08", "会议与答疑记录", "附录 D 模板 + 实际记录", "文档 + 群记录", "M1", "待确认（附录 D 会议记录为空模板；实际互审见 docs/四角色互审.md，Q2）"),
    ("D-09", "Git 仓库与目录规范", "6.3 表 31 + 仓库", "仓库", "M4", "已实现（仓库存在；tag 未打、远程链接未核实）"),
    ("D-10", "技术选型说明", "5.7 表 27（按现行实现回写）", "文档内", "M3", "已实现"),
    ("D-11", "下一阶段输入清单", "6.2 W2—W3 任务与小数据集要求", "任务清单", "M2", "已实现（已由 02 V2.0 承接）"),
    ("D-12", "评审记录与签署", "附录 D 表 D.2 签署表", "签字扫描", "M1", "待确认（空模板，Q2）"),
    ("D-13", "建模与预测试阶段说明书 V2.0", "docs/02_建模与预测试阶段说明书_V2.0.docx（ER、伪代码、小数据集第 5 章）", "DOCX", "M2、M3", "已实现"),
    ("D-14", "交接说明", "docs/03_交接说明.md（阶段二→三接口与数据口径）", "Markdown", "M2、M3", "已实现"),
    ("D-15", "系统实现与集成说明书", "docs/04_系统实现与集成说明书.md（D-01—D-28、43 路径/60 操作为书写时点）", "Markdown", "M3、M4", "已实现（2026-12-21 实测 45 路径/62 操作，见表 27 注）"),
    ("D-16", "数据库建表脚本", "sql/schema.sql（10 表、3 视图、25 外键、15 非唯一索引、junior_key、CHECK）", "SQL", "M2", "已实现"),
    ("D-17", "投档引擎", "engine/{batch,precheck,candidate,transfer,reason,quota,check}.py", "Python", "M3", "已实现（72 条规则落点见表 7—表 15）"),
    ("D-18", "后端服务与接口", "backend/app/（FastAPI，45 路径/62 操作）", "Python", "M3、M4", "已实现"),
    ("D-19", "前端界面", "frontend/src/views/（12 视图）与 router/index.ts", "Vue/TS", "M4", "已实现"),
    ("D-20", "测试与预期", "tests/（52）、backend/tests/（111）、tests_qa/（16）、tests/expect/*.json、tests/fixtures/s11", "pytest", "M2、M4", "已实现（179 passed）"),
    ("D-21", "脚本与质量检查", "scripts/{init_db,seed,import_data,compare_expect,rerun_check,qc_all,gen_bigdata,stress_test}.py", "Python", "M2、M3", "已实现"),
    ("D-22", "压测与验收记录", "docs/压测报告.md、docs/验收记录.md、docs/阶段三变更说明.md、docs/四角色互审.md、docs/滑档案例.md", "Markdown", "M4", "已实现"),
    ("D-23", "部署与复现", "deploy/{docker-compose.yml,Dockerfile.backend,Dockerfile.frontend,nginx.conf,entrypoint.sh}、启停 bat、README.md", "Docker/Nginx", "M4", "已实现（容器复验 D-06；独立新机待 Q3）"),
    ("D-24", "图源与构建脚本", "docs/diagrams/01_{usecase,main_flow,gantt}.{puml,png}、docs/build_01_v2/{build_doc_01_v2.py,verify_doc_01_v2.py}、docs/build_v2/", "PlantUML/Python", "M1、M4", "已实现"),
]
fill_table(t34, ["编号", "材料", "内容与位置", "格式", "责任人", "状态"], rows34, [0.8, 2.8, 5.5, 1.8, 1.2, 3.9])

# 表35 任务书要求落实（保留 25 行编号与要求摘要列）
t35 = tables[35]
assert len(t35.rows) == 26
t35_map = {
    "1": ("6.1—6.3；附录 D", "已实现（角色/流程/仓库规范；姓名学号与签署 Q1/Q2 待确认）"),
    "2": ("5.7 表 27", "已实现（Python 3.12 + SQLite 3.53 + FastAPI + Vue 3；旧 Java/MySQL 仅为未落地历史基线）"),
    "3": ("2.3 表 3；3.2 R-PL-02—R-PL-04；附录 A.1", "已实现（向下取整，切分和=总计划）"),
    "4": ("2.3 表 2；R-PL-01", "已实现（school 约束 ck_school_batch / ck_school_zz；P-04）"),
    "5": ("2.3 表 3；R-PL-01", "已实现（ck_school_type / ck_school_batch）"),
    "6": ("2.3 表 3；R-PL-06、R-PL-09；5.3 表 23", "已实现（批次上限 1/3/6/6 由应用层与 P-05 校验；uk_plan）"),
    "7": ("3.2；R-GR-01、R-PL-07", "已实现（K=⌈(G1−L)/Δ⌉ 参数化；门线由 effective_ctrl 计算）"),
    "8": ("3.2；R-GR-02—R-GR-04；附录 A.2/A.3", "已实现（总分等值同梯度；末档覆盖至 L）"),
    "9": ("3.3；R-ZZ-01—R-ZZ-07", "已实现（field 自招排名唯一；一批单循环）"),
    "10": ("3.4；R-TD-01—R-TD-07", "已实现（四批串行；二至四批三重循环；单条 SQL_ROUND）"),
    "11": ("3.4；R-TD-04、R-TD-05", "已实现（二批按初中子计划隔离名额）"),
    "12": ("3.5；R-TF-01—R-TF-05；5.7", "已实现（uk_stu_tie 复核；txt/seed 生成已由 gen_bigdata 落地，R-TF-02）"),
    "13": ("3.6；R-JZ-01—R-JZ-07；附录 A.4", "已实现（二批后三批前一次结转；幂等；第四批不结转）"),
    "14": ("3.1、3.6；R-PL-08、R-TD-11", "已实现（净有效名额=初始+调入−调出；C4 守恒）"),
    "15": ("5.3 表 23；02 V2.0 图 1/图 2", "已实现（10 表、3 视图、25 外键、15 索引；qc_all P01—P02）"),
    "16": ("5.1—5.2；F-01—F-18、F-20；表 21/表 22", "已实现（45 路径/62 操作；12 视图；F-19 可选未实现）"),
    "17": ("3.7；R-TJ-01—R-TJ-05；8.3", "已实现（最低分与末位分列，最低分另列同分序号）"),
    "18": ("4.4 UC-15；附录 C.1/C.3；表 26 S05", "已实现（预置 S05_ADJUST、S03_RESCUE，复制实验库重跑）"),
    "19": ("6.2 表 29/表 30；7.1 D-20；附录 C", "已实现（16 考生/2 初中/4 高中/11 计划/34 初始名额；每计划 1—6 人与 1—3 人差异列 Q4）"),
    "20": ("5.6 表 26；5.4 表 24；R-YX-06", "已实现（S00—S12 全覆盖；C1—C5 7 条断言）"),
    "21": ("5.6 S00；8.3；tests/test_s00_gold.py", "已实现（S00 金标准）"),
    "22": ("2.6 表 6；7.1 表 34", "已实现（源码、设计报告、测试材料、部署文件入库；演示脚本与个人说明待 Q3）"),
    "23": ("5.6 表 26", "已实现（S00—S12；原 V1 表号误写已修正为表 26）"),
    "24": ("第 8 章", "已完成（按实际代码、快照与 SQL 重核；附录 B 仅教学改写）"),
    "25": ("6.8；docs/四角色互审.md、docs/04_系统架构与代码实现_提示词.md", "已执行（AI 边界与使用记录；附录 D 签署待 Q2）"),
}
for r in t35.rows[1:]:
    key = r.cells[0].text.strip().split(".")[0].strip()
    loc, st = t35_map[key]
    if "有效计划数" in r.cells[1].text:
        set_cell_text(r.cells[1], "净有效名额 = 初始 + 调入 − 调出；三、四批余缺不互转")
    set_cell_text(r.cells[2], loc)
    set_cell_text(r.cells[3], st)
set_col_widths(t35, [0.7, 5.0, 3.3, 7.0])

# 表36 评分项映射（5 列：评价项目|权重|评审关注|本阶段动作|证据位置）
t36 = tables[36]
assert len(t36.rows) == 6 and len(t36.columns) == 5
set_cell_text(t36.rows[0].cells[4], "证据位置（章节 / 表号 / 文件）")
t36_data = {
    "业务与录取正确性": (
        "72 条规则逐条给出落点（表 7—表 15 第 5 列）；三重循环与二批后一次结转写清时点；原因码与判定顺序齐全",
        "第 3 章表 7—表 15、5.5 表 25、第 8 章 8.1—8.5、tests/、02 V2.0 第 5 章",
    ),
    "测试与验证": (
        "S00 金标准 + S01—S12 全覆盖；人工预期先落盘并带时间戳；边界、异常与重跑一致性可复跑",
        "5.6 表 26、5.4 表 24、附录 B（教学改写）、tests/test_scenarios.py、tests/test_s00_gold.py、scripts/compare_expect.py、rerun_check.py、qc_all.py",
    ),
    "需求建模与系统设计": (
        "范围与假设、18 个用例、10 类实体与三视图、现行技术栈与部署方式与代码一致",
        "第 2 章、第 4 章（图 1、表 16—表 20）、5.3 表 23、5.7 表 27、docs/diagrams/er_model_*.png",
    ),
    "功能完成与运行质量": (
        "功能与界面按实测回写（45 路径/62 操作、12 视图）；快照与版本、重跑与重置、压测与容器复验有证据",
        "5.1 表 21、5.2 表 22、5.4 表 24、5.7 表 27、docs/压测报告.md、docs/验收记录.md",
    ),
    "协作与报告检查": (
        "角色与贡献基线、Git 规范、DoD、风险状态与材料清单完整；待确认项单列（Q1—Q4）",
        "6.1—6.4 表 28—表 32、7.1 表 34、附录 D、docs/四角色互审.md",
    ),
}
for r in t36.rows[1:]:
    name = r.cells[0].text.strip()
    assert name in t36_data, name
    act, evtxt = t36_data[name]
    set_cell_text(r.cells[3], act)
    set_cell_text(r.cells[4], evtxt)
set_col_widths(t36, [2.8, 0.9, 4.3, 3.6, 4.4])

# ==================================================================== 附录 A：表 A.4（净有效口径）
t40 = tables[40]
rows40 = [
    ("一批 自主招生", "H2 自招", "40", "0", "4", "36", "36", "0"),
    ("二批 初中甲", "H2 初中甲", "80", "0", "2", "78", "78", "0"),
    ("二批 初中乙", "H2 初中乙", "70", "0", "0", "70", "70", "0"),
    ("二批 初中丙", "H2 初中丙", "50", "0", "5", "45", "45", "0"),
    ("二批小计", "—", "200", "0", "7", "193", "193", "0"),
    ("结转（一批 4 + 二批 7 → 三批）", "H2 三批", "—", "11", "11", "—", "—", "—"),
    ("三批 统招（结转后）", "H2 三批", "160", "11", "0", "171", "168", "3"),
    ("合计", "—", "400", "11", "11", "400", "397", "3"),
]
fill_table(t40, ["步骤", "计划 / 来源", "初始", "调入", "调出", "净有效名额", "已录取", "净余额"], rows40, [2.4, 2.6, 1.3, 1.3, 1.3, 2.3, 2.0, 2.0])

# ==================================================================== 附录 B：表 B.3？表41 案例来源说明
t41 = tables[41]
assert len(t41.rows) == 7 and len(t41.columns) == 5
ensure_cols(t41, 6)
set_cell_text(t41.rows[0].cells[5], "来源说明")
for r in t41.rows[1:]:
    set_cell_text(r.cells[5], "教学改写 / 非真实政策；转引自任务书附录 B，无公开来源，待核对（Q2）")
set_col_widths(t41, [1.2, 3.6, 4.4, 3.2, 1.5, 2.1])

# ==================================================================== 附录 C：表42 滑档案例实验设计
t42 = tables[42]
assert len(t42.rows) == 4 and len(t42.columns) == 4
rows42 = [
    ("E1", "调整志愿使目标生由滑档转为录取",
     "以 S05 为目标生（715 分，三批 B 志愿 2 被同梯度 S06 的 710 分志愿 1 先占，三批记 N-07，四批 C 录取；S05_ADJUST 将三批 B 提至志愿 1 后三批 B 录取）。记录调整前后的各志愿结论、原因码、目标学校×批次最低分/末位，以及受影响考生清单。",
     "批次线变化：B 三批 695→700（末位 S09 695 改为 S08 700），C 四批 685→680（末位 S19 685 改为 S20 680）；受影响 11 人；主库不变，实验库 data/experiments/ 保留"),
    ("E2", "同梯度低分先录、高分后落的机制复现",
     "S06（710 分）三批志愿 1 为 B，先于 S05（715 分）的三批志愿 2 占满 B 名额，S05 该志愿记 N-07。记录两人的（batch, grad, vol）、计划 seq_no、末位考生，对照 S06 被录取与 S05 后续志愿的结论。",
     "S06 三批 B 志愿 1 录取（N-09）；S05 三批 B 志愿 2 记 N-07 并按志愿 3、四批顺序检索；与 E1 同一份实验数据，证据见 docs/滑档案例.md"),
    ("E3", "全批滑档（无保底志愿）",
     "S03（725 分）只填三批 A 志愿 1；同梯度 S01（735 分）同轮先占 A 的 1 个名额，S03 记 N-08，且四批无志愿，四批结束仍未录取；S03_RESCUE 增加三批 B 志愿 2 后在三批 B 被录取。",
     "S03 最终原因 N-08（三批 A 志愿 1 同轮竞争淘汰）；S03_RESCUE 受影响 5 人；预置 S03_RESCUE 与 S05_ADJUST 均在 /api/experiments/presets"),
    ("R1", "预置实验 S05_ADJUST 的操作与校验",
     "系统复制实验库到 data/experiments/exp_{uuid}/exp.db，只改 S05 的三批志愿顺序并重算 data_hash，校验 E-VAL-001 后完整重跑四批；主库与基准运行不变。",
     "POST /api/experiments/presets/S05_ADJUST；受影响 11 人；报告含 experiment_id、data_hash、调整前后双栏与结论"),
    ("R2", "预置实验 S03_RESCUE 的操作与校验",
     "同一流程为 S03 增补三批 B 志愿 2 后重跑；校验新增志愿合法（B 为第三批高中、有接收批次、学校启用），原志愿保留。",
     "POST /api/experiments/presets/S03_RESCUE；受影响 5 人；主库不变；结果写入 data/experiments/report_{exp_id}.json"),
]
fill_table(t42, ["编号", "实验目的", "操作与对比数据", "预期结果与结论"], rows42, [2.5, 5.7, 4.0, 3.8])

# 附录 C 数据规模句已在正文段落替换中回写（P237），此处不再重复修改。

# ==================================================================== 附录 E 修订对照表
e_heading = clone_par_after_tbl(tables[44], paras[239], "附录E 修订对照表（V1.0→V2.0）")
e_heading.paragraph_format.page_break_before = True
e_intro = clone_par_after(e_heading, paras[240], "本附录只记录 V1.0→V2.0 的改动，不改变原规则编号与条文本意；正文、表格与图题全部使用默认黑色字体，无蓝色或其他彩色标注。依据均指向当前仓库文件、函数、规则编号或命令输出；跨文件差异同时见 3.10 表 15 后的差异处理段与第 5 章对应表。")
e_cap = clone_par_after(e_intro, paras[241], "表E.1 V1.0→V2.0 修订对照表")

e_rows = [
    ("1", "文档信息表（T0）、页眉", "版本 V1.0、日期 2026-12-08，页眉为空", "版本 V2.0、日期 2026-12-21，页眉写入 V2.0 与基线编号 GZ-ZK-SRS-001", "用户要求；本文档封面信息表；页眉实测"),
    ("2", "1.5 节（P28）", "仅说明 V1.0 冻结规则", "补版本记录与 V1.0→V2.0 改动摘要；规则基线不变、差异按设计→实现→依据回写", "任务书要求；本文档 1.5；阶段三变更说明第 9—13 节"),
    ("3", "1.4 参考文件（P20—P26）", "仅前缀文档与任务书", "新增（7）—（12）：02 V2.0、03、04、阶段三变更说明/验收/压测/滑档/互审、README 与源码测试现场；任务书原件未入库标 Q2", "仓库 docs/ 与 README.md 实际清单"),
    ("4", "1.1—1.3、2.1—2.2 正文", "旧口径与旧示例（如越秀数字、TC-S00）", "按 15 万实测与 S00/S05 等现行场景回写；删除无出处的现实数字与旧测试号", "docs/压测报告.md、docs/滑档案例.md、tests/test_s00_gold.py"),
    ("5", "表 1 术语", "V1.0 的“有效计划数”与“运行快照/数据版本”混用", "改为“净有效名额（初始+调入−调出）”；拆分“数据版本”与“运行快照与进度”；新增分批续跑、数据哈希、门线三条", "schema v_plan_quota/transfer_log；engine/batch.py:effective_ctrl；阶段三变更说明第 12 节"),
    ("6", "表 3 符号", "列宽与现行公式匹配但未含 K 说明", "保留符号，列宽重排；K=⌈(G1−L)/Δ⌉ 与 effective_ctrl 口径在第 3 章一致", "engine/candidate.py:validate_params；表 8"),
    ("7", "表 4 做与不做", "未列续跑、快照、重置、导入校验等能力", "补范围内现行能力（scope 0—4/续跑、快照回看、重跑、重置、导入 V-01—V-08、预检、7 类导出、实验）；范围外明确 R-YX-08/F-19 未实现与不做项", "backend OpenAPI 45 路径/62 操作；frontend 12 视图；engine/、scripts/"),
    ("8", "表 5 假设与待确认项", "假设未关闭、结论与落点缺失", "A1—A10 全部写“已关闭”并给结论与代码/测试落点；Q1—Q4 单列“待确认”（姓名学号、任务书/附录 B/附录 D、独立新机、1—6 与 1—3 差异）", "schema、engine、tests、docs/验收记录.md、tests/expect/manual_expect_v1.json"),
    ("9", "表 6 交付物", "交付物清单与实际不符", "逐项对齐：01 V2.0、02 V2.0、03、04、schema、engine、backend、frontend、tests、scripts、压测/验收/部署；独立 XLSX 追溯矩阵未实现、演示脚本与个人说明待 Q3", "仓库文件清单；docs/验收记录.md；docs/04"),
    ("10", "表 7—表 15 规则清单", "4 列，无实现与测试落点；少数条文与实现不一致", "保留 72 条编号；新增第 5 列“系统落点（实现与测试证据）”；改写 R-PL-07/08/10、R-GR-06、R-TD-01/02/03/04/08/12、R-JZ-01/05/06、R-TJ-06/08、R-YX-01—06/08、R-JY-01—04 等差异条并按“设计→实现→依据”写明", "sql/schema.sql、engine/ 7 模块、backend/app、tests/、阶段三变更说明第 9—13 节"),
    ("11", "表 15 后差异处理段（新增段落）", "无", "汇总 7 类差异：门线 effective_ctrl、净口径、续跑与运行粒度、重置与状态 4 保留、预检 P-01—P-12 与回滚、bid_log 只记决策点、未实现/待确认", "engine/batch.py:effective_ctrl/continue_run/rerun；engine/transfer.py；engine/reason.py；backend run_service.reset"),
    ("12", "图 1 与图题", "旧用例图 16 个用例", "PlantUML 重绘（01_usecase.puml/.png）：3 参与者、18 用例（新增 UC-17 分批续跑、UC-18 重置运行数据与快照备份），与表 16 名称编号逐项一致；图下加 4 行“这张图约束了什么”", "docs/diagrams/01_usecase.puml；表 16；backend run_service.reset、engine/batch.py:continue_run"),
    ("13", "表 16 用例清单", "16 个用例（UC-01—UC-16）", "保留原 16 行；续号新增 UC-17（P1、F-09/F-17、R-YX-02/03/06、R-JZ-03）与 UC-18（P1、F-17、R-YX-03/04、R-JZ-05），名称与图 1 一致", "docs/diagrams/01_usecase.puml；frontend Console.vue、System.vue；engine/batch.py:continue_run"),
    ("14", "表 17 UC-09 执行批次投档", "理想流程，未写 scope、预检、回滚", "写清 scope 0—4、预检 P-01—P-12、一批单循环与二至四批三重循环、二批后一次结转、C1—C5、阻塞/断言失败置 3 并删本次三表、成功落快照、409 E-CONFLICT", "engine/batch.py:execute/_run_scope_loop；engine/check.py:verify；tests/test_precheck_reason_rerun.py、test_check_negative.py"),
    ("15", "表 18 UC-10 执行名额结转", "简略", "写清仅 batch3 目标、按校分组、来源 (batch,plan_id) 升序、remain>0、INSERT OR IGNORE 幂等、TRANS 日志字段（grad=0、vol=0、quota before/after 目标）及小集 5 笔 7 名额", "engine/transfer.py:run_transfer；tests/test_smallset_engine.py::test_transfer_group_order_and_repeated_execution"),
    ("16", "表 19 UC-12 查询轨迹", "未写证据来源与空值边界", "写清只读快照打开、逐志愿 conclusion/reason/seq/quota/evidence；无日志 derived 且 quota 为 null；录取后 EXITED/N-09；未录 final_reason=judge；作废考生 null；无单考生轨迹导出", "backend query_service.student_track；engine/reason.py:_derive_reason；backend/tests/test_queries.py"),
    ("17", "表 20 UC-15 滑档对照实验", "简略", "写清复制库到 data/experiments/exp_{uuid}/exp.db、仅改目标生志愿并重算 data_hash、E-VAL-001 七项校验、完整重跑、对比与报告；主库不变；预置 S05_ADJUST/S03_RESCUE", "backend experiment_service.py；backend/tests/test_experiments.py；docs/滑档案例.md"),
    ("18", "表 21 功能清单", "模块与路由为旧描述", "按 backend 实测 45 路径/62 操作回写 F-01—F-20；F-09 并 UC-17、F-17 并 UC-18；F-12 单列；F-19 未实现；F-20 系统级", "backend OpenAPI（2026-12-21）；frontend 12 视图；scripts/；README"),
    ("19", "表 22 主要页面 + 表后核对段", "10 视图，路由与操作不符", "按 router/views 重写 12 视图 12 业务路由；补 Console 续跑、System 二次确认重置、RunDetail 失败重跑、Runs 快照标记；注明 docs/04 记录 43/60 为旧时点，实测 45/62", "frontend/src/router/index.ts、views/*.vue；backend OpenAPI 实测；表后核对段"),
    ("20", "表 23 核心实体 + 表后视图口径段", "旧字段/约束，缺生成列与视图", "改为与 schema 一致的 10 表（字段类型、主外键、唯一键、junior_key 生成列、关键 CHECK 与约束名、status 说明）；表后补 v_plan_quota、v_bid_detail、v_result_summary 三视图口径", "sql/schema.sql；docs/02 V2.0 3.3—3.6"),
    ("21", "表 24 非功能需求", "无证据的目标值", "改为“类别|目标值|实测值|证据”9 行：15 万预检 16.0 s/264.9 s/11054 轮/90000 录取/C1—C5 7/7；rerun_check 四类一致；179 passed；12 视图与 45/62；Docker D-06；公式中和", "docs/压测报告.md、scripts/rerun_check.py、scripts/qc_all.py、2026-12-21 实跑输出"),
    ("22", "表 25 原因码", "判定条件与优先级不完整", "N-01—N-10 编号不变；按 engine/reason.py:judge 顺序写判定、层级与落点（N-09 首判、N-01 优先于排名类、N-05/06 先于 N-02、N-07/08 以 filled 比较、N-10 兜底不可达）", "engine/reason.py:judge/_judge_ctx/_plan_of/_filled_round/_derive_reason"),
    ("23", "表 26 必测场景", "未标当前状态与证据", "新增“当前状态/证据位置与验证方式”两列；S00—S12 全部“已覆盖”，写明 manual_expect_v1/s01—s07、test_scenarios、test_s00_gold、tests/fixtures/s11、rerun_check", "tests/、tests/expect/、backend/tests/test_imports.py、scripts/rerun_check.py"),
    ("24", "表 27 技术选型", "旧基线 Java/MySQL/MyBatis", "改为现行栈：Python 3.12.14、Node 22、SQLite 3.53.1、FastAPI 0.165.2 + Pydantic 2.14.4 + Uvicorn 0.56.0、Vue 3.5/TS 5.7/Vite 6/Element Plus 2.9/ECharts 5.6/Pinia 3、pytest 9.2.0、Docker Compose + Nginx、Git（tag 未打）", "requirements.txt、backend/requirements.txt、frontend/package.json、deploy/、README.md、OpenAPI 实测"),
    ("25", "表 29 周计划", "仅计划排期，无实际状态", "保留 W1—W6 历史排期原文，新增“实施状态与证据”列：W1—W6 已实现，W6 的独立新机与演示脚本 Q3 待确认", "docs/验收记录.md、docs/02 V2.0、scripts/qc_all.py、docs/压测报告.md"),
    ("26", "表 30 里程碑", "无实施状态", "新增实施状态列：MS1—MS7 已实现（MS3 注明 1—6 与 1—3 差异列 Q4、MS7 独立新机 Q3），MS8 待确认（签署与演示材料）", "tests/expect/manual_expect_v1.json、docs/验收记录.md、表 5 Q3/Q4"),
    ("27", "图 3 与图题", "旧甘特图", "PlantUML @startsalt 重绘（01_gantt.puml/.png）：W1—W6 周次与 MS1—MS8 名称/日期与表 29/表 30 一致；图下补 4 行约束说明", "docs/diagrams/01_gantt.puml；表 29、表 30"),
    ("28", "表 31 Git 规范", "标签行写“计划打标签”", "仅改“标签”行为现状：当前 git tag 为空、答辩前按交付提交补 v1.0、远程链接未核实；不追溯改历史", "git tag / git log 实测（2026-12-21）"),
    ("29", "表 32 完成定义", "旧 DoD 无实测", "按实际门槛与证据重写 4 阶段：72 规则落点/18 用例、S00+S01—S12、C1—C5 7/7、163 passed、qc_all 13 项 PASS、Docker D-06；待确认项指向 Q1—Q3", "2026-12-21 pytest/qc_all 实跑、docs/验收记录.md"),
    ("30", "表 33 风险登记册", "无当前状态列", "保留 13 项历史，新增当前状态与依据：7 项已关闭、6 项已应对（RSK-06/08/09/11/12/13 给依据与待办）", "表 5、tests/、docs/压测报告.md、docs/四角色互审.md、docs/验收记录.md"),
    ("31", "表 34 检查材料", "仅 D-01—D-12 且状态不全", "更新 D-01—D-12 状态并续号 D-13—D-24（02 V2、03、04、schema、engine、backend、frontend、tests、scripts、压测验收、deploy、图源与构建脚本）；D-02 独立 XLSX 未实现、D-04/D-08/D-12 待确认", "仓库文件清单；docs/、sql/、engine/、backend/、frontend/、tests/、scripts/、deploy/"),
    ("32", "表 35 任务书要求对照", "落实位置错位、状态含糊；第 23 行误写“表 12”", "逐条修正为真实章节号/表号：表 23、表 27、表 26、表 34、第 8 章等；状态标“已实现/未实现/待确认”，F-19 可选未实现、Q4 差异保留", "本文档目录与表题；表 21、表 27；表 5"),
    ("33", "表 36 评分项映射", "证据列为旧章节号", "按评分项给真实章节号/表号/文件：表 7—15、表 25、表 26、表 23、表 27、表 21/22、表 34、压测报告、验收记录、四角色互审", "本文档表题；docs/压测报告.md、docs/四角色互审.md"),
    ("34", "第 8 章 8.1—8.5（P164—P214）", "部分结论无依据或示例过期", "按“结论→依据（规则编号/文件：函数/数据）→反例”重核；8.3 用 v_result_summary 最低分/末位与 S00 数据；8.4 说明同梯度志愿优先、跨梯度梯度优先与 SQL_ROUND 排序（总分 DESC、同分序号 ASC、考生编号 ASC）；8.5 倒挂用实测 5 行（+80/+112/+37/+9/+47）", "engine/candidate.py:SQL_ROUND；schema v_result_summary；data/zk_sim.db 实测；docs/滑档案例.md"),
    ("35", "附录 A 表 A.4", "“转入/有效/剩余”毛口径", "改为 8 列净口径（初始/调入/调出/净有效/已录取/净余额）：自主招生 40→36、二批小计 200−7=193、结转 11、三批 160+11=171 录 168 余 3、合计 400/11/11/400/397/3", "schema v_plan_quota；表 A.4；manual_expect_v1.json；C4 守恒"),
    ("36", "附录 B 表 B.1", "案例未标来源", "新增“来源说明”列：6 条统一标“教学改写 / 非真实政策；转引自任务书附录 B，无公开来源，待核对（Q2）”", "任务书原件未入库；表 5 Q2；附录 B 正文"),
    ("37", "附录 C 表 C.1 与 P237", "仅 4 行抽象要求；小集写“每计划 1—3 人”", "扩为 E1/E2/E3/R1/R2 五行，写明 S05 715→S05_ADJUST、S06 710、S03 725→S03_RESCUE、受影响 11/5 人、B 三批 695→700、C 四批 685→680；P237 按实测 16/11/34/70 回写并注 Q4；补 C.2 15 万参数与 C.3 压测结论", "docs/滑档案例.md、tests/expect/manual_expect_v1.json、scripts/gen_bigdata.py、docs/压测报告.md"),
    ("38", "附录 D、图题与全局字体", "附录 D 无待确认说明；模板局部彩色字", "附录 D 表 D.1/D.2 保留空白模板并写明不得代签（Q2）；图 2 与图题重绘为主流程与三重循环（01_main_flow）；全文删除 rPr 颜色与高亮，正文/表格/图题默认黑色，仅在附录 E 留痕", "docs/diagrams/01_main_flow.puml；python-docx XML 去色核查；用户要求“不做彩色标注”"),
]

e_tbl_el = copy.deepcopy(tables[35]._tbl)
e_cap._p.addnext(e_tbl_el)
e_tbl = Table(e_tbl_el, doc._body)
fill_table(
    e_tbl,
    ["序号", "章节 / 表号 / 图号 / 编号", "原文（摘要）", "改后（摘要）", "依据（文件：函数 / 规则编号 / 命令输出）"],
    e_rows,
    [1.1, 2.7, 3.5, 4.4, 4.3],
)

# ==================================================================== 全局去色（仅字体颜色/高亮，保留表头底色与边框）
def strip_font_colors(root):
    removed = 0
    for rpr in root.iter(qn("w:rPr")):
        for tag in ("w:color", "w:highlight", "w:shd"):
            for el in list(rpr.findall(qn(tag))):
                rpr.remove(el)
                removed += 1
    return removed

n_color = strip_font_colors(doc.element)
n_color += strip_font_colors(doc.styles.element)
for s in doc.sections:
    for part in (s.header, s.footer, s.first_page_header, s.first_page_footer):
        try:
            n_color += strip_font_colors(part._element)
        except Exception:
            pass

doc.save(str(OUT))
print(f"saved: {OUT}")
print(f"tables={len(doc.tables)} paragraphs={len(doc.paragraphs)} colors_removed={n_color}")
print(f"appendixE_rows={len(e_rows)} total_revisions={len(e_rows)}")