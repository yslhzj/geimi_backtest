# projects/ — 独立回测项目归档区

每一次回测实验均以独立子目录形式存放在此，命名规范：`YYYYMMDD_pXX_<slug>/`（例如 `20261214_p01_10strat_etf_bench/`）。

## 每个项目目录必须包含
- `README.md`：实验目标、参评策略清单、Top 3 结论与关键发现
- `run_manifest.json`：引擎版本/代码哈希、数据清单哈希、规则配置与策略参数哈希
- `strategies/`：本次参评策略代码快照
- `reports/`：硬门禁结果、100 分制评分排行榜、净值对比 CSV、相关性矩阵与可视化图表
- `CHANGELOG.md`：本项目内修订日志
