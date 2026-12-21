# tests_qa —— 独立 QA 回归测试文件夹

本文件夹存放独立 QA 测试（Docker Compose 部署 + 黑盒接口探测 + 引擎脚本探测，
2026-12-19 首轮、2026-12-20 复测报告修复、2026-12-21 生成器验收标准改造）沉淀下来的回归测试，与 `tests/`（引擎测试）、
`backend/tests/`（后端接口测试）并列但不混放，可单独运行：

```powershell
# 在仓库根目录
.venv\Scripts\python.exe -m pytest -p no:warnings tests_qa --tb=short -o addopts='' -q
# 当前预期：17 passed
```

运行依赖与 `backend/requirements.txt` 相同（fastapi / httpx / pytest 等），夹具见
`tests_qa/conftest.py`，会在临时目录自行建库灌数，不读写 `data/` 下的运行库。

## 文件说明

| 文件 | 覆盖范围 |
|---|---|
| `test_qa_api.py` | 接口层正式回归 14 条：复测报告 S2—S10 接口修复（未知版本 404、学校引用删除 409/软删隐藏、生成 seed/year/ver 校验与响应逻辑文件名、bucket 合法性、导出文件名编码、未知 `/api` 路由统一错误体、学校判重与 SQLite 文本脱敏、实验报告路径脱敏、跨类型结果/未知考生志愿/非法分页）、导出全量校验、重复 run_code 归档、reset 备份清理、未知版本预检 |
| `test_qa_generator.py` | 数据生成器 `scripts/gen_bigdata.py` 的边界与默认规模契约（3 条：自动前 10% G1 与 K 反算、默认 50% 配额、显式 `base_g1/grad_cnt` 覆盖；BUG-QA-08 已转正） |

## 历史问题闭环状态

原 7 条带 `@pytest.mark.xfail(strict=False)` 的问题探测用例已全部随 2026-12-20 修复转为正式回归：

| 编号 | 现状 | 对应回归 |
|---|---|---|
| BUG-QA-01 | 已修复：未知数据版本返回 404 `E-NOT-FOUND` 且不留快照 | `test_run_unknown_version_returns_404_without_snapshot` |
| BUG-QA-02 | 已修复并明确严格语义：有引用学校删除 409 可读冲突，未引用学校才允许软删并默认隐藏 | `test_referenced_school_delete_rejected_and_unused_school_soft_deleted` |
| BUG-QA-03 | 已修复：非法 `bucket` 返回 400 `E-VAL-001`，合法桶宽回显与实际分桶一致 | `test_score_distribution_bucket_validation_and_consistency` |
| BUG-QA-04 | 已修复：导出 `filename*` 对斜杠编码且清洗 `run_code` 路径字符 | `test_export_filename_encodes_slash` |
| BUG-QA-05 | 已修复：未匹配 `/api` 路由无条件返回统一 404 错误体（不依赖 `frontend/dist`） | `test_unknown_api_routes_unified_error_body` |
| BUG-QA-06 | 已修复：学校非法入参返回 400/422 `E-VAL-001` 业务文案，编号冲突 409 可读文案，无 SQLite 约束文本 | `test_create_school_validation_and_duplicate_do_not_leak_sqlite` |
| BUG-QA-07 | 已修复：对照实验报告 `db` 仅返回逻辑文件名，不暴露绝对路径 | `test_experiment_report_hides_server_absolute_path` |

> S1 预置实验库干净环境失败已由 `backend/tests/test_experiments.py::test_preset_s05_builds_missing_case_db_in_temp_dir` 覆盖；
> 完整验收记录见 `docs/验收记录.md` 第 18 节与第 24 节（2026-12-21 生成器验收标准改造复验）。