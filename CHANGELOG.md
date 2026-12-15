# Changelog

本项目严格遵循语义化版本规范（Semantic Versioning），自动记录基准方案、冻结引擎与每次独立回测项目的演进。

## [engine-v1.0.0] - 2026-12-14

### Added
- 正式构建并冻结统一日频回测基准引擎 **`etf_bench_engine v1.0.0`**（`core_sha256 = 8d5cc114acf4093d476f6c3e8f2859500802029076dff53f35724df63e7f4710`）：
  - `config.py`：锁定 `LIVE_100K_FREE5_COMM0P5BPS_SLIP5BPS` 实盘口径、三档滑点、三层时间窗与 Pool-A/B/C 10 万元可落地主躺平基线。
  - `data_loader.py`：实现全局无条件 OHLC 毛刺清洗、交易面板与估值面板物理分离、无未来函数滚动前复权、20%/10% 涨跌停板块分轨与底层数据本体 SHA-256 直算。
  - `strategy_api.py`：实现物理截断 $t \le T$ 的策略契约、T+0 盘前确定性硬条件单接口与预留 `iopv` 钩子。
  - `engine.py`：实现确定性四步不复权撮合状态机（除权除息 + 4 日分红在途期 → 先卖后买 → 买单等比缩容零负现金 → T+0 盘前条件单保守优先止损 → 停牌 LOCF 盯市）。
  - `metrics.py`：实现 5 道一票否决硬门禁、绝对分段线性 100 分制裁判尺、DSR 衰减夏普、20 日移动块自助法、客观月度三态切分、下行尾部相关性矩阵与 1.5% 货币增强对照。
  - `manifest.py` & `verify.py`：实现六维防篡改 `run_manifest.json`、跨项目可比拦截与 3 秒自检命令。
  - `tests/test_golden_regression.py`：内置 10 项黄金回归测试（含真实 355/129/484 池验证与两次运行 CSV 字节级一致断言），全套耗时 < 3 秒全绿通过。
  - `requirements.lock` & `pyproject.toml`：冻结核心科学计算库版本。

## [0.2.0-spec] - 2026-12-14

### Changed
- 依据三路独立只读审计（QM / AM / LR）与主控 L1–L4 仲裁，将《中国 A 股 ETF 多策略统一回测测试方案与客观评估方案》就地重构升级至 **`v1.1.0`**（P0=0，Code-First 门禁全绿）。
- 同步更新 `GLOSSARY.md`、`docs/adr/0002-benchmark-capital-fees-and-pools.md` 与 `scripts/validate_spec.py`。

## [0.1.0-spec] - 2026-12-14

### Added
- 初始化 `geimi_backtest` 仓库与目录治理结构（`docs/`、`engine/`、`projects/`）。
- 发布《中国 A 股 ETF 多策略统一回测测试方案与客观评估方案（v1.0.0）》。
- 建立领域统一术语表 `GLOSSARY.md` 与 `ADR-0001` 至 `ADR-0003`。
