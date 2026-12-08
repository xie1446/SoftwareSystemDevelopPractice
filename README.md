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
& ".venv\Scripts\python.exe" -m pytest -q            # 5 条测试应全绿
```

## 验证是否跑通

三条命令，输出对得上就说明环境和数据都正常。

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

预期：C1—C5 全部 PASS，末行 `共 5 条断言，通过 5，失败 0`。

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
6. `engine/check.py` —— C1—C5 五条守恒断言的具体口径
7. `tests/` —— 主推演、金标准小例、人工预期自洽体检

## 目录结构

```
sql/schema.sql          建表脚本，唯一的表结构来源
scripts/                一次性工具：建库、灌数、导入校验、人工预期比对
engine/                 业务核心（额度、候选、投档、结转、断言）
tests/                  pytest 用例与人工预期基准 tests/expect/manual_expect_v1.json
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
4. 专项小例 S02、S03、S11 未做（阶段二 5.14 承诺 W3 补）
5. 阶段二说明书仍为 V1.0，第 3 章建表脚本待修订为 SQLite 方言（与实际 `sql/schema.sql` 对齐）
