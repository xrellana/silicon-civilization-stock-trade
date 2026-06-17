# pyserver —— Tushare + AkShare sidecar

基于 FastAPI 的轻量 sidecar，封装 [Tushare Pro](https://tushare.pro) 与 AkShare，只对外暴露 Next.js 网站需要的端点。

所有响应都写入 `cache.db`（SQLite），按端点设置分层 TTL：

| 端点 | TTL | 数据源 |
|---|---|---|
| `GET /klines` | 直到下一个 15:30 A 股收盘 | A 股优先本地结构化 `stock_daily + adj_factor + stk_limit`，返回可选真实 `limit_up` / `limit_down`；缺覆盖回退 easy-tdx / `ts.pro_bar(adj='qfq')`；港股 `ak.stock_hk_hist` |
| `GET /fundamental` | 30 秒到 24 小时 | A 股优先本地结构化 `daily_basic + fina_indicator`，并附带已同步的 `moneyflow + report_rc` 最新策略因子；缺字段回退 AkShare 东方财富快照 / `pro.daily_basic` / `pro.fina_indicator` |
| `GET /fundamentals/history` | 24 小时 | 本地结构化 Tushare point-in-time 快照：`fina_indicator.ann_date` 作为 `effective_date`，估值取 `trade_date <= effective_date` 的最近 `daily_basic`；未同步数据返回 `[]` |
| `GET /factors/history` | 24 小时 | 本地结构化 Tushare point-in-time 策略因子：`moneyflow.trade_date` 和 `report_rc.report_date` 作为 `effective_date`；未同步数据返回 `[]` |
| `GET /analyst` | 24 小时 | AkShare 研报/盈利预测优先，缺字段回退 `pro.report_rc` |
| `GET /analysts` | 24 小时 | 批量包装 `GET /analyst`，避免前端逐行请求 |
| `GET /spot` | 30 秒 | A 股优先 AkShare 东方财富全市场快照；港股 `ak.stock_hk_hist`；缺失回退 Tushare daily |
| `GET /spots` | 30 秒 | 批量包装 `GET /spot`，优先读取 `cache.db`，避免前端逐行请求 |

## Token

需要 [Tushare Pro 账号](https://tushare.pro/register)。把 token 放进 `pyserver/.env`（已 gitignore）：

```
TUSHARE_TOKEN=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

启动时通过 `python-dotenv` 自动加载。

## 运行

依赖通过 [uv](https://docs.astral.sh/uv/) 管理 —— `pyproject.toml` 为依赖清单，`uv.lock` 锁定精确版本。

```bash
uv sync                                      # 创建 .venv 并安装锁定的依赖
uv run uvicorn main:app --port 8001 --reload
```

新增/升级依赖：

```bash
uv add <pkg>           # 写入 pyproject.toml + uv.lock
uv lock --upgrade      # 整体升级
```

## Tushare 能力审计

在扩展本地结构化行情表之前，先确认当前 `TUSHARE_TOKEN` 实际可用的接口和字段：

```bash
uv run python scripts/tushare_smoke.py
```

脚本会读取 `pyserver/.env`，逐个检查 `trade_cal`、`daily`、`adj_factor`、
`daily_basic`、`fina_indicator`、`income`、`balancesheet`、`cashflow`、
`moneyflow`、`stk_limit` 和 `report_rc`，并打印每个接口的成功/失败、耗时、
返回列、行数和一条脱敏样例。脚本不会打印 Tushare token；单个接口失败也不会
中断后续检查。

## 结构化数据同步 smoke

本地结构化行情/财务表仍写入同一个 `cache.db`，但不影响原有 `cache` 响应缓存表。
先用小样本确认表结构和幂等 upsert：

```bash
uv run python scripts/tushare_sync_smoke.py
```

该脚本会同步 `trade_cal`、`stock_daily`、`adj_factor`、`stk_limit`、`moneyflow`、
`daily_basic`、`fina_indicator`、`income`、`cashflow`、`balancesheet` 和 `report_rc`。财报类接口如果
返回重复的 `ts_code + ann_date + end_date`，会在写入前按主键去重；`report_rc` 按 `ts_code + report_date + org_name` 去重。

## TE-02 本地读取 smoke

确认 `/klines` 和 `/fundamental` 能直接使用本地结构化 Tushare 表：

```bash
uv run python scripts/te02_route_smoke.py --symbols 300476,601138,688256 --start 20240101 --end 20260616
```

该脚本会临时禁用 TDX、AkShare 和实时 Tushare 兜底函数；如果脚本通过，就说明
K 线来自 `stock_daily + adj_factor + stk_limit`，估值和增长字段来自 `daily_basic + fina_indicator`。

## TE-03 历史基本面 smoke

确认 `/fundamentals/history` 能从本地结构化 Tushare 表返回 point-in-time 快照，并且不会在 `ann_date` 前暴露报告期数据：

```bash
uv run python scripts/te03_history_smoke.py --symbols 300476,601138,688256 --start 20240101 --end 20260616
```

该路由使用本地 `fina_indicator.ann_date` 作为 `effective_date`。如果未来数据源没有 `ann_date`，store helper 会按报告期使用保守披露滞后。空区间或未同步历史返回 `[]`。

## TE-07 资金流与研报修正 smoke

确认 `/factors/history` 能从本地 `moneyflow + report_rc` 表返回 point-in-time 策略因子，并且 `/fundamental` 暴露最新可用因子：

```bash
uv run python scripts/te07_factor_smoke.py --symbols 300476 --start 20240101 --end 20260616
```

该路由不调用实时 Tushare；如果未先同步 `moneyflow` 或 `report_rc`，对应字段保持缺失，前端信号页和回测会按中性/忽略处理。

## 为什么用 sidecar？

Tushare 仅有 Python SDK，AkShare 也主要在 Python 生态使用。把它们放进一个独立的 FastAPI 进程，可以让 Next.js 端保持纯 TypeScript，同时通过稳定、强类型、自带缓存的 HTTP 接口消费它。sidecar 还集中处理：

- 符号格式归一化（`688256` ↔ `688256.SH`，`hk00700` ↔ `00700.HK`）。
- 退避重试（3 次指数退避），吸收 Tushare 偶发抖动。
- HK 接口的 token-bucket 限速（`pro.hk_daily` 免费档 2 次/分钟）。
- A 股 AkShare 全市场快照复用（30 秒缓存），让现价、PE/PB、市值更新不再按股票逐只打 Tushare。
- 名称缓存（`stock_basic` / `hk_basic` 进程内 LRU）。

## 端点速查

```bash
# 健康检查
curl http://localhost:8001/health

# 日 K（前复权）
curl 'http://localhost:8001/klines?symbol=688256&start=20240101'

# 基本面（PE/PB/市值，24h 缓存）
curl 'http://localhost:8001/fundamental?symbol=300476'

# 历史 point-in-time 基本面（本地 Tushare 表）
curl 'http://localhost:8001/fundamentals/history?symbol=300476&start=20240101&end=20260616'

# 历史 point-in-time 资金流/研报修正因子（本地 Tushare 表）
curl 'http://localhost:8001/factors/history?symbol=300476&start=20240101&end=20260616'

# 卖方一致预期（24h 缓存）
curl 'http://localhost:8001/analyst?symbol=300476'

# 批量卖方一致预期，前端股票池表格使用这个接口
curl 'http://localhost:8001/analysts?symbols=300476,601138,688256'

# 最新价/最近收盘（30 秒缓存）
curl 'http://localhost:8001/spot?symbol=hk00700'

# 批量最新价/最近收盘，前端股票池表格使用这个接口
curl 'http://localhost:8001/spots?symbols=300476,601138,688256'
```

## 代码符号规则

所有端点接受同一套符号写法（与 ts_code 自动互转）：

| 市场 | 输入 | 内部 ts_code |
|---|---|---|
| 沪市 A 股 | `sh600519` 或 `600519` | `600519.SH` |
| 深市 A 股 | `sz000858` 或 `000858` | `000858.SZ` |
| 北交所 | `bj430...` 或 `8...` / `4...` | `430xxx.BJ` |
| 港股 | `hk00700` 或 `hk09988` | `00700.HK` |
