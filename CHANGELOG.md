# Changelog

本项目严格遵循语义化版本规范（Semantic Versioning），自动记录基准方案、冻结引擎与每次独立回测项目的演进。

## [0.1.0-spec] - 2026-12-14

### Added
- 初始化 `geimi_backtest` 仓库与目录治理结构（`docs/`、`engine/`、`projects/`）。
- 发布《中国 A 股 ETF 多策略统一回测测试方案与客观评估方案（v1.0.0）》（`docs/TEST_AND_EVALUATION_PLAN_v1.0.0.md`）。
- 建立领域统一术语表 `GLOSSARY.md` 与三份核心架构决策记录：
  - `ADR-0001`：放弃 Backtrader，采用版本化冻结的自研统一日频回测引擎。
  - `ADR-0002`：采用 10 万本金免五万 0.5 实盘基准、T+1/T+0 三池对照与统一裁判尺选 Top 3。
  - `ADR-0003`：采用三层时间窗（16Y/9Y/4Y）、三档滑点压测（0.05%/0.15%/0.25%）、35% 回撤门禁与 GitHub 分项目版本治理。
- 配置 `.gitignore`，确保大体积 Parquet 数据包与敏感凭据不入库，统一通过 `DATA_MANIFEST.json` 哈希校验。
