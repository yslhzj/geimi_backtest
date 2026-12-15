# engine/ — 冻结版统一日频回测基准引擎（`etf_bench_engine v1.0.0`）

本目录存放版本化冻结的 `etf_bench_engine` 核心包、依赖版本锁 `requirements.lock` 与 10 项黄金回归测试集。

## 快速自检（约 3 秒）

```bash
cd engine
PYTHONPATH=. python3 -m etf_bench_engine.verify
```

## 模块清单
- `etf_bench_engine/VERSION`：语义版本号（`1.0.0`）
- `etf_bench_engine/config.py`：冻结规则配置（10 万免五万 0.5、三档滑点、三层时间窗、按池 10 万主躺平基线）
- `etf_bench_engine/data_loader.py`：全局无条件 OHLC 清洗、交易/估值双面板物理分离、无未来函数滚动前复权、20%/10% 板块分轨、底层数据文件 SHA-256
- `etf_bench_engine/strategy_api.py`：策略契约接口（物理截断 $t \le T$，支持 T+0 盘前确定性条件单与预留 `iopv` 钩子）
- `etf_bench_engine/engine.py`：确定性四步撮合与不复权记账状态机（先卖后买 + 买单等比缩容、`div_pay_lag_days = 4` 分红在途期、最小调仓死区）
- `etf_bench_engine/metrics.py`：5 道硬门禁、绝对分段线性 100 分制裁判尺、DSR 衰减夏普、20 日块自助法、月度三态切分与下行尾部相关性矩阵
- `etf_bench_engine/manifest.py`：六维防篡改 `run_manifest.json` 与跨项目可比校验
- `tests/test_golden_regression.py`：10 项黄金回归测试（含真实 355/129/484 池计数与两次运行字节级一致断言）

## 冻结铁律
1. 任何参评策略严禁修改本目录内代码，只允许通过 `BaseStrategy` 策略契约接入。
2. 任何会改变历史净值或成交口径的变更必须升级主版本号（`MAJOR`）、更新 `CHANGELOG.md` 并通过全部黄金回归测试。
