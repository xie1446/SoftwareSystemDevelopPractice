# tests_qa —— 独立 QA 回归测试文件夹

本文件夹专门存放一次独立 QA 测试（Docker Compose 部署 + 黑盒接口探测 + 引擎脚本探测，
2026-12-19）沉淀下来的回归测试，与 `tests/`（引擎测试）、`backend/tests/`（后端接口测试）
并列但不混放，可单独运行：

```powershell
# 在仓库根目录
python -m pytest tests_qa -q
```

运行依赖与 `backend/requirements.txt` 相同（fastapi / httpx / pytest 等），夹具见
`tests_qa/conftest.py`，会在临时目录自行建库灌数，不读写 `data/` 下的运行库。

## 文件说明

| 文件 | 覆盖范围 |
|---|---|
| `test_qa_api.py` | 接口层回归：导出全量校验、重复 run_code 归档、reset 备份与清理、未知版本预检，以及 7 条带 `xfail` 的问题探测用例 |
| `test_qa_generator.py` | 数据生成器 `scripts/gen_bigdata.py` 的边界与默认规模契约（BUG-QA-08 已修复并转为正式回归用例） |

## 关于 `xfail` 用例

标记 `@pytest.mark.xfail(strict=False, reason="BUG-QA-xx: ...")` 的用例对应测试时发现、
当前实现与预期不符的问题，断言写的是「期望行为」：

- 现在：suite 仍为绿色（XFAIL）；
- 问题修复后：会自动变为 XPASS 且不导致失败，可据此删除对应 `xfail` 标记转为正式回归。

| 编号 | 位置 | 摘要 |
|---|---|---|
| BUG-QA-01 | `test_qa_api.py` | `POST /api/runs` 对不存在的数据版本返回 500 `E-INTERNAL`，应为 4xx |
| BUG-QA-02 | `test_qa_api.py` | `DELETE /api/schools/{id}` 仅置 `status=0`，学校仍在列表且仍参与预检/投档 |
| BUG-QA-03 | `test_qa_api.py` | `/stats/score-distribution` 对非法 `bucket`（如 7）按 10 分桶但响应回显 7 |
| BUG-QA-04 | `test_qa_api.py` | 导出 `Content-Disposition` 的 `filename*` 未对 `/` 做百分号编码 |
| BUG-QA-05 | `test_qa_api.py` | 未匹配的 `/api` 路由返回框架默认 `{"detail": "Not Found"}`，缺统一错误体 |
| BUG-QA-06 | `test_qa_api.py` | `POST /api/schools` 非法入参返回 409 并暴露 SQLite `CHECK constraint` 约束名 |
| BUG-QA-07 | `test_qa_api.py` | 对照实验报告 `db` 字段返回服务器绝对路径 |

> BUG-QA-08（`high_schools < 3` 时生成器崩溃）已在 main 的 `fc200ae` 修复，
> `test_gen_bigdata_high_schools_less_than_three` 已去掉 `xfail` 作为正式回归用例保留。

> 备注：新建测试环境（没有 `data/case_slide.db`）下，仓库原有的
> `backend/tests/test_experiments.py::test_preset_s05_adjust_volunteer_improves_result`
> 会失败（`run_preset` 内 `build_cases.build()` 不认测试 monkeypatch 的 `CASE_SLIDE_DB`），
> 首次运行后生成了该文件，再次运行即通过；该用例不在本文件夹内，此处仅作记录。