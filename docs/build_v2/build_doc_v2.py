# -*- coding: utf-8 -*-
"""由 V1.0 生成 V2.0《建模与预测试阶段说明书》：按现完成系统回写，改动处蓝色标注。

不动 V1.0 原文件；读取 V1.0 作样式模板，另存 V2.0。
运行：python docs/build_v2/build_doc_v2.py
"""
import copy
import os

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, RGBColor
from docx.table import Table
from docx.text.paragraph import Paragraph

ROOT = r"D:\VScode项目\SoftwareSystemDevelopPractice"
SRC = os.path.join(ROOT, "docs", "02_建模与预测试阶段说明书_V1.0.docx")
OUT = os.environ.get("V2_OUT") or os.path.join(ROOT, "docs", "02_建模与预测试阶段说明书_V2.0.docx")
DIAG = os.path.join(ROOT, "docs", "diagrams")
BLUE_HEX = "0000FF"
BLUE = RGBColor(0, 0, 255)

doc = Document(SRC)
body = doc.element.body
P = list(doc.paragraphs)
T = list(doc.tables)


# ---------------------------------------------------------------- 基础工具
def _mark_run(r_el):
    rpr = r_el.find(qn("w:rPr"))
    if rpr is None:
        rpr = OxmlElement("w:rPr")
        r_el.insert(0, rpr)
    col = rpr.find(qn("w:color"))
    if col is None:
        col = OxmlElement("w:color")
        rpr.append(col)
    col.set(qn("w:val"), BLUE_HEX)
    for a in list(col.attrib):
        if a != qn("w:val"):
            del col.attrib[a]


def _rewrite_p(p_el, text, blue=True):
    """把段落改写为单 run 文本，保留 pPr 与首个 run 的 rPr，颜色标蓝。"""
    ppr = p_el.find(qn("w:pPr"))
    tmpl_rpr = None
    for ch in list(p_el):
        if ch.tag == qn("w:r"):
            rpr = ch.find(qn("w:rPr"))
            if rpr is not None:
                tmpl_rpr = copy.deepcopy(rpr)
            break
    for ch in list(p_el):
        if ch is not ppr:
            p_el.remove(ch)
    r = OxmlElement("w:r")
    if tmpl_rpr is not None:
        r.append(copy.deepcopy(tmpl_rpr))
    if blue:
        _mark_run(r)
    t = OxmlElement("w:t")
    t.set(qn("xml:space"), "preserve")
    t.text = text
    r.append(t)
    p_el.append(r)
    return p_el


def set_par(i, text):
    _rewrite_p(P[i]._p, text)


def set_cell(tbl, r, c, text):
    cell = tbl.rows[r].cells[c]
    ps = cell._tc.findall(qn("w:p"))
    for p in ps[1:]:
        cell._tc.remove(p)
    _rewrite_p(cell.paragraphs[0]._p, text)


def fill_row(tbl, row_idx, values):
    for c, v in enumerate(values):
        set_cell(tbl, row_idx, c, v)


def add_row(tbl, src_idx):
    tr = copy.deepcopy(tbl.rows[src_idx]._tr)
    tbl._tbl.append(tr)
    return len(tbl.rows) - 1


def set_code(tbl, text):
    cell = tbl.cell(0, 0)
    tc = cell._tc
    ps = tc.findall(qn("w:p"))
    tmpl = copy.deepcopy(ps[0])
    for p in ps:
        tc.remove(p)
    for line in text.strip("\n").split("\n"):
        np = copy.deepcopy(tmpl)
        _rewrite_p(np, line if line.strip() else " ", True)
        tc.append(np)


def clear_runs(par):
    for r in list(par.runs):
        r._r.getparent().remove(r._r)


# ================================================================ 第 1 章
# ---- 文档信息表 T0
set_cell(T[0], 3, 1, "V2.0  按现完成系统回写（可评审）")
set_cell(T[0], 10, 1, "2026 年 12 月 21 日")

# ---- 术语表 T1：追加 4 行
terms = [
    ("分批续跑", "以新运行号承接前序运行已完成批次、单步执行下一批（scope ∈ {2,3,4}）的运行方式；继承前序明细并重建账本（engine.batch.continue_run，R-YX-02）。"),
    ("输入快照", "每次运行开始前冻结的数据副本 input_run_{run_id}.db 及同名元数据；运行只认输入快照，不认“当前数据库长什么样”。"),
    ("运行快照与进度", "运行成功后冻结的 run_{run_id}.db（历史回看用，open_run_conn 读取）与独立于事务、节流写入的 progress_{run_id}.json 进度文件。"),
    ("数据哈希", "sys_version.data_hash：按（年度，版本）对全量输入重算的 SHA-256；预检 P-12 只警告，重跑与续跑时严格校验，不一致拒绝（409 E-RUN-HASH）。"),
]
for term, mean in terms:
    ri = add_row(T[1], len(T[1].rows) - 1)
    set_cell(T[1], ri, 0, term)
    set_cell(T[1], ri, 1, mean)

# ---- 正文 1.1 / 1.5
set_par(12, "四项要求在本文件里的落点很明确：ER 图与关系清单在第 2 章；十张表的完整字段、索引、外键与建表脚本在第 3 章；九段伪代码（代码 4-1—4-9）在第 4 章；一套 16 人的小数据集和它的全轮次人工推演在第 5 章。第 5 章的每一个数字都是人先算出来、再用独立脚本复核过的，不是拿程序结果反过来当预期。")
set_par(25, "相对 V1.0 完整版，V2.0 以已完成的系统（engine/、backend/app/、sql/schema.sql、tests/）为唯一事实来源逐节回写：保留七章骨架与表、图、代码编号体例，凡与现行实现不符的文字、表格、伪代码、图、数字、状态一律按系统实际改写，系统已具备而旧稿未写的补入对应章节；全部改动统一用黑色正文，并汇总于附录 A。")
set_par(26, "表3 V1.0 到 V2.0 的改动清单")

# ---- 表3：改写为 V1.0→V2.0 改动清单（9 条数据行）
t3_rows = [
    ("项目", "V1.0 完整版", "V2.0 按系统回写", "变化性质"),
    ("ER 图", "两子图，十二条关系，plan 带 parent_id 自关联", "两子图（a 主数据与计划 / b 运行与结果）重绘；去掉 plan 自关联；补 R13 溯源（sim_run.rerun_of）、R14 版本限定（(year,ver)→sys_version），共十四条关系", "重绘 + 补充"),
    ("表结构说明", "sys_version 控制线按批次门槛；param_json 含志愿上限；bid_log 记全部动作", "ctrl_b1—b4 仅兼容保留；param_json = L/G1/STEP/K/CTRL + continue_from/completed_batches；bid_log 只记 ADMIT/REJECT/TRANS 三类决策点", "修正"),
    ("梯度与控制线", "固定 4 档；各批控制线抬高门槛", "参数化档数 K=⌈(G1−L)/Δ⌉，档数 K+1，末档下限 L；门线 = max(L, plan.ctrl_line)（一、二批），三、四批取 L（engine.batch.effective_ctrl）", "重写"),
    ("伪代码", "八段（代码 4-1—4-8）", "九段（代码 4-1—4-9）：4-1—4-8 按 execute / _run_scope_loop / fetch_round_candidates / judge / rerun 等实际函数重写；新增 4-9 continue_run", "重写 + 新增"),
    ("核心流程与状态", "理想伪代码；安全重置置 4 中止后重跑", "补 continue_run 分批续跑、status 0—3（4 保留，D-05）、预检阻塞/断言失败置 3 并按运行回滚、POST /api/runs/reset 备份后清空", "重写"),
    ("插图", "2 张（ER 图、主循环图）", "4 张：图1 ER（两子图）、图2 投档主循环、图3 分批续跑流程、图4 sim_run 状态流转；图源 docs/diagrams/*.puml 渲染", "重绘 + 新增"),
    ("阶段三能力", "未写", "补写 scope_batch 0—4、输入快照 input_run_{run_id}.db 与 data/run_snapshots 历史回看、重跑与幂等、统一净有效口径（booked_remain/actual_remain 别名）、judge_many、bid_log 边界", "补充"),
    ("场景覆盖与实测", "S03、S11 暂未补；阶段二举证十个", "tests/expect/ 含 manual_expect_v1 及 s01/s02/s03/s04/s07，S11 在 tests/fixtures/s11 + tests/test_s11_dirty_import.py，S00—S12 全覆盖；pytest 163 passed、tests_qa 16 passed、qc_all 13 项 PASS", "更新"),
]
# T[3] 现为表头 + 8 条数据（共 9 行）；补 1 行后逐行写入 9 条数据
while len(T[3].rows) < len(t3_rows):
    add_row(T[3], len(T[3].rows) - 1)
for i, vals in enumerate(t3_rows):
    fill_row(T[3], i, vals)

# ---- 表2、表47 周计划、5.14 节标题同步新口径（旧口径清零）
set_cell(T[2], 1, 2, "两子图（a 主数据与计划 / b 运行与结果）、十类实体、十四条关系（R1—R14）、主键与唯一键、关键建模决策（见 2.3—2.5 节）")
set_cell(T[2], 3, 2, "九段伪代码（代码 4-1—4-9），覆盖预检、四批投档、结转、汇总、重跑与分批续跑")
set_cell(T[59], 5, 2, "九段伪代码（代码 4-1—4-9）；候选集 SQL 与索引验证")
set_par(239, "5.14  专项小例与覆盖补强")
set_par(244, "6.1  阶段二分工")
set_par(250, "表46 阶段二周计划")

# ================================================================ 第 2 章
set_par(34, "图 1 分成两个子图，原因是十张表放在一张图上会挤成一团，评审时看不清关系。子图 a 是主数据与计划，回答“数据从哪来”；子图 b 是运行与结果，回答“跑完之后东西存哪”。子图 b 以存根形式重复画出 sys_version 与 plan，分别对应 R11 引用与 R12 落到两条外键；sim_run.rerun_of 的自引用（R13）表示重跑或分批续跑的前序运行。")
set_par(36, "图1 系统 ER 图（a 主数据与计划；b 运行与结果）")
set_par(40, "十四条关系（R1—R14）都落到具体外键上，没有那种“画着好看但代码里没实现”的连线。评审最常问的是图中几条标着“1:N”的线分别是什么意思，所以这张表把两端实体、基数、外键字段和规则依据一次写全；R13、R14 是阶段三回写时补入的两条：前者是 sim_run 的自引用（rerun_of → run_id，仅用于溯源），后者是 student、plan 以（year, ver）复合外键指向 sys_version 的版本限定。")
set_par(42, "容易混的是 R1、R3、R7 三条线，它们都从 school 出发，但方向不同：R1 是初中指向考生，说的是“这名考生属于哪个初中”；R3 是高中指向计划，说的是“这所高中开了几个计划”；R7 是高中被志愿指向，说的是“这个志愿报的是哪所高中”。三条线共用一张学校表，字段不同，语义不能互换。admission.student_id、bid_log.student_id/plan_id、transfer_log.school_id/from_plan_id/to_plan_id 属于 R8—R10 的明细引用列，不另计关系；plan.parent_id 自引用仅作历史兼容（恒为空、写入拒绝非空），不构成业务关系。")
# 表5：追加 R13 / R14
r13 = add_row(T[5], len(T[5].rows) - 1)
fill_row(T[5], r13, ["R13", "溯源", "运行—运行（自引用）", "N:1", "sim_run.rerun_of → sim_run.run_id", "R-YX-02、R-YX-05"])
r14 = add_row(T[5], len(T[5].rows) - 1)
fill_row(T[5], r14, ["R14", "版本限定", "年度版本—考生 / 招生计划", "1:N / 1:N", "student.(year, ver)、plan.(year, ver) → sys_version.(year, ver)", "R-YX-02"])
# 图 1：替换为两张新渲染的子图
p37 = P[37]
clear_runs(p37)
p37.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = p37.add_run()
r.add_picture(os.path.join(DIAG, "er_model_main.png"), width=Cm(15.4))
p37.add_run().add_break()
p37.add_run().add_picture(os.path.join(DIAG, "er_model_run.png"), width=Cm(15.4))

# ================================================================ 第 3 章
set_par(67, "一次导入生成一个版本；同一数据库只保留一个数据版本的完整口径，需要切换版本时使用独立数据库文件，避免跨版本混写（R-YX-02）；运行只引用版本号，不引用当前库状态。L、G1、Δ、K 由 engine.candidate.validate_params 校验（L>0、G1>L、Δ>0、K=⌈(G1−L)/Δ⌉）后才允许被运行引用；ctrl_b1—ctrl_b4 仅作兼容字段保留在版本表与参数快照中，引擎不再用它们抬高计划门槛（engine.batch.load_params）。")
set_par(85, "sim_run 记录一次运行（含完整运行、单批运行、分批续跑与重跑）：scope_batch 取 0—4（0 完整贯通四批，1—4 只执行指定批次）；param_json 存参数快照 L/G1/STEP/K/CTRL 及续跑的 continue_from、completed_batches；mode=1 首跑（分批续跑也是 1）、2 重跑；rerun_of 指向重跑的原运行或续跑的前序运行；status 取 0—3（4 为保留值，D-05）。运行引用版本号、参数快照与开始前冻结的输入快照，完成后只读（R-YX-01、R-YX-05）。")
set_par(91, "只追加不修改（R-YX-03），且只记决策点：ADMIT（录取，带 seq_no）、REJECT（未录，带原因码）、TRANS（结转）三类动作由引擎实际写入，SKIP、FREEZE 为保留码不写；每条记录带余额前值与后值，可脱离业务表重算一轮结果。对没有日志的轨迹，原因由 reason.judge 推导（evidence=derived，余额记 null），推导口径与 4.7 一致。")
# 表11 sys_version
set_cell(T[11], 6, 5, "第一批控制线；仅作兼容保留，引擎不再用其抬高门槛（门线见 3.3.5 plan.ctrl_line）")
set_cell(T[11], 7, 5, "第二批控制线；仅作兼容保留，引擎不再用其抬高门槛")
set_cell(T[11], 8, 5, "第三批控制线；仅作兼容保留，引擎以 L 为门槛")
set_cell(T[11], 9, 5, "第四批控制线；仅作兼容保留，引擎以 L 为门槛")
set_cell(T[11], 5, 5, "梯度档数 K=⌈(G1−L)/Δ⌉，由 validate_params 校验；投档档数 = K+1，末档下限 L")
# 表15 plan
set_cell(T[15], 10, 5, "计划控制线：一、二批门线 = max(L, ctrl_line)（未设取 L）；三、四批门线 = L（engine.batch.effective_ctrl，R-PL-07、R-GR-05）")
# 表17 sim_run
set_cell(T[17], 5, 5, "0 完整运行（一批→四批一次贯通）；1—4 只执行指定批次；分批续跑时为本次新增的批次（0—4）")
set_cell(T[17], 6, 5, "参数快照：L、G1、Δ、K、CTRL{b1..b4}；续跑追加 continue_from（前序 run_id）与 completed_batches（已完成批次列表）")
set_cell(T[17], 7, 5, "1 首跑（含分批续跑）；2 重跑")
set_cell(T[17], 8, 5, "重跑所依据的原运行；分批续跑时为前序运行号（engine.batch.new_run / continue_run）")
set_cell(T[17], 9, 5, "0 待运行、1 运行中、2 完成、3 失败、4 中止（CHECK 0—4；实现只写 0—3，4 为保留值，D-05）")
set_cell(T[17], 11, 5, "操作说明，如 阶段二推演、重跑自 R01、分批续跑")
set_cell(T[17], 13, 5, "备注：预检阻塞摘要（JSON，含阻塞编号）、断言失败信息或预检 OK/NG 摘要")
# 表19 bid_log
set_cell(T[19], 7, 5, "考生编号；计划级事件（TRANS）为 NULL")
set_cell(T[19], 8, 5, "ADMIT 录取、REJECT 未录、TRANS 结转（引擎实际写入）；SKIP 跳过、FREEZE 冻结余额（保留码，引擎不写）")
set_cell(T[19], 12, 5, "录取时的计划内投档顺序号，仅 ADMIT 有值")
# 表23 视图口径：补别名与 p.status=1 口径
set_cell(T[23], 1, 2, "plan_id、transfer_in、transfer_out、eff_quota、admitted、remain、rate、booked_remain（= remain，同一净口径别名）")
set_cell(T[23], 3, 1, "按学校与批次汇总：计划数、净有效名额、录取数、最低分、最低分同分序号、末位考生（只统计 p.status=1 的有效计划）")
set_cell(T[23], 3, 2, "school_id、batch、eff_quota、admitted、remain、min_score、min_score_tie_no、last_student、last_score、last_vol_no、last_tie_no")
set_par(108, P[108].text + " 口径边界：v_plan_quota 的 booked_remain 与 actual_remain 为同一净口径（初始 + 调入 − 调出 − 已录）的兼容别名，不得另算；v_result_summary 只在 p.status=1 的有效计划上统计。")
set_par(110, P[110].text + " 三个视图均按当前库全部运行的明细现算，主库明细只保留最新一次运行（历史运行经 run_{run_id}.db 快照回看）。")

# ================================================================ 第 4 章
set_par(126, "整个系统只有一条主流程：预检 → 冻结余额 → 一批 → 二批 → 结转 → 三批 → 四批 → 守恒校验 → 汇总，由 engine.batch._run_scope_loop 与 execute 实现。顺序不能换，尤其是结转必须卡在二批结束和三批开始之间：太早，二批还没录完，余额还算不准；太晚，三批已经按旧名额录完人，结转就白转了。scope_batch=0 时一次贯通四批；scope_batch=1—4 时只执行指定批次（其中 scope=3 先幂等重放结转再跑三批），分批续跑见 4.8.1。")
set_par(127, "第二至四批每批内部是三重循环，顺序是梯度、志愿、计划；第一批（自主招生）不走这三重循环，只按校内考核排名逐个取人（见 4.3）。三重循环的顺序就是规则里的“不同梯度梯度优先，同梯度志愿优先”，也是最容易写反的地方。写反的表现很典型：高分考生的第五志愿抢走了低分考生的第一志愿，跑出来的名单看着“合理”，但和考试院的口径完全不是一回事。")
set_par(130, "图 2 中“结转”带位于二批结束、三批开始之前，只执行一次：来源是本校一批与二批余额 > 0 的有效计划，目标是本校三批统招计划；来源计划的调出名额计入净有效名额扣减，目标计划的调入名额计入净有效名额增加，调入总量与调出总量相等（R-JZ-06）。三、四批的余缺不互转。")
# 图 2：替换为主循环新图
p129 = P[129]
clear_runs(p129)
p129.alignment = WD_ALIGN_PARAGRAPH.CENTER
p129.add_run().add_picture(os.path.join(DIAG, "main_loop.png"), width=Cm(10.8))
set_par(131, "代码 4-1  主流程与范围分支（engine.batch.run_engine / execute / _run_scope_loop）")
set_code(T[30], r"""
函数 run_engine(连接, 年度, 版本, 运行号 run_code, 操作人, 范围 scope=0, 进度=空) → 结果：
  返回 execute(连接, new_run(…, scope, param_json=None, mode=1), 进度)   # 建 status=0 运行并执行，一步到位

函数 execute(连接, 运行号 rid, 进度=空, 已预启动=False) → 结果：
  运行 ← SELECT status, year, ver, IFNULL(scope_batch,0), param_json FROM sim_run WHERE run_id=rid
  若 运行 为空：抛 LookupError
  若 已预启动：断言 运行.status = 1，否则抛 RuntimeError；否则 断言 运行.status = 0
  若 非 已预启动：UPDATE sim_run SET status=1, started_at=now() WHERE run_id=rid
  已完成批次 ← _completed_batches_from_run(scope, param_json)
        # param_json.completed_batches 非空取它；否则 scope=0 → [1,2,3,4]，scope=1—4 → [scope]

  报告 ← precheck.run(年度, 版本, rid)              # 4.2，代码 4-2：12 项
  若 存在阻塞项：
      UPDATE sim_run SET status=3, remark=precheck.remark(报告), finished_at=now()
      返回 失败结果                                  # 不写任何明细（admission/bid_log/transfer_log 为空）

  参数 p ← load_params(年度, 版本)                   # {L, G1, STEP, K, CTRL{1..4}}
  计划集 ← load_plans(年度, 版本)                    # p.status=1 ∧ 高中启用 ∧（二批）初中启用
  by_batch ← 按 batch 分组(计划集)
  book ← QuotaBook()；对每个计划 pl：book.add_plan(pl.plan_id, pl.init_quota)；seq_map ← {}

  若 scope ≠ 0 且 len(已完成批次) > 1：             # 重跑由分批续跑产生的运行：按原覆盖批次完整重演
      对 b in 已完成批次：rounds += _run_scope_loop(scope=b)
  否则：
      rounds, admitted, transfers ← _run_scope_loop(scope=scope)

  结果集 ← check.verify(连接, rid)                   # C1—C5，共 7 条校验结果
  若 有失败项：
      DELETE FROM admission / bid_log / transfer_log WHERE run_id=rid   # 只回滚本次运行的明细
      UPDATE sim_run SET status=3, finished_at=now(),
             remark="断言失败：" + 失败编号 + "（已回滚本次运行的明细）"
      返回 失败结果
  UPDATE sim_run SET status=2, remark=precheck.summary(报告), finished_at=now()
  返回 成功结果（rounds、admitted、transfers、totals、completed_batches、precheck、checks）

函数 _run_scope_loop(scope) → (rounds, admitted, transfers)：   # 范围分支（代码 4-2 的 scope 语义）
  若 scope ∈ {0,1}：执行一批()                                   # 代码 4-3
  若 scope ∈ {0,2}：run_batches([2])                             # 代码 4-4、4-5
  若 scope ∈ {0,2,3}：transfers ← run_transfer(book, 计划集)     # 代码 4-6；scope=3 时幂等重放
  若 scope = 0：run_batches([3, 4])；否则若 scope = 3：run_batches([3])；否则若 scope = 4：run_batches([4])
# 约定：引擎不执行 commit / rollback；事务边界、并发互斥与快照由调用方（backend/app/services/run_service.py）负责
""")

set_par(134, "预检的价值在于“把错误挡在录取之前”。一旦写进录取表再来发现数据有问题，清理就得连带日志、流水一起删，很麻烦。所以十二项检查（P-01—P-12，engine.precheck.run）一律在开跑前做完，任何一项阻塞就直接终止：execute 把 status 置 3、remark 写预检阻塞摘要（JSON，含阻塞编号与明细），连一条录取记录都不写。")
set_par(136, "P-12 只给警告不给阻塞，是因为哈希不一致不等于数据错了：可能只是有人补录了一条考生，属于正常运维。但这条警告必须留在报告里，否则事后追查“为什么这次结果和上次不一样”就没了线索；重跑与分批续跑时同一哈希改由引擎严格校验，不一致直接拒绝（409 E-RUN-HASH，见 4.8、4.8.1）。")
set_par(137, "代码 4-2  运行预检（engine.precheck.run）")
set_code(T[32], r"""
函数 precheck.run(连接, 年度, 版本, 运行号 rid) → 报告（12 项）：

  P-01 数据版本与参数合法（阻塞）：sys_version 行存在 ∧ status=1 ∧ validate_params(L, G1, Δ, K) 通过
        即 L>0、G1>L、Δ>0、K=⌈(G1−L)/Δ⌉；失败原因逐行记入（缺版本行 / 未生效 / 参数非法）
  P-02 计划切分自洽（阻塞）：plan_structure_errors(年度, 版本) —— 总额、10%/50% 完整切分、
        二批子计划合计与计划关系；按全部计划（含停用）校验结构，有效计划仅参与投档
  P-03 控制线不低于 L（阻塞）：版本级 ctrl_b1—ctrl_b4 ≥ L ∧ 每条 plan.ctrl_line ≥ L
  P-04 统招接收批次与计划关系合法（阻塞）：每所高中 recv_batch ∈ {3,4} 且非空；
        学校接收批次 / 计划批次 / 类别 / 自招资格关系（取结构校验中对应行，按行去重）
  P-05 志愿序号连续（阻塞）：每名有效考生每批 vol_no 从 1 起连续，且 ≤ 上限 1/3/6/6
  P-06 同分序号唯一（阻塞）：同一（年度，版本，总分）内 tie_no 不重复
  P-07 自招排名唯一（阻塞）：同一高中当前有效考生（status=1）的 rank_no 不重复
  P-08 计划余额未被占用（阻塞）：admission、bid_log、transfer_log 三张明细表均无任何行（全局，不限 run_id）
  P-09 无并行运行（阻塞）：同（年度，版本）无其他 status=1 的运行
  P-10 计划不为零宽（警告）：每所启用高中当前有效计划的 init_quota 之和 > 0
  P-11 考生初中有对应子计划（警告）：每名有效考生所属初中均有有效二批子计划（集合差）
  P-12 数据哈希一致（警告）：sys_version.data_hash 非空且 = precheck.data_hash(年度, 版本) 重算值

  对每项：行集 ← 执行该项 SQL 或结构校验函数；若 行集 非空 → 报告.追加(编号, 名称, 级别, 行数, 样例前 20 行)
  blocking(报告) ← 级别=阻塞且行数>0 的项；remark(报告) ← JSON{precheck:"不通过", blocking:[编号], detail:[…]}
  summary(报告) ← "OK:P-01 NG:P-02 …" 拼接；返回 报告
""")

set_par(139, "一批只处理有自招资格的三批高中，志愿上限是 1。它的竞争顺序和后面三批不一样：不看梯度也不看志愿序号，只看校内考核排名。规则里写得很清楚，自主招生是“学校按自己的考核结果取人”，中考成绩只作为一道门槛（总分 ≥ max(L, plan.ctrl_line)，由 effective_ctrl(1, …) 计算；版本级 ctrl_b1—b4 仅兼容保留，不再抬高门槛），而不是排序依据。")
set_par(140, "所以一批的实现比二三四批简单：按 zz.rank_no ASC 取该校资格名单（qual_status=1）里一批志愿 1 填本校、且分数过门的有效考生，从第 1 名开始逐个试投，到名额用完为止；轮内余额用尽记 REJECT N-08。无候选的计划直接跳过，不写日志、不计轮次；排名靠后没录上的也不用写“未录取”，他们只是这一批没抢到，直接进入二批继续参与。")
set_par(141, "代码 4-3  第一批投档（engine.batch._run_scope_loop：一批，ZZ_SQL）")
set_code(T[33], r"""
过程 执行一批(scope ∈ {0,1}) → (rounds, admitted)：
  L, G1, STEP ← p.L, p.G1, p.STEP；bands ← p.K + 1；g_of ← grad_of(总分, L, G1, STEP)
  对 pl in by_batch[1]：                         # 有效 ZZ 计划（load_plans 已过滤停用学校 / 计划）
      门线 ← effective_ctrl(1, pl.ctrl_line, L)  # = max(L, pl.ctrl_line)；未设控制线取 L
      候选 ← con.execute(ZZ_SQL, school_id=pl.school_id, floor_line=门线, year=年度, ver=版本)
             # SELECT s.student_id, s.total_score, s.tie_no
             #   FROM zz_qualification z JOIN student s ON s.student_id = z.student_id
             #        JOIN volunteer v ON v.student_id = s.student_id AND v.batch = 1 AND v.vol_no = 1
             #  WHERE z.school_id = :school_id AND z.qual_status = 1 AND s.year = :year AND s.ver = :ver
             #    AND s.status = 1 AND v.valid_flag = 1 AND v.school_id = :school_id
             #    AND s.total_score >= :floor_line
             #  ORDER BY z.rank_no ASC
      若 len(候选) = 0：继续                     # 不写日志、不计轮次
      rounds ← rounds + 1
      对 c in 候选：                             # 按校内考核排名逐个试投
          before ← book.remain(pl.plan_id)
          g ← g_of(c.total_score)
          若 not book.take(pl.plan_id)：         # 余额为 0：同轮次排序靠后 → N-08
              _log(rid, 1, g, 1, pl.plan_id, c.student_id, 'REJECT', 'N-08', before,
                   book.remain(pl.plan_id))
              继续
          seq_map[pl.plan_id] ← seq_map.get(pl.plan_id, 0) + 1；n ← seq_map[pl.plan_id]
          after ← book.remain(pl.plan_id)
          _admit(rid, pl, c, batch=1, grad_no=g, vol_no=1, seq_no=n)       # INSERT admission
          _log(rid, 1, g, 1, pl.plan_id, c.student_id, 'ADMIT', NULL, before, after, n)
          admitted ← admitted + 1
  返回 (rounds, admitted)
""")

set_par(144, "二、三、四批共用一套循环，差别只有三个：志愿上限（BATCH_CAP：二批 3，三、四批 6）、是否按初中隔离、计划从哪来。二批的计划是（高中，初中）子计划，按考生初中唯一解析；三、四批是统招计划，全校一个池子。把这三点做成参数，一套代码跑三批，比写三遍可靠得多。")
set_par(145, "代码 4-4  二至四批投档主循环（engine.batch._run_scope_loop：run_batches）")
set_code(T[34], r"""
过程 run_batches(批列表 batches) → (rounds, admitted)：
  caps ← {1: 1, 2: 3, 3: 6, 4: 6}（BATCH_CAP）
  对 b in batches：
      plans_by_key ← { (pl.school_id, pl.junior_id): (pl.plan_id, effective_ctrl(b, pl.ctrl_line, L))
                       for pl in by_batch[b] }
              # 二批：键为（高中, 初中），解析到子计划；三、四批 junior_id 为 NULL，键为（高中, NULL）
      对 g in 1 .. p.K + 1：                    # 外层：梯度档，高 → 低；末档下限 L
          若 plans_by_key 为空：跳出
          对 k in 1 .. caps[b]：                # 中层：志愿序号，小 → 大
              grouped ← fetch_round_candidates(rid, 年度, 版本, b, g, k, plans_by_key)   # 代码 4-5
              对 pl in by_batch[b]：            # 内层：计划，按原计划号顺序遍历（流水与进度顺序稳定）
                  cands ← grouped.get(pl.plan_id)
                  若 not cands：继续            # 该计划本轮无候选：不写日志、不计轮次
                  若 book.remain(pl.plan_id) ≤ 0：    # 进轮前余额已为 0：更低志愿轮次已满 → N-07
                      对 c in cands：
                          _log(rid, b, g, k, pl.plan_id, c.student_id, 'REJECT', 'N-07', 0, 0)
                      继续                          # 不计轮次
                  rounds ← rounds + 1
                  对 c in cands：                    # cands 已按 总分 DESC、同分序号 ASC、考生编号 ASC 排好
                      before ← book.remain(pl.plan_id)
                      若 not book.take(pl.plan_id)：   # 本轮前面候选已用尽 → N-08
                          _log(rid, b, g, k, pl.plan_id, c.student_id, 'REJECT', 'N-08', before,
                               book.remain(pl.plan_id))
                          继续
                      seq_map[pl.plan_id] += 1；n ← seq_map[pl.plan_id]
                      after ← book.remain(pl.plan_id)
                      _admit(rid, pl, c, b, g, k, n)
                      _log(rid, b, g, k, pl.plan_id, c.student_id, 'ADMIT', NULL, before, after, n)
                      admitted ← admitted + 1
  返回 (rounds, admitted)
""")

set_par(148, "候选集取数分两步（代码 4-5）：先由一条 SQL_ROUND 按（年度，版本，批次，志愿序号 k，本档分数区间 [lo, hi]）取出该轮全部未录取有效考生，并按三段键排序；再在内存中按 (school_id, junior_id 当 b=2 否则 None) 解析到计划，并按各计划门线（effective_ctrl）过滤。候选集不按余额过滤：余额为 0 的计划照样拿到候选，由 4.4 逐人写 N-07，这样“谁是更早轮次满的”才有据可查。")
set_par(149, "排序键固定三段：总分降序、同分序号升序、考生编号升序。前两段是规则要求，第三段是为了全序——两个考生总分和同分序号都相同时（理论上不该出现，但导入数据可能有），必须有个稳定的兜底，否则同一次重跑两次的顺序可能不同，C4 的“可重复”就过不了。SQL_ROUND 在数据库里就排好序，内存分组时按插入顺序保留，组内次序不再重排。")
set_par(150, "代码 4-5  候选集取数与分档（engine.candidate.grad_of / grad_bounds / fetch_round_candidates）")
set_code(T[35], r"""
函数 validate_params(L, G1, Δ, K) → K̂：        # R-GR-01/02/08：L>0、G1>L、Δ>0、K=⌈(G1−L)/Δ⌉，非法抛 ValueError
函数 grad_of(score, L, G1, Δ) → 档号或 None：   # 全系统分档唯一实现（投档与断言共用）
  若 score < L：返回 None；若 score ≥ G1：返回 1；否则 返回 ⌈(G1 − score) / Δ⌉ + 1
函数 grad_bounds(g, L, G1, Δ) → (lo, hi)：
  若 g = 1：返回 (G1, +∞)；断言 1 ≤ g ≤ K + 1（K 由 validate_params 给出）
  lo ← max(G1 − (g−1)·Δ, L)；hi ← G1 − (g−2)·Δ − 1；返回 (lo, hi)     # 末档下限 L

函数 fetch_round_candidates(连接, rid, 年度, 版本, b, g, k, plans_by_key) → {plan_id: [候选…]}：
  (lo, hi) ← grad_bounds(g, L, G1, Δ)
  行集 ← con.execute(SQL_ROUND, run_id=rid, year=年度, ver=版本, batch=b, vol_no=k, lo=lo, hi=hi)
        # SELECT s.student_id, s.total_score, s.tie_no, v.school_id, s.junior_id
        #   FROM student s
        #   CROSS JOIN volunteer v ON v.student_id = s.student_id        # 固定外层扫描
        #  WHERE s.year=:year AND s.ver=:ver AND s.status=1
        #    AND s.total_score >= :lo AND (:hi IS NULL OR s.total_score <= :hi)
        #    AND NOT EXISTS (SELECT 1 FROM admission a
        #                     WHERE a.run_id = :run_id AND a.student_id = s.student_id)
        #    AND v.batch = :batch AND v.vol_no = :vol_no AND v.valid_flag = 1
        #  ORDER BY s.total_score DESC, s.tie_no ASC, s.student_id ASC
  grouped ← {}
  对 (sid, score, tie, school, junior) in 行集：      # 行集已全局有序，分组后组内仍有序
      plan ← plans_by_key.get((school, junior 若 b = 2 否则 None))
      若 plan 为空：继续                              # 本批该志愿学校无有效计划 / 二批本初中无子计划
      (plan_id, ctrl_line) ← plan
      若 score < ctrl_line：继续                      # 二批按 ctrl_line = max(L, plan.ctrl_line) 过滤
      grouped[plan_id].append({student_id: sid, total_score: score, tie_no: tie})
  返回 grouped                                        # 不按余额过滤；余额为 0 留给代码 4-4 写 N-07
""")

set_par(151, "这里用了 NOT EXISTS 关联子查询排除已录取者，而不是在内存里过滤，并且只发一条 SQL_ROUND 覆盖本批全部计划，不再按学校逐条查。原因是内存过滤要求每轮都把全部考生读进来，十五万人的量级下会拖到几十分钟；NOT EXISTS 能吃到 admission 的主键索引 (run_id, student_id)，判定是 O(1)，实测 15 万考生完整投档 264.9 s（见 docs/压测报告.md）。")
set_par(156, "幂等的实现放在主键上，不放在“先查有没有”上。先查后插在单线程下没问题，一旦两个人同时点结转就会各插一遍。engine.transfer.run_transfer 用 INSERT OR IGNORE INTO transfer_log（主键 run_id, from_plan_id, to_plan_id），rowcount = 0 即幂等命中：不加名额、不写 TRANS 日志；scope=3 单独运行时会先幂等重放一次结转，已有流水全部命中，三批名额不变。")
set_par(159, "每名未被录取的考生必须至少有一个原因码，这是可解释性的底线。原因码不是随机挑一个，而是 engine.reason.judge 的固定判定顺序：已有录取 → N-09；总分 < L → N-01；然后按批 1→4、志愿序号升序逐条判定：该批无有效志愿先记 fallback N-04；解析不到计划 → N-05（二批）/ N-06（其它批）；一批志愿无有效自招资格 → N-03；未达门线（一、二批 max(L, plan.ctrl_line)，三、四批 L）→ N-02；计划首次满额轮次早于（批，档，志愿）→ N-07；否则 N-08。第一条命中就返回，不叠加、不合并；全走完返回 fallback 或 N-10。")
set_par(161, "判定顺序按上表从上往下走，但有一处例外：N-09 要先判。一个已经被一批录取的人，后面几批本来就不参与，如果先按 N-02 判，会得出“他没达控制线所以没录”的错误解释。所以流程是先看有没有录取记录，有就直接判 N-09 并跳过，不算进未录取人数。批量统计走 judge_many(con, run_id, ids)：一次预载已录取集合、各计划首次满额轮次、计划字典、自招资格与有效志愿，再走与 judge 相同的判定顺序，返回码与逐人 judge 完全一致（engine/reason.py）。")
set_par(162, "代码 4-7  原因码判定（engine.reason.judge / judge_many）")
set_code(T[38], r"""
函数 _filled_round(连接, plan_id, rid) → (batch, grad_no, vol_no) 或 None：
  SELECT batch, grad_no, vol_no FROM bid_log
   WHERE run_id = rid AND plan_id = plan_id AND quota_after = 0 ORDER BY log_id LIMIT 1

函数 judge(连接, rid, 考生 c) → 原因码：
  若 admission 已存在 (rid, c)：返回 "N-09"
  取运行 (year, ver) 与该版本有效考生 c（status=1），读参数 L, G1, Δ；若 总分 < L：返回 "N-01"
  fallback ← None；my_grad ← grad_of(总分, L, G1, Δ)
  对 batch in 1 .. 4：
      vols ← SELECT vol_no, school_id FROM volunteer
              WHERE student_id = c AND batch = batch AND valid_flag = 1 ORDER BY vol_no
      若 vols 为空：fallback ← fallback 或 "N-04"；继续       # 批次级，先记下，不立即返回
      对 v in vols：
          pl ← 解析计划(batch, v.school_id, c.junior_id)
                 # 二批：（年度, 版本, batch=2, 学校, 初中）唯一子计划；其它批：（批, 学校, 类别）且 parent_id IS NULL
          若 pl 为空：返回 "N-05"（batch = 2）或 "N-06"（其它批）
          若 batch = 1 且 zz_qualification 无 (c, v.school_id) 或 qual_status ≠ 1：返回 "N-03"
          eff_ctrl ← max(L, pl.ctrl_line 若设否则 L) 若 batch ∈ {1,2}；否则 L     # R-PL-07 / R-GR-05
          若 总分 < eff_ctrl：返回 "N-02"
          filled ← _filled_round(连接, pl.plan_id, rid)
          若 filled 非空 且 filled < (batch, my_grad, v.vol_no)：返回 "N-07"
          返回 "N-08"
  返回 fallback 或 "N-10"

函数 judge_many(连接, rid, 考生编号集) → {编号: 原因码}：      # 大库批量统计用，结果与逐人 judge 逐一相同
  一次预载：已录取集合、filled 字典（各计划首次 quota_after=0 的轮次）、plans / plans2 计划字典、
            自招资格集合、有效考生（初中, 总分）、有效志愿；再对每个编号走 _judge_ctx（与 judge 同序同码）
函数 explain(连接, rid)：对全部有效考生调用 judge_many，供导出与对账用
""")

set_par(163, "4.8  快照、重跑、分批续跑与幂等")
set_par(164, "重跑不是“再点一次运行”那么简单。规则要求同一输入重跑结果逐条一致（C4、R-YX-05），并且旧结果不能被叠加。现行 engine.batch.rerun 的硬约束是：原运行 status 必须为 2；原运行引用的版本必须 status=1；sys_version.data_hash 非空且等于 precheck.data_hash 当前重算值，否则拒绝（服务层 409 E-RUN-HASH）。满足后先清空 admission、bid_log、transfer_log 三张明细表（全表，不只删原 run_id），再新建运行：run_code 默认 f\"{year}-V{ver}-R{orig:02d}-RE\"、oper=f\"重跑自 R{orig:02d}\"、mode=2、rerun_of=原运行、param_json 与 scope_batch 照抄原运行，然后调用 execute；原运行行保留，服务层从原运行的输入快照 input_run_{orig}.db 读回数据在临时库重演。")
set_par(165, "为什么要生成新运行号而不是覆盖？因为覆盖会丢掉上一次的日志，出了问题没法回溯“到底是数据变了还是代码变了”。生成两条运行、再用 engine.batch.compare_runs 逐条比对：逐考生比录取计划与顺序号 seq_no（一方录取一方未录记“录取状态”，计划或顺序号不同记“录取明细”），逐计划比净余额（init_quota + 调入 − 调出 − 已录），差异清单为空才算一致，清单本身就是证据。")
set_par(166, "代码 4-8  重跑与重跑比对（engine.batch.rerun / compare_runs）")
set_code(T[39], r"""
函数 rerun(连接, 原运行号 orig, 平run_code=None, 进度=空) → 结果：
  原 ← SELECT year, ver, param_json, status, IFNULL(scope_batch, 0) FROM sim_run WHERE run_id = orig
  若 原 为空：抛 LookupError
  若 原.status ≠ 2：抛 RuntimeError("只能重跑已完成的运行")
  版本 ← SELECT status, data_hash FROM sys_version WHERE year = 原.year AND ver = 原.ver
  若 版本 为空 或 版本.status ≠ 1：抛 RuntimeError("原运行引用的版本已不生效（R-YX-02）")
  若 版本.data_hash 为空：抛 RuntimeError("数据版本缺少 data_hash，拒绝重跑")
  若 版本.data_hash ≠ precheck.data_hash(原.year, 原.ver)：抛 RuntimeError("数据哈希不一致，拒绝重跑")
                                                       # 服务层统一映射为 409 E-RUN-HASH
  DELETE FROM admission；DELETE FROM bid_log；DELETE FROM transfer_log      # 清空三张明细表（全表）
  新码 ← run_code 或 f"{原.year}-V{原.ver}-R{orig:02d}-RE"
  rid ← new_run(原.year, 原.ver, 新码, oper=f"重跑自 R{orig:02d}", mode=2, rerun_of=orig,
                param_json=原.param_json, scope=原.scope_batch)               # 参数快照与范围照抄
  结果 ← execute(连接, rid, 进度)                                           # 原运行行保留
  结果.orig_run_id ← orig；返回 结果

函数 compare_runs(连接, 甲, 乙) → 差异清单：
  差异 ← []
  对 每名考生（student LEFT JOIN admission 甲 run_id=甲 LEFT JOIN admission 乙 run_id=乙）：
      若 只有一方录取：差异.追加(("录取状态", student_id))
      否则若 甲 与 乙 的 plan_id 不同 或 seq_no 不同：差异.追加(("录取明细", student_id))
  对 每个计划 p：
      净余额(run) ← p.init_quota + Σ调入(run) − Σ调出(run) − COUNT(录取(run))
      若 净余额(甲) ≠ 净余额(乙)：差异.追加(("余额", p.plan_id))
  返回 差异                                    # 期望为空；scripts/rerun_check.py 逐条核对四类结果
""".replace("平run_code", "run_code"))

set_par(167, "状态口径与重置。sim_run.status 由检查约束 ck_run_status 限定在 0—4，实现只写 0 待运行、1 运行中、2 完成、3 失败；4 为保留值不写入（D-05），前端 STATUS_TEXT 对 4 显示“未知”。失败只有两种来路，都由 execute 处理：预检有阻塞项时置 3、remark 写阻塞摘要（不写明细）；C1—C5 断言失败时按 run_id 删除本次 admission、bid_log、transfer_log 三表明细并置 3、remark 写“断言失败：…（已回滚本次运行的明细）”。引擎自身不 commit、不 rollback，事务边界由调用方负责。开发期清库不走状态字段，改为 POST /api/runs/reset：先 backup 备份，再清空 transfer_log、bid_log、admission、sim_run 四张表与快照目录，4 这个值始终只保留在 CHECK 约束里。")

# ---- 追加 4.8.1 与图3、图4、代码 4-9（插在 P167 之后、4.9 之前）
anchor = P[167]._p  # 后续插入以该元素为锚点，逐个 addnext
p164_tbl = P[164]._p
p128_cap = P[128]._p
p129_img = P[129]._p
p130_body = P[130]._p
p163_head = P[163]._p
p166_cap = P[166]._p


def ins_par(anchor_el, tmpl_el, text):
    np = copy.deepcopy(tmpl_el)
    anchor_el.addnext(np)
    _rewrite_p(np, text, True)
    return np


def ins_image(anchor_el, png, width_cm):
    np = copy.deepcopy(p129_img)
    anchor_el.addnext(np)
    para = Paragraph(np, P[129]._parent)
    clear_runs(para)
    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    para.add_run().add_picture(os.path.join(DIAG, png), width=Cm(width_cm))
    return np


cur = anchor
cur = ins_par(cur, p163_head, "4.8.1  分批续跑与运行快照")
cur = ins_par(cur, p164_tbl, "scope_batch 取 0—4，执行入口是 engine.batch._run_scope_loop（代码 4-1）：scope=0 完整运行，一批 → 二批 → 结转 → 三批 → 四批一次贯通；scope=1—4 只执行对应批次，其中 scope=2 含结转、scope=3 先幂等重放结转再跑三批、scope=4 只跑四批。scope_batch=0 与带 continue_from 互斥，continue_from 仅在 scope ∈ {2,3,4} 时允许（接口校验）。图 3 给出三种入口的分支与续跑的校验、继承步骤。")
cur = ins_par(cur, p128_cap, "图3 分批续跑：scope_batch 0—4 与 continue_run 衔接规则")
cur = ins_image(cur, "continue_scope.png", 15.0)
cur = ins_par(cur, p130_body, "这张图约束了什么：一是 scope=0 必须四批贯通，单批 scope 不得越过结转——scope=2 带结转、scope=3 先幂等重放结转（engine/batch.py:248—261）；二是续跑只能衔接下一批（max(completed_batches)+1 = scope，否则 409 E-RUN-SEQUENCE），前序必须 status=2 且同年度同版本；三是续跑新建运行（mode=1、rerun_of=前序），先继承前序三类明细到新 run_id 再重建账本与 seq_map，所以明细口径与一次性完整运行等价。")
cur = ins_par(cur, p164_tbl, "分批续跑由 engine.batch.continue_run 承担（代码 4-9），只接受 scope ∈ {2,3,4}，并强制五条约束：(1) 前序运行 status=2；(2) 前序与本次同年度同版本；(3) 批次衔接合法，否则 RuntimeError，由服务层映射为 HTTP 409 E-RUN-SEQUENCE；(4) 前序输入快照存在且 data_hash 一致，否则 409 E-RUN-HASH（服务层 _start_continue 校验）；(5) 先从前序（或前序快照连接）拷贝三类明细，清空当前明细表后插入新 run_id，再用 transfer_log 与 admission 重建 QuotaBook（调入、调出、已录）与 seq_map=MAX(seq_no)。服务层可预建 status=1 的占位运行并绑定输入快照（prestarted_run_id），continue_run 复用该行而不是另建。")
cur = ins_par(cur, p164_tbl, "运行快照与历史回看（backend/app/services/snapshot_store.py）：每次普通运行开始前，把当下输入库冻结为 data/run_snapshots/input_run_{run_id}.db 与 input_run_{run_id}.meta.json（含版本、data_hash，禁止按旧哈希复用，保存失败即 409 E-RUN-SNAPSHOT）；运行成功后保存 run_{run_id}.db 与 run_{run_id}.meta.json；进度独立于事务、节流写入 progress_{run_id}.json。存在 status ∈ {1,2} 的运行或另一数据版本时，写操作返回 409 E-CONFLICT；历史结果经 snapshot_store.open_run_conn 读对应快照回看。主库 admission、bid_log、transfer_log 只保留最新一次运行的明细。")
cur = ins_par(cur, p128_cap, "图4 sim_run 状态流转（0 待运行 / 1 运行中 / 2 完成 / 3 失败；4 为保留值）")
cur = ins_image(cur, "sim_run_states.png", 15.4)
cur = ins_par(cur, p130_body, "这张图约束了什么：一是状态只有 0→1→2/3 一条主链，预检阻塞与断言失败都落在 3（engine/batch.py:290—344）；二是 rerun 与 continue_run 都新建一行运行（rerun_of 指向原运行或前序运行），原运行行不变，因此历史结果不被覆盖；三是 ck_run_status 允许 0—4，但实现只写 0—3，4 保留不写入（D-05）；四是主库明细只留最新一次运行，旧运行靠 run_{run_id}.db 快照回看。")
cur = ins_par(cur, p166_cap, "代码 4-9  分批续跑（engine.batch.continue_run / continue_param_snapshot）")
tbl49 = copy.deepcopy(T[39]._tbl)
cur.addnext(tbl49)
set_code(Table(tbl49, T[39]._parent), r"""
函数 continue_param_snapshot(连接, *, 年度, 版本, 前序运行号 prev, scope) → param_json：
  断言 scope ∈ {2,3,4}；读前序 (scope_batch, param_json, year, ver, status)
  校验 前序存在 ∧ 前序.status = 2 ∧ (year, ver) 匹配 ∧ max(prev_batches) = scope − 1（否则 RuntimeError）
  返回 json({**load_params(年度, 版本), continue_from: prev, completed_batches: prev_batches + [scope]})
        # 供服务层保存输入快照前预建 status=1 占位运行使用

函数 continue_run(连接, *, 年度, 版本, 运行号 run_code, scope, 前序运行号 prev,
                  前序连接=None, 操作人="分批续跑", 进度=空, 预启动运行号=None) → 结果：
  断言 scope ∈ {2,3,4}；src ← 前序连接 或 连接
  前序 ← src.execute("SELECT year, ver, IFNULL(scope_batch,0), status, param_json FROM sim_run WHERE run_id = ?", prev)
  若 前序 为空：抛 LookupError
  若 前序.status ≠ 2：抛 RuntimeError("前序运行未完成，不能续跑")
  若 (前序.year, 前序.ver) ≠ (年度, 版本)：抛 RuntimeError("前序运行与当前版本不一致")
  prev_batches ← _completed_batches_from_run(前序.scope_batch, 前序.param_json)
  若 prev_batches 为空 或 max(prev_batches) ≠ scope − 1：
      抛 RuntimeError("批次衔接不合法：下一步只能衔接第 max(prev_batches)+1 批")   # 服务层 → 409 E-RUN-SEQUENCE

  # 1) 先从（前序连接）拷贝三类明细，再清空当前连接上的明细表（保留 sim_run 历史，以通过 P-08）
  prev_admissions ← SELECT student_id, plan_id, batch, grad_no, vol_no, seq_no, total_score, tie_no, admitted_at
                    FROM admission WHERE run_id = prev ORDER BY batch, plan_id, seq_no
  prev_transfers  ← SELECT from_plan_id, to_plan_id, school_id, from_remain, amount, seq_no, created_at
                    FROM transfer_log WHERE run_id = prev ORDER BY seq_no, from_plan_id
  prev_logs       ← SELECT batch, grad_no, vol_no, plan_id, student_id, action, reason_code,
                           quota_before, quota_after, seq_no, created_at
                    FROM bid_log WHERE run_id = prev ORDER BY log_id
  DELETE FROM transfer_log；DELETE FROM bid_log；DELETE FROM admission          # 全表清空

  # 2) 参数快照与运行行
  completed_batches ← prev_batches + [scope]
  param_obj ← load_params(年度, 版本)；param_obj.continue_from ← prev；param_obj.completed_batches ← completed_batches
  若 预启动运行号 非空：                               # 服务层已提交 status=1 占位行并保存输入快照
      rid ← 预启动运行号；校验 该行 status=1、年度、版本、scope_batch = scope
      UPDATE sim_run SET param_json = ?, rerun_of = prev, oper = ?, run_code = ? WHERE run_id = rid
  否则：
      rid ← new_run(年度, 版本, run_code, oper, mode=1, rerun_of=prev, param_json, scope)
      UPDATE sim_run SET status=1, started_at=now() WHERE run_id=rid

  # 3) 预检：有阻塞项则置 status=3 并返回（此时明细为空，不产生半成品）
  报告 ← precheck.run(年度, 版本, rid)
  若 blocking(报告) 非空：UPDATE sim_run SET status=3, remark=precheck.remark(报告), finished_at=now()；返回 失败结果

  # 4) 继承前序明细到新 run_id
  INSERT INTO admission / transfer_log / bid_log (run_id = rid) ← prev_admissions / prev_transfers / prev_logs

  # 5) 用继承后的明细重建账本与计划顺序号
  book ← QuotaBook()；tin ← Σamount GROUP BY to_plan_id；tout ← Σamount GROUP BY from_plan_id；
          adm ← COUNT(*) GROUP BY plan_id（均限 run_id = rid）
  对 pl in load_plans(年度, 版本)：book.add_plan(pl.plan_id, pl.init_quota, tin[pl], tout[pl])；book.get(pl).admitted ← adm[pl]
  seq_map ← SELECT plan_id, MAX(seq_no) FROM admission WHERE run_id = rid GROUP BY plan_id
  rounds, batch_admitted, transfers ← _run_scope_loop(scope=scope, book=book, seq_map=seq_map)
        # scope=2：二批 + 结转；scope=3：幂等结转 + 三批；scope=4：四批

  # 6) 收尾：与 execute 相同 —— check.verify；失败则 DELETE 本次 rid 的三表明细并置 status=3；
  #    成功则 UPDATE status=2, remark=precheck.summary(报告), finished_at=now()
  返回 结果（含 continue_from = prev、completed_batches = completed_batches、rounds / admitted / transfers / totals）
""")
cur = tbl49

# 复杂度表 T40 重写（参数化梯度 + 实测）
t40 = [
    ("环节", "复杂度", "十五万考生规模下的量级", "关键点"),
    ("批次投档（单批）", "O((K+1) × V × P) 量级，实际轮次由有候选的（档，志愿，计划）组合决定", "15 万库：L=500、G1=620、Δ=40 → K=3、档数 K+1=4，V≤6；完整投档 11054 轮、264.9 s", "每轮一条 SQL_ROUND，不按人循环"),
    ("候选集查询", "O(log N + M)", "SQL_ROUND 走 student(year, ver) 与 volunteer 主键，CROSS JOIN 固定外层扫描", "索引顺序与条件顺序一致；分组后组内仍有序"),
    ("计划内录取", "O(M)", "M 为候选人数，通常几十", "内存账本 QuotaBook.take，不落临时表"),
    ("结转", "O(P_school)", "一百五十所学校，千级流水", "一条遍历 + 批量插入，INSERT OR IGNORE 幂等"),
    ("原因码判定", "O(N × V)，只对未录取者；批量走 judge_many 一次预载", "15 万考生、3.5 万未录取", "先判 N-09 再逐志愿，N-07/N-08 用首次满额轮次区分"),
    ("汇总统计", "O(N + P)", "一条窗口函数查询", "视图现算，不落汇总表"),
]
for i, vals in enumerate(t40):
    fill_row(T[40], i, vals)

# ================================================================ 第 4 章其余段落
set_par(169, "复杂度算过一遍，用来判断“十分钟跑完”这件事到底靠不靠谱。结论是靠谱，但前提是照第 4.5 节那样取数，不能按人循环。15 万考生规模实测：预检 16.0 s，完整投档 264.9 s（90000 录取、11054 轮），C1—C5 7/7 PASS（docs/压测报告.md）。")
set_par(171, "三个实现要点必须写进代码规范：一是所有查询显式写 ORDER BY，不依赖数据库默认顺序；二是余额只在内存账本 QuotaBook 里减（take / add_transfer_in / add_transfer_out），最后统一落库，避免边跑边写导致半成品状态；三是日志只记决策点——录取写 ADMIT、轮内余额不足写 REJECT N-08、进轮前余额为 0 写 REJECT N-07、结转写 TRANS，不写 FREEZE / SKIP 伪日志；对没有日志的轨迹，原因由 reason.judge 推导（evidence=derived，余额记 null），推导口径与 4.7 一致。")

# ================================================================ 第 5 章
set_par(215, "两行数据能说明问题。K05（682）与 K12（698）都在梯度 2，但一个填 H2、一个填 H3，各自录上，互不干扰；K14（628）在梯度 4 才出现，是 H3 三批最后一个被录的人，他的分数正好是 H3 三批的最低录取分 628。")
set_cell(T[54], 0, 7, "末位考生（分数、志愿、同分序号）")
# 表41 场景覆盖矩阵
set_cell(T[41], 4, 2, "K03 与 K12 同为 698 分，但分属不同子计划，主数据集内未直接比拼；由专项小例在同子计划内构造同分对")
set_cell(T[41], 4, 3, "5.14；tests/expect/manual_expect_s03.json")
set_cell(T[41], 4, 4, "已覆盖（专项小例 manual_expect_s03.json）")
set_cell(T[41], 12, 2, "属导入校验范畴，见 3.9 的八项检查；脏数据样例独立存放，不混入主数据集")
set_cell(T[41], 12, 3, "3.9；tests/fixtures/s11（students_dirty.csv 等）+ tests/test_s11_dirty_import.py")
set_cell(T[41], 12, 4, "已覆盖（tests/fixtures/s11 + tests/test_s11_dirty_import.py）")
set_par(240, "16 人数据集对 S01、S02、S04、S07 的支持是“能看出来”而不是“能证明”：S02 的抢位、S04 的档线两侧各差一分，主数据集都没有构造。所以这几类另做专项小例，各自独立成文件，不并入主数据集，免得改动主数据集导致前面所有推演重做。S03（同一子计划内同分比拼）与 S11（脏数据导入）已补齐：S03 为独立预期文件 manual_expect_s03.json；S11 为 tests/fixtures/s11 三份脏数据样例加 tests/test_s11_dirty_import.py 自动断言阻塞/警告级别。")
set_par(241, "表44 专项小例的设计（S01、S02、S03、S04、S07 已落盘）")
set_par(242, "这几份小例同样要先写人工预期再运行，格式与 5.13 节一致，文件名加后缀 _s01、_s02、_s03、_s04、_s07，均已落盘于 tests/expect/，由 tests/test_scenarios.py 与 tests/test_s11_dirty_import.py 自动比对，与实测逐格一致。加上 S00 金标准、主数据集覆盖的 S05/S06/S08/S09/S10，以及 S12 由 scripts/rerun_check.py 的重跑比对覆盖，S00—S12 十二个场景全部有可复核证据。")
# 表44 专项小例
set_cell(T[57], 2, 3, "乙先录，甲记 N-07")
set_cell(T[57], 3, 3, "七人全录，梯度档依次 1/2/2/3/3/4/4，末位 B600 投档顺序号 7；599 记 N-01")
# 5.11 统计口径：补别名说明与轮次/结转计数
set_par(226, P[226].text + " 视图口径（3.6 节）：v_plan_quota 的 booked_remain 与 actual_remain 是同一净口径（初始 + 调入 − 调出 − 已录）的兼容别名，跨表引用以净有效名额为准；v_result_summary 只统计 p.status=1 的有效计划。")
set_par(233, P[233].text + " 预检 0 阻塞，输入快照的 data_hash 为 c7f9ca8ce1e419cb174ec8172861012b7942a2454df856658cb07a4c202df3c9（sys_version.data_hash，由 engine.precheck.data_hash 重算一致）。按轮次计，全数据集有候选的轮次共 14 个（一批 1、二批 6、三批 6、四批 1），结转流水 5 笔、共 7 个名额；以上数字与 scripts/compare_expect.py 及 engine/check.py 的实测输出逐项一致。")

# ================================================================ 第 6 章
set_cell(T[58], 3, 2, "九段伪代码（代码 4-1—4-9）；逐轮人工推演与复核；最小骨架实现与 S00 验证")
set_par(256, "按第一阶段表35 的自检口径逐项过一遍。状态只用“已实现 / 未实现 / 待确认”三种，结论以实测命令输出为准（2026-12-21：pytest tests 52 passed + backend/tests 111 passed，tests_qa 16 passed，scripts/qc_all.py 13 项 PASS（179 passed）。")
set_cell(T[62], 5, 2, "4.1—4.9，共九段（代码 4-1—4-9）")
set_cell(T[62], 5, 3, "完成（九段均对应 engine/ 实际函数）")
set_cell(T[62], 11, 3, "完成（rerun 新建 mode=2、rerun_of 指向原运行、参数与范围照抄；compare_runs 逐考生逐计划比对）")
set_cell(T[62], 13, 2, "S00—S12 全有证据：主数据集、5.2、tests/expect/manual_expect_s01—s07、tests/fixtures/s11、scripts/rerun_check.py")
set_cell(T[62], 13, 3, "完成（S00—S12 全部已覆盖）")
set_cell(T[62], 14, 2, "engine/、tests/、backend/tests/")
set_cell(T[62], 14, 3, "已跑通（S00 与主数据集 C1—C5 零失败；pytest 163 passed）")

# ================================================================ 第 7 章
set_cell(T[63], 4, 1, "4.1—4.9 九段（对应 engine/batch.py、candidate.py、transfer.py、reason.py、precheck.py、check.py）")
set_cell(T[63], 4, 3, "就绪（九段均为现行引擎函数）")
set_cell(T[63], 5, 1, "manual_expect_v1.json、manual_expect_s01/s02/s03/s04/s07.json 与 compare_expect.py")
set_cell(T[63], 5, 3, "已落盘（compare_expect.py 比对零差异）")
set_cell(T[63], 8, 1, "4.8 重跑与重跑比对；4.8.1 分批续跑与运行快照")
set_cell(T[63], 8, 3, "就绪（batch.rerun / compare_runs / continue_run；scripts/rerun_check.py 四类结果逐条一致）")
ri = add_row(T[63], len(T[63].rows) - 1)
fill_row(T[63], ri, ["运行快照与历史回看", "input_run_{run_id}.db + .meta.json、run_{run_id}.db + .meta.json、progress_{run_id}.json；open_run_conn 读快照回看", "M3、M4", "就绪（backend/app/services/snapshot_store.py、run_service.py）"])
# 表51 未决事项
fill_row(T[64], 2, ["Q2", "最小骨架用 Java 还是 Python", "已关闭：已定 Python 3.12 + SQLite 3.40+ + FastAPI，最小骨架与引擎落地（README.md、engine/、backend/）", "已关闭（M3）"])
fill_row(T[64], 3, ["Q3", "S02、S03、S11 专项小例是否并入主数据集", "已关闭：S01/S02/S03/S04/S07 独立成文件（tests/expect/），S11 独立 fixtures（tests/fixtures/s11 + tests/test_s11_dirty_import.py），不改主数据集", "已关闭（保持独立）"])
fill_row(T[64], 4, ["Q4", "是否引入“满额早停”优化（计划满额即退出后续轮次）", "已关闭：未引入额外早停；进轮前余额为 0 记 N-07，轮内用尽记 N-08（见 4.4、代码 4-4）", "已关闭（M3 压测后确认）"])
fill_row(T[64], 5, ["Q5", "界面原型是否属于阶段二交付", "已关闭：界面在阶段三实现，见 docs/04_系统实现与集成说明书（12 视图 / 45 路径）", "已关闭（教师确认）"])
set_par(265, "这张表每关闭一项就划掉一项，不要留在文档里当装饰。Q2—Q5 已关闭；Q1（组员姓名、学号与最终人数）仍待 M1 汇总后手写补全，不影响其余评审。")

# ================================================================ 附录 A
sectPr = body.find(qn("w:sectPr"))

# 以表5 的 XML 为模板构造 5 列对照表
app_tbl_el = copy.deepcopy(T[5]._tbl)
grid = app_tbl_el.find(qn("w:tblGrid"))
gcols = grid.findall(qn("w:gridCol"))
grid.remove(gcols[5])
widths = [620, 1520, 2060, 2060, 2472]  # twips，合计 8732 ≈ 15.4 cm
for gc, w in zip(grid.findall(qn("w:gridCol")), widths):
    gc.set(qn("w:w"), str(w))
for tr in app_tbl_el.findall(qn("w:tr")):
    tcs = tr.findall(qn("w:tc"))
    tr.remove(tcs[5])
    for tc, w in zip(tr.findall(qn("w:tc")), widths):
        tcPr = tc.find(qn("w:tcPr"))
        if tcPr is not None:
            tcW = tcPr.find(qn("w:tcW"))
            if tcW is None:
                tcW = OxmlElement("w:tcW"); tcPr.insert(0, tcW)
            tcW.set(qn("w:w"), str(w)); tcW.set(qn("w:type"), "dxa")
tblW = app_tbl_el.find(qn("w:tblPr")).find(qn("w:tblW"))
if tblW is not None:
    tblW.set(qn("w:w"), "8732"); tblW.set(qn("w:type"), "dxa")

app_rows = [
    ("序号", "章节/表号/图号", "原文（摘要）", "改后（摘要）", "依据"),
    ("1", "封面·文档信息表·页眉", "版本 V1.0 完整版（可评审）；编制日期 2026 年 12 月 __ 日；页眉版本号 V1.0", "版本 V2.0 按现完成系统回写（可评审）；编制日期 2026 年 12 月 21 日；页眉版本号 V2.0", "本文件修订要求"),
    ("2", "1.1 P12", "八段伪代码在第 4 章", "九段伪代码（代码 4-1—4-9）在第 4 章", "engine/batch.py:execute / continue_run"),
    ("3", "1.3 表1", "术语 10 条", "补 分批续跑、输入快照、运行快照与进度、数据哈希 4 条", "engine/batch.py、snapshot_store.py、precheck.py:data_hash"),
    ("4", "1.5 P25、表2、表3、表47", "V0.5 到 V1.0 的改动清单；表2/表47 仍写十二条关系、八段伪代码", "V1.0 到 V2.0 的改动清单（8 项）；表2、表47 同步为两子图十四条关系、九段伪代码（代码 4-1—4-9）", "本文件 1.5、2.2、4.9"),
    ("5", "2.2 图1", "plan 自关联“拆分 1:N”、父计划 FK；十二条关系", "去掉自关联；子图 a/b 重绘，补 R13 溯源（sim_run.rerun_of）、R14 版本限定（(year,ver)→sys_version）", "sql/schema.sql 25 个外键；2.3 节表5"),
    ("6", "2.3 P40、P42、表5", "十二条关系（R1—R12）", "十四条关系（R1—R14）；注明明细引用列与 parent_id 仅历史兼容", "schema.sql；engine/batch.py:rerun / continue_run"),
    ("7", "3.3.1 表11", "ctrl_b1—b4 为各批控制线（抬高门槛）", "仅作兼容保留，引擎不再用其抬高门槛", "engine/batch.py:load_params / effective_ctrl"),
    ("8", "3.3.5 表15", "ctrl_line：计划控制线，投档最低分门槛", "一、二批门线 = max(L, ctrl_line)；三、四批门线 = L", "engine/batch.py:effective_ctrl；R-PL-07、R-GR-05"),
    ("9", "3.3.7 P85、表17", "一次运行对应一次完整投档；param_json 含志愿上限", "scope_batch 0—4；param_json=L/G1/STEP/K/CTRL+continue_from/completed_batches；mode 1 首跑/2 重跑；rerun_of 兼作前序", "engine/batch.py:new_run / continue_run；schema.sql"),
    ("10", "3.3.9 P91、表19", "bid_log 每条记录带余额前值与后值（全部动作）", "只记决策点 ADMIT/REJECT/TRANS，SKIP/FREEZE 保留不写；缺日志轨迹 evidence=derived、余额 null", "engine/batch.py:_log / run_transfer；engine/reason.py"),
    ("11", "3.6 表22、P108、P110", "视图口径未提别名与过滤", "v_plan_quota 含 transfer_out、booked_remain（=actual_remain 别名）；v_result_summary 只统计 p.status=1；主库只留最新运行明细", "sql/schema.sql 视图定义"),
    ("12", "4.1 P126、P127", "流水线描述未区分一批与二至四批；每批三重循环", "一批按 zz.rank_no 单循环；二至四批三重循环；scope 0—4 语义", "engine/batch.py:_run_scope_loop"),
    ("13", "4.1 图2、P130", "每批开始前冻结余额；取候选“余额>0”；橙色带三、四批之间", "余额一次冻结；候选集不按余额过滤；结转在二批结束、三批开始前仅一次", "engine/batch.py:158—261；engine/candidate.py:fetch_round_candidates"),
    ("14", "4.2 表26、代码4-2", "P-01 版本生效…P-04 统招接收批次唯一…P-08 该运行已有录取", "P-01 数据版本与参数合法；P-03 控制线不低于 L（版本级+计划级）；P-04 统招接收批次与计划关系合法；P-08 三张明细表全局无残留", "engine/precheck.py:run（L251—382）"),
    ("15", "4.3—4.5 代码4-3/4-4/4-5", "按校逐条查询候选集；内层按学校分组；二批在 SQL 里加初中条件", "一批 ZZ_SQL 按考核排名；二至四批每计划取候选：SQL_ROUND 一次取全批再按 (school, junior) 分组并按计划门线过滤", "engine/batch.py:156—245；engine/candidate.py:58—121"),
    ("16", "4.7 代码4-7、P159、P161", "判定原因 + 汇总统计两段；未含 N-03 与批量判定", "judge / judge_many 单函数判定（含 N-03、N-07 用首次满额轮次），汇总统计由视图现算", "engine/reason.py:52—110、163—180"),
    ("17", "4.8 P164、P165、代码4-8", "重跑在临时库读原输入快照重演；重跑比对描述笼统", "rerun 校验 status=2、版本生效、data_hash 一致（409 E-RUN-HASH）；清三表；mode=2、rerun_of、参数与范围照抄；compare_runs 逐考生比 plan_id+seq_no、逐计划比净余额", "engine/batch.py:554—617"),
    ("18", "4.8 P167", "安全重置：置 4 中止后删该运行明细再重跑", "状态只写 0—3，4 为保留值（D-05）；预检阻塞/断言失败置 3 并按 run_id 回滚；重置改为 POST /api/runs/reset 备份后清空四表与快照；引擎不提交事务", "engine/batch.py:266—353；backend/app/services/run_service.py"),
    ("19", "4.8.1（新增）、图3、图4、代码4-9、表28", "无（V1.0 未写分批续跑、快照与状态图；表28 写 K=4）", "新增 4.8.1：scope_batch 0—4、continue_run 五条约束、输入快照/运行快照/进度/409 语义、状态流转；表28 改 K=3（档数 4）与 15 万实测", "engine/batch.py:381—545；snapshot_store.py；docs/压测报告.md"),
    ("20", "4.9 P171", "每轮结束写一条日志", "日志只记决策点（ADMIT/REJECT/TRANS），不写 FREEZE/SKIP；缺日志轨迹 evidence=derived、余额 null", "engine/batch.py:_log；engine/transfer.py:55—60"),
    ("21", "5.8 P215", "K09（610）是三批最后一个被录的人", "K14（628）是 H3 三批最后一个被录的人，628 即 H3 三批最低分", "tests/expect/manual_expect_v1.json"),
    ("22", "5.11 表42 表头", "末位考生（分数、志愿、序号）", "末位考生（分数、志愿、同分序号）", "sql/schema.sql v_result_summary.last_tie_no"),
    ("23", "5.14 P240—P242、表41、表44", "标题“尚未覆盖的场景与专项小例”；S03、S11 暂未补；阶段二可举证十个", "标题改为“专项小例与覆盖补强”；tests/expect/ 含 s01/s02/s03/s04/s07；S11 在 tests/fixtures/s11 + tests/test_s11_dirty_import.py；S00—S12 全部已覆盖；S02 记 N-07、S04 投档顺序号 7", "tests/expect/、tests/fixtures/s11、tests/test_s11_dirty_import.py"),
    ("24", "6.1 表45", "M3 交付物“八段伪代码”", "九段伪代码（代码 4-1—4-9）", "本文件 4.1—4.9"),
    ("25", "6.4 P256、表49", "伪代码“共八段”；场景覆盖“其余待专项”", "九段；S00—S12 全部已覆盖；实测 pytest 163 passed、tests_qa 16 passed、qc_all 13 项 PASS", "tests/、scripts/rerun_check.py、命令输出"),
    ("26", "7.1 表50", "算法伪代码八段；无运行快照接口；预期文件仅列 s01/s02/s04/s07", "九段；新增“运行快照与历史回看”行；预期文件补 s03 并注明 compare_expect 零差异", "snapshot_store.py；tests/expect/"),
    ("27", "7.2 表51、P265", "Q2—Q5 待定", "Q2 已定 Python 3.12 + SQLite 3.40+ + FastAPI；Q3—Q5 已关闭；Q1 仍待填", "README.md、docs/04_系统实现与集成说明书"),
    ("28", "全文计数", "测试 146 等旧计数", "pytest tests 52 + backend/tests 111 = 163 passed；tests_qa 16 passed；qc_all 13 项 PASS / 179 passed", "2026-12-21 命令输出"),
    ("29", "5.11 表42、5.12", "小数据集关键数字（未变）", "初始 34、调入 7、调出 7、净有效 34、已录 15、净余 19、14 轮、5 笔结转、K16→N-01；compare_expect 零差异", "scripts/compare_expect.py 输出"),
]
# T5 克隆后带表头 + 12 条数据行；克隆第 1 条数据行补足到 len(app_rows)-1 条
need_data = len(app_rows) - 1
while len(app_tbl_el.findall(qn("w:tr"))) - 1 < need_data:
    app_tbl_el.append(copy.deepcopy(app_tbl_el.findall(qn("w:tr"))[1]))


def _tc_set(tc, text):
    ps = tc.findall(qn("w:p"))
    tmpl = copy.deepcopy(ps[0])
    for p in ps:
        tc.remove(p)
    np = copy.deepcopy(tmpl)
    _rewrite_p(np, text, True)
    tc.append(np)


for tr, vals in zip(app_tbl_el.findall(qn("w:tr")), app_rows):
    for tc, v in zip(tr.findall(qn("w:tc")), vals):
        _tc_set(tc, v)

sectPr.addprevious(app_tbl_el)
app_intro = copy.deepcopy(P[263]._p)
app_tbl_el.addprevious(app_intro)
_rewrite_p(app_intro, "下表逐条记录 V2.0 相对 V1.0 的全部改动：序号、章节/表号/图号、原文摘要、改后摘要与依据（文件:函数 / 规则编号 / 命令输出）。正文与表、图中的改动均可在本表逐条定位。", True)
app_head = copy.deepcopy(P[258]._p)
app_intro.addprevious(app_head)
_rewrite_p(app_head, "附录 A  修订对照表", True)
Paragraph(app_head, P[263]._parent).paragraph_format.page_break_before = True

# ---- 页眉版本号 V1.0 → V2.0
for sec in doc.sections:
    for p in list(sec.header.paragraphs) + list(sec.first_page_header.paragraphs):
        for r in p.runs:
            if "V1.0" in r.text:
                r.text = r.text.replace("V1.0", "V2.0")
                r.font.color.rgb = BLUE

# ---- 按要求不做彩色留痕：把构建过程中加上的蓝色全部还原为正文默认黑色
def _strip_blue(root):
    for c in list(root.iter(qn("w:color"))):
        if (c.get(qn("w:val")) or "").upper() == BLUE_HEX:
            c.getparent().remove(c)


_strip_blue(doc.element)
for sec in doc.sections:
    for hf in (sec.header, sec.first_page_header, sec.even_page_header, sec.footer):
        _strip_blue(hf._element)

doc.save(OUT)
print("saved", OUT)
print("paragraphs", len(doc.paragraphs), "tables", len(doc.tables), "images", len(doc.inline_shapes))