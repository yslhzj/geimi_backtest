# geimi_backtest — 中国 A 股 ETF 多策略统一回测与评估基准仓

本仓库用于**版本化固化**统一日频回测基准引擎（`etf_bench_engine`），并将每一次多策略回测实验以**独立项目（`projects/YYYYMMDD_pXX_<slug>/`）**的形式归档追踪，确保跨会话、跨策略、跨数据集的评测结果严格可复现、可横向对比。

## 当前基座状态

| 组件 | 当前版本 | 状态与指纹 |
|---|---|---|
| 测试与评估方案 | `v1.1.0` | 经三路独立审计重构封版，Code-First 门禁全绿（[查看方案](./docs/TEST_AND_EVALUATION_PLAN_v1.0.0.md)） |
| 基准引擎 `etf_bench_engine` | **`v1.0.0`（已冻结）** | `core_sha256`: `8d5cc114acf4093d476f6c3e8f2859500802029076dff53f35724df63e7f4710`，10 项黄金回归测试全绿（2.9s） |
| 实盘基准口径 | `LIVE_100K_FREE5_COMM0P5BPS_SLIP5BPS` | 10 万元本金、免 5、万 0.5 佣金、0.05% 主滑点（含 0.15%/0.25% 压测） |
| 标准测试池 | Pool-A (355 T+1) / Pool-B (129 T+0) / Pool-C (484 全资产) | 基于清洗数据包，截止日对齐 `2026-12-11` |

## 3 秒自检命令

```bash
cd engine && PYTHONPATH=. python3 -m etf_bench_engine.verify
```

## 仓库目录结构

- `docs/TEST_AND_EVALUATION_PLAN_v1.0.0.md`：完整的测试方案、绝对锚点评估方案与实盘熔断协议（`v1.1.0`）
- `docs/adr/`：关键架构决策记录（ADR-0001 至 ADR-0003）
- `scripts/validate_spec.py`：Code-First 方案确定性校验门禁脚本
- `GLOSSARY.md`：项目统一领域术语表
- `CHANGELOG.md`：全局版本演进与项目归档日志
- `engine/`：版本化冻结的 `etf_bench_engine v1.0.0` 核心包与 10 项黄金回归测试套件
- `projects/`：每次回测的独立归档项目目录（含代码快照、六维 `run_manifest.json` 指纹与评估报表）

## 历史回测项目索引

| 项目编号 | 目录 | 引擎版本 | 数据截止日 | 核心结论 |
|---|---|---|---|---|
| — | *尚无已执行项目，待接入 10 个策略后生成 `p01`* | `1.0.0` | `2026-12-11` | — |
