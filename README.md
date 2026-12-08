# 广州中考公办高中录取模拟系统（简化版）

《软件系统开发实践》课程设计。用四个批次、一条「梯度 → 志愿序号 → 分数」优先链和一次名额结转，
模拟广州市公办普通高中的录取过程，并把任务书要求的五条系统约束 C1—C5 写成每次运行后自动执行的断言。

**当前进度：阶段二（建模与预测试）完成**，阶段三（系统实现）未开始。

- 规则来源：阶段一《需求与计划阶段说明书》第 3 章 72 条规则（编号 PL / GR / ZZ / TD / TF / JZ / TJ / YX / JY）
- 技术基线：Python 3.12 + SQLite 3.40+（见阶段一表27）。Python 只负责轮次调度与判分，
  候选筛选、分组排序、批量写入全部下推 SQL

## 环境要求

- Python 3.12（本项目在 3.12.7 上验证，SQLite 3.45.3 随 Python 内置）
- Git
- 不需要装数据库服务：数据就是一个 `data/zk_sim.db` 文件

## 快速开始（5 分钟）

在工程根目录依次执行（Windows PowerShell）：

```powershell
python -m venv .venv
& ".venv\Scripts\python.exe" -m pip install -r requirements.txt
& ".venv\Scripts\python.exe" scripts\init_db.py      # 建库、建 10 张表与 3 个视图
& ".venv\Scripts\python.exe" scripts\seed.py         # 灌 16 人小数据集
& ".venv\Scripts\python.exe" scripts\check_data.py   # 导入校验 V-01—V-08，应全部 0 行
& ".venv\Scripts\python.exe" engine\batch.py         # 跑一次完整投档
& ".venv\Scripts\python.exe" scripts\compare_expect.py    # 与 manual_expect_v1.json 逐格对比，应零差异
& ".venv\Scripts\python.exe" scripts\rerun_check.py      # 同快照重跑，四类结果应逐条一致
& ".venv\Scripts\python.exe" -m pytest -q               # 27 条测试应全绿
```

## 验证是否跑通

一条命令全跑完（建库、灌数、校验、投档、断言、预期、四场景、重跑、说明书与字段字典一致、预检、原因码、重跑语义、全量测试）：

```powershell
& ".venv\Scripts\python.exe" scripts\qc_all.py    # 13 项全 PASS，退出码 0
```

下面三条是拆开看的细节。

**1. 跑投档，看数字**

```powershell
& ".venv\Scripts\python.exe" engine\batch.py
```

预期：

```
[ok  ] run_id=1 轮次=14 录取=15 结转=5 笔/7 个名额
[ok  ] 初始 34 转入 7 有效 41 已录 15 账面余 26
```

并打印 11 个计划的「初始 / 转入 / 有效 / 录取 / 余额」和未录取名单（K16 598，原因 N-01）。

**2. 验五条系统约束**

```powershell
& ".venv\Scripts\python.exe" engine\check.py
```

预期：七个 PASS 行（C1、C2、C3、C4-计划、C4-学校、C4-批次、C5），末行 `共 7 条断言，通过 7，失败 0`。
`engine/batch.py` 收尾也会自动跑这七条，任一 FAIL 会把 `sim_run.status` 置 3 并在 `remark` 里写失败编号。

**3. 和人工预期逐格对比**

```powershell
& ".venv\Scripts\python.exe" scripts\compare_expect.py
```

预期：`[PASS] 逐格对比无差异`。

## 代码怎么读（按这个顺序）

1. `sql/schema.sql` —— 十张表、三个视图、15 个索引、25 个外键。先看表，知道有哪些数据
2. `engine/quota.py` —— 名额账本：初始名额、转入、有效名额、实时余额
3. `engine/candidate.py` —— 某一轮的候选集怎么用一条 SQL 捞出来（含三段排序键）
4. `engine/batch.py` —— 投档主循环：一批 → 二批 → 结转 → 三批 → 四批
5. `engine/transfer.py` —— 名额结转为什么只做一次、幂等键怎么生效
6. `engine/check.py` —— C1—C5 五条断言的具体口径（C3 管录取合法性，C4 分计划/学校/批次三级对账）
7. `engine/precheck.py` —— 说明书 4.2 的 12 项运行预检（8 阻塞 + 4 警告），投档前先过一遍
8. `engine/reason.py` —— 说明书 4.7 的未录取原因判定，N-01—N-10 按命中顺序返回
9. `tests/` —— 主推演、金标准小例、人工预期自洽体检、断言故障注入（证明每条断言能 FAIL）、S01/S02/S04/S07 场景对照、预检/原因码/重跑语义、同快照重跑一致性

## 目录结构

```
sql/schema.sql          建表脚本，唯一的表结构来源
scripts/                一次性工具：建库、灌数、导入校验、人工预期比对、重跑比对、一键质检
engine/                 业务核心（额度、候选、投档、结转、断言、预检、原因码）
tests/                  pytest 用例；人工预期在 tests/expect/（v1 主数据集 + s01/s02/s04/s07 四份专项）
docs/                   阶段文档（01 阶段一、02 阶段二、03 交接说明）
data/zk_sim.db          运行时数据库，不进版本库（.gitignore 已挡）
```

## 小数据集与参数

- 参数：最低控制线 L=600，第一梯度线 G1=720，间隔 Δ=40，梯度档 K=⌈(G1−L)/Δ⌉=3（合计 4 档：
  ≥720 / 680—719 / 640—679 / 600—639）
- 批次控制线：一批 650、二批 620、三批 600、四批 600；志愿上限 1 / 3 / 6 / 6
- 四所高中：H1（自招，总 10）、H2、H3（各 10、8）、H4（四批，6）；两所初中 C1、C2
- 16 名考生、11 条计划（1 自招 + 6 名额分配 + 3 三批统招 + 1 四批统招）、34 个初始名额、70 条志愿

## 文档

- `docs/01_需求与计划阶段说明书.docx`：业务规则 72 条、必测场景 S00—S12、未录取原因 N-01—N-10、技术基线表27
- `docs/02_建模与预测试阶段说明书_V1.0.docx`：ER 图、十表全字段、三视图、导入校验、八段伪代码、16 人全轮次推演、人工预期规范
- `docs/03_交接说明.md`：阶段三要接什么、接口契约、已知遗留

## 协作约定

- `main` 保持可运行，个人改动开分支 `feat/xxx`、`fix/xxx`，合并走 PR
- 提交信息：`feat|fix|docs|test|chore(范围): 说明`，例：`feat(engine): 结转幂等`
- 不提交：`.venv/`、`data/*.db`、`__pycache__/`（`.gitignore` 已覆盖）
- 数据不一致时先跑 `scripts/check_data.py`，别手改库

## 已知遗留（阶段三要接的）

1. 接口层未做：计划 `POST /runs`、`GET /runs/{id}/result`，目前只能命令行跑引擎
2. 前端未做：Vue 3 + Element Plus + ECharts 的填报与结果页
3. 大数据压测未做：15 万考生 / 约 150 所高中一次完整投档耗时未知（基线要求 W4 压测，超 10 分钟切 PostgreSQL 16）
4. 专项小例：S01、S02、S04、S07 已完成（`tests/expect/` 四份预期 + `tests/test_scenarios.py`）；
   S03（同一子计划内同分比拼）、S11（脏数据导入）仍未做
5. 视图是全表聚合口径：库里同时存两次运行的明细会串号，`engine/precheck.py` 的 P-08 会直接拦住
   （要求先清空运行明细），做多运行对比功能前必须把视图改成按 run_id 过滤
