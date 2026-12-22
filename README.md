# 广州中考公办高中录取模拟系统（简化版）

《软件系统开发实践》课程设计。用四个批次、一条「梯度 → 志愿序号 → 分数」优先链和一次名额结转，
模拟广州市公办普通高中的录取过程，并把任务书要求的五条系统约束 C1—C5 写成每次运行后自动执行的断言。

**当前进度：阶段三（实现与集成）已完成，并已按任务书、阶段一规则及《复测问题汇总报告》完成业务正确性、数据一致性、接口契约与错误脱敏修复（含 2026-12-20 第二轮审计、S1—S11 复测修复及第三至第六轮独立审计修复）**。后端 43 个 `/api` 路径（60 个 HTTP 操作）、Vue 3 前端 12 个页面（数据 CRUD、版本参数配置、按批连续投档、历史快照回看、输入快照重跑、四级统计、原因下钻与 CSV/XLSX 导出）、**172 条自动化测试 + 17 条独立 QA 回归**、Docker Compose 部署（前端 8080，后端宿主机 8001）均已落地。2026-12-21 已按最新验收标准改造 15 万模拟数据生成器并生成新验收库 `data/zk_gen_20261222_150000.db`：150000 考生、16686 计划、75000 初始名额（50%）、1200600 志愿、自动前 10% 第一梯度线 G1=693（K=5）、6000 条滑档特例（4%）；P-01—P-12 预检阻塞 0，完整投档 C1—C5 7/7 PASS，生成 61.87 s、完整投档 317.45 s（含内部预检与断言；目标 300 s、硬上限 600 s）、统计总览冷调用 16.62 s。详见 `docs/04_系统实现与集成说明书.md`、`docs/阶段三变更说明.md`、`docs/验收记录.md` 与 `docs/压测报告.md`。

- 规则来源：阶段一《需求与计划阶段说明书》第 3 章 72 条规则（编号 PL / GR / ZZ / TD / TF / JZ / TJ / YX / JY）
- 技术基线：Python 3.12 + SQLite 3.40+（见阶段一表27）。Python 只负责轮次调度与判分，
  候选筛选、分组排序、批量写入全部下推 SQL

## 环境要求

- Python 3.12（本项目在 3.12 上验证，SQLite 3.53.1；本地运行测试/后端需要）
- Node.js（仅本地前端开发与构建需要；Docker 构建由容器内 Node 22 完成，不依赖本机 Node）
- Docker Desktop（使用容器部署时安装；已验证 Docker 29.10.2 / Docker Compose v5.8.1）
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
& ".venv\Scripts\python.exe" -m pytest -p no:warnings tests backend\tests -q   # 主测试集应全绿（当前 172 条）
```

## 一键启动（Docker）

先启动 Docker Desktop，再双击项目根目录的批处理脚本：

- **`启动Docker部署.bat`**：检查 Docker 后进入 `deploy/` 执行 `docker compose up -d --build`，等待后端健康检查通过并自动打开 `http://localhost:8080`；
- **`停止Docker部署.bat`**：执行 `docker compose down` 停止并移除容器，保留 `data/` 目录数据。

当前容器端口映射：

- 前端入口：`http://localhost:8080`（nginx 托管前端构建产物，并将 `/api/` 反向代理到容器内 `backend:8000`）
- 后端调试：`http://127.0.0.1:8001/api/health`（宿主机 8001 映射容器 8000；本机直接运行的 uvicorn 仍使用 8000）

容器将项目根目录 `data/` 挂载到 `/app/data`；数据库已存在时不会覆盖，首次启动会自动执行 `init_db.py` + `seed.py`。修改源码后重新运行 `启动Docker部署.bat` 即会重建镜像；后端依赖默认使用清华 PyPI 镜像，可用 `--build-arg PIP_INDEX_URL=...` 覆盖。

旧版 `启动系统.exe` 已移除，不再需要本机 Python/npm 启动界面。

## 阶段三：启动后端与前端

大数据查看：数据管理按标签加载，志愿需输入考生编号。统计和结果总览的大表格在浏览器内每页显示 50 行，计划完成率图跟随计划表翻页。首次查询仍需下载完整统计数据。相同运行和参数的报表请求共享结果，浏览器内存最多保留 10 项，每项有效期 2 分钟。通过页面修改数据或切换库会使缓存失效，直接更换数据库文件后应刷新页面。

```powershell
# 后端（仓库根目录）
& ".venv\Scripts\python.exe" -m pip install -r backend\requirements.txt
& ".venv\Scripts\python.exe" -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
# 打开 http://127.0.0.1:8000/api/docs

# 前端（另开终端）
cd frontend
npm install
npm run dev      # http://localhost:5173，/api 代理到 8000
npm run build    # 产物 dist/，应零错误零告警

# 容器（需 Docker，Windows 也可直接双击 启动Docker部署.bat）
cd deploy
docker compose up -d --build   # 前端 http://localhost:8080，后端健康检查 http://127.0.0.1:8001/api/health
# 停止：docker compose down（或双击 停止Docker部署.bat）
```

后端与全量测试：

```powershell
& ".venv\Scripts\python.exe" -m pytest -p no:warnings tests backend\tests --tb=short -o addopts='' -q   # 172 passed（tests 60 + backend/tests 112）
& ".venv\Scripts\python.exe" -m pytest -p no:warnings tests_qa --tb=short -o addopts='' -q             # 17 passed（独立 QA 回归）
```

大数据、脏数据导入与滑档对照实验：

```powershell
& ".venv\Scripts\python.exe" scripts\gen_bigdata.py --out data\zk_gen_20261222_150000.db --students 150000 --schools 150 --juniors 500 --seed 20261222 --base-l 500 --grad-step 40
& ".venv\Scripts\python.exe" scripts\check_data.py --db data\zk_gen_20261222_150000.db   # V-01—V-08 全部 0 行
# 完整投档验证应在独立副本上进行（run_engine 会写入运行/录取/日志明细，勿直接写回验收库）；本轮实测结果见 docs/压测报告.md
& ".venv\Scripts\python.exe" scripts\build_cases.py       # 26 项对照（含 S05/S03 调整志愿实测）
& ".venv\Scripts\python.exe" scripts\import_data.py --kind student --file tests\fixtures\s11\s11_bad_score.csv
```

## 验证是否跑通

一条命令全跑完（建库、灌数、校验、投档、断言、预期、四场景、重跑、说明书与字段字典一致、预检、原因码、重跑语义、全量测试）：

```powershell
& ".venv\Scripts\python.exe" scripts\qc_all.py    # 13 项全 PASS，退出码 0；在临时副本库运行，不触碰 data\zk_sim.db
```

下面三条是拆开看的细节。

**1. 跑投档，看数字**

```powershell
& ".venv\Scripts\python.exe" engine\batch.py
```

预期：

```
[ok  ] run_id=1 轮次=14 录取=15 结转=5 笔/7 个名额
[ok  ] 初始 34 调入 7 净有效 34 已录 15 净余 19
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
启动Docker部署.bat      一键构建并启动容器（健康检查后打开浏览器）
停止Docker部署.bat      一键停止并移除容器（保留 data/ 数据）
.dockerignore           排除 data/.venv/node_modules 等 Docker 构建上下文
tools/                  旧版启动器源码与编译脚本（已停用；对应启动系统.exe 已删除，仅作历史保留）
backend/                FastAPI 应用（routers → services → repositories / engine_adapter）
frontend/               Vue 3 + Vite + TypeScript + Element Plus + ECharts
deploy/                 Dockerfile.backend / Dockerfile.frontend / nginx.conf / docker-compose.yml / entrypoint.sh
scripts/                一次性工具：建库、灌数、导入校验、人工预期比对、重跑比对、一键质检、大数据、压测、滑档案例
engine/                 业务核心（额度、候选、投档、结转、断言、预检、原因码）
tests/                  pytest 用例；人工预期在 tests/expect/（v1 主数据集 + s01/s02/s04/s07 四份专项）
docs/                   阶段文档（01 需求、02 建模、03 交接、04 实现与集成、验收记录、互审表、压测与滑档报告）
data/zk_sim.db          运行时数据库，不进版本库（.gitignore 已挡）
```

## 小数据集与参数

- 参数：最低控制线 L=600，第一梯度线 G1=720，间隔 Δ=40，梯度档 K=⌈(G1−L)/Δ⌉=3（合计 4 档：
  ≥720 / 680—719 / 640—679 / 600—639）
- 批次门槛：一、二批取 `max(L, 计划控制线)`（计划未设置时取 L；小数据集 H1—H3 一批计划显式控制线 650、二批计划显式控制线 620），三、四批统一以 L=600 为门槛；`sys_version.ctrl_b1..b4` 仅作为生成默认值且默认等于 L，不再隐式抬高门槛。志愿上限 1 / 3 / 6 / 6。
- 在系统管理页编辑版本参数时，可手填 G1 或点“按前 10% 计算”。例如 16 人取第 2 名的分数，第 2、3 名同分时均入第一档。系统同时填入 K，点“保存并校验”后生效。无考生或建议线不高于 L 时保留原值。
- 梯度参数支持任意合法档数：`L>0、G1>L、Δ>0、K=ceil((G1-L)/Δ)`，最后一档覆盖到 L；数据库 `ck_adm_grad` 只要求 `grad_no >= 1`。小数据集为 4 档（≥720 / 680—719 / 640—679 / 600—639）。
- 四所高中：H1（自招，总 10）、H2、H3（各 10、8）、H4（四批，6）；两所初中 C1、C2
- 16 名考生、11 条计划（1 自招 + 6 名额分配 + 3 三批统招 + 1 四批统招）、34 个初始名额、70 条志愿

## 文档

- `docs/01_需求与计划阶段说明书.docx`：业务规则 72 条、必测场景 S00—S12、未录取原因 N-01—N-10、技术基线表27
- `docs/02_建模与预测试阶段说明书_V1.0.docx`：ER 图、十表全字段、三视图、导入校验、八段伪代码、16 人全轮次推演、人工预期规范
- `docs/03_交接说明.md`：当前架构交接、接口/运行/快照口径、验证命令与当前限制
- `docs/04_系统实现与集成说明书.md`：架构、接口、实现、部署、追溯矩阵与决策记录（当前状态以此为准）
- `docs/阶段三变更说明.md`、`docs/验收记录.md`：阶段三变更与实测验收记录（含本轮修复补验节）

## 协作约定

- `main` 保持可运行，个人改动开分支 `feat/xxx`、`fix/xxx`，合并走 PR
- 提交信息：`feat|fix|docs|test|chore(范围): 说明`，例：`feat(engine): 结转幂等`
- 不提交：`.venv/`、`data/*.db`、`__pycache__/`（`.gitignore` 已覆盖）
- 数据不一致时先跑 `scripts/check_data.py`，别手改库

## 已知遗留

1. `bid_log` 只记录决策点，轨迹接口对缺失日志的志愿标 `evidence=derived`、余额给 `null`，不伪造。
2. `data/case_slide.db` 为聚焦志愿顺序的最小案例库，仅保留 P-11 非阻塞警告（界面显示 WARN），不作为计划切分验收数据。
3. 阶段二说明书封面与分工表中的成员姓名、学号待各组员人工补填。
4. 15 万考生验收库 `data/zk_gen_20261222_150000.db`（150 高中 / 500 初中 / 16686 计划 / 1200600 志愿 / G1=693 自动前 10% 边界 / K=5 / 75000 初始名额 / 6000 滑档特例）已完成 P-01—P-12 预检（阻塞 0）和完整投档验证：生成 61.87 s、预检 30.52 s、`data_hash` 5.83 s、完整投档 317.45 s（11493 轮，录取 74463 人，录取率 0.4964，未录取 75537 人）、C1—C5 7/7 PASS；明细与同环境对比见 `docs/压测报告.md`。旧 15 万基线库 `data/zk_big.db`（90000 名额、264.9 s 历史基线）保留未改；Docker 容器 `/tmp` 副本（源库从挂载盘复制 2.51 s，不改写挂载盘）实测完整投档 78.36 s、预检 10.85 s、C1—C5 7/7 PASS，未在 9p 挂载盘原地执行完整投档，口径详见 `docs/压测报告.md`。
5. 本机 `.venv` 未安装 `openpyxl`，XLSX 导出走标准库 zipfile 最小实现；如需复杂样式/公式可安装 openpyxl，接口与首行口径不变。
6. `summary` 导出在既有 11 列后追加净口径与末位考生扩展列，旧列序保持不变；只统计有效考生与有效计划（作废考生、停用计划不进入 active 口径）。当前未实现可选增强：停用计划操作人/时间留痕（R-PL-10）及细粒度权限/操作审计（R-YX-08、F-19）。
7. 同一数据库只保留一个数据版本的完整口径（`POST /meta/versions` 在已有版本时返回 409 `E-CONFLICT`），切换版本使用独立数据库文件；二批子计划按（高中，初中）扁平存储，`plan.parent_id` 仅历史兼容保留并拒绝非空写入。
