# pyserver —— Tushare + AkShare sidecar

基于 FastAPI 的轻量 sidecar，封装 [Tushare Pro](https://tushare.pro) 与 AkShare，只对外暴露 Next.js 网站需要的端点。

`cache.db`（SQLite）同时保存两类数据：

- `cache` 响应缓存表：按端点 TTL 缓存 HTTP 返回值，减少上游请求。
- 结构化 Tushare 表：长期复用的本地市场数据，供 `/klines`、`/fundamental`、`/fundamentals/history`、`/factors/history` 和 dashboard 构建读取。

端点响应缓存策略：

| 端点 | TTL | 数据源 |
|---|---|---|
| `GET /klines` | 直到下一个 15:30 A 股收盘 | A 股优先本地结构化 `stock_daily + adj_factor + stk_limit`，返回可选真实 `limit_up` / `limit_down`；缺覆盖回退 easy-tdx / `ts.pro_bar(adj='qfq')`；港股 `ak.stock_hk_hist` |
| `GET /fundamental` | 30 秒到 24 小时 | A 股优先本地结构化 `daily_basic + fina_indicator`，并附带已同步的 `moneyflow + report_rc` 最新策略因子；缺字段回退 AkShare 东方财富快照 / `pro.daily_basic` / `pro.fina_indicator` |
| `GET /fundamentals/history` | 24 小时 | 本地结构化 Tushare point-in-time 快照：`fina_indicator.ann_date` 作为 `effective_date`，估值取 `trade_date <= effective_date` 的最近 `daily_basic`；未同步数据返回 `[]` |
| `GET /factors/history` | 24 小时 | 本地结构化 Tushare point-in-time 策略因子：`moneyflow.trade_date` 和 `report_rc.report_date` 作为 `effective_date`；未同步数据返回 `[]` |
| `GET /fund-holdings` | 1 小时到 24 小时 | 公募基金披露持仓摘要，优先本地 `fund_portfolio + fund_basic`；本地缺失且请求标的不多时做受限 live `pro.fund_portfolio` 拉取并写回结构化表 |
| `GET /analyst` | 24 小时 | AkShare 研报/盈利预测优先，缺字段回退 `pro.report_rc` |
| `GET /analysts` | 24 小时 | 批量包装 `GET /analyst`，避免前端逐行请求 |
| `GET /spot` | 30 秒 | A 股优先 AkShare 东方财富全市场快照；港股 `ak.stock_hk_hist`；缺失回退 Tushare daily |
| `GET /spots` | 30 秒 | 批量包装 `GET /spot`，优先读取 `cache.db`，避免前端逐行请求 |

## Token 与环境变量

需要 [Tushare Pro 账号](https://tushare.pro/register)。把 token 放进 `pyserver/.env`（已 gitignore）：

```
TUSHARE_TOKEN=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
# 可选：自定义 Tushare API 代理
# TUSHARE_API_URL=http://your-proxy-host:port/dataapi
```

启动时通过 `python-dotenv` 自动加载。

| 变量 | 必填 | 说明 |
|---|---|---|
| `TUSHARE_TOKEN` | 是 | Tushare Pro token。不要提交到 Git。 |
| `TUSHARE_API_URL` | 否 | 覆盖 Tushare SDK 默认 API 地址，用于本地代理或专线环境。 |
| `FUND_LIVE_MAX_SYMBOLS` | 否 | `/fund-holdings` 本地缺数据时允许 live 拉取的最大股票数，默认 `5`；大批量页面请求只读本地表，避免被 Tushare 卡住。 |
| `FUND_LIVE_TIMEOUT_S` | 否 | 单次基金 live 拉取的超时秒数，默认 `12`。 |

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

## 结构化 Tushare 表

同步脚本会把本地可回测的数据写进这些表，所有写入都是主键 upsert，可重复执行：

| 表 | 主键 | 用途 |
|---|---|---|
| `stock_daily` | `ts_code, trade_date` | A 股日线原始 OHLCV。 |
| `adj_factor` | `ts_code, trade_date` | 复权因子，和日线合成 qfq/hfq/raw K 线。 |
| `stk_limit` | `ts_code, trade_date` | 真实涨停/跌停价，回测买卖约束优先使用。 |
| `moneyflow` | `ts_code, trade_date` | 主力/大单资金流，生成策略因子。 |
| `daily_basic` | `ts_code, trade_date` | PE/PB/PS、市值、换手等估值数据。 |
| `fina_indicator` | `ts_code, ann_date, end_date` | ROE、利润率、收入/利润增速、现金流质量等 point-in-time 基本面。 |
| `income` / `cashflow` / `balancesheet` | `ts_code, ann_date, end_date` | 财报补充字段，和 `fina_indicator` 一起构成基本面快照。 |
| `report_rc` | `ts_code, report_date, org_name` | 卖方 EPS/PE/目标价区间和评级，用于研报修正因子。 |
| `trade_cal` | `exchange, cal_date` | 交易日历。 |
| `fund_basic` | `ts_code` | 公募基金基础信息，用于给基金持仓补名称、管理人和基金类型。 |
| `fund_portfolio` | `ts_code, ann_date, end_date, symbol` | 公募基金披露的股票持仓，用于判断股票池标的是否被基金持有或重仓。 |

`cache` 响应缓存表和这些结构化表在同一个 SQLite 文件中，但用途不同。删除整个 `cache.db` 会同时删除响应缓存和已同步市场数据。

## 标准运营流程

1. 审计当前 token 可用能力：

```bash
uv run python scripts/tushare_smoke.py
```

2. 同步需要回测或生成 dashboard 的 A 股标的。脚本一次同步一个 `ts_code`：

```bash
uv run python scripts/tushare_sync_smoke.py --symbol 300476.SZ --start 20240101 --end 20260616
uv run python scripts/tushare_sync_smoke.py --symbol 601138.SH --start 20240101 --end 20260616
uv run python scripts/tushare_sync_smoke.py --symbol 688256.SH --start 20240101 --end 20260616
```

全量运行时，从 `web/data/universe.json` 取 A 股代码并逐只执行同类命令。港股不进入这些结构化 Tushare 表，仍由 AkShare 端点实时或缓存读取。

可选：同步基金基础信息和股票池相关的基金持仓样本：

```bash
uv run python scripts/tushare_fund_smoke.py --symbols 300476.SZ,601138.SH,688256.SH
```

基金持仓来自定期披露，通常有报告期和公告日滞后；它适合作为机构验证/拥挤度因子，不是实时买卖数据。

3. 启动 sidecar：

```bash
uv run uvicorn main:app --port 8001 --reload
```

4. 验证本地表读取路径：

```bash
curl http://localhost:8001/health
uv run python scripts/te02_route_smoke.py --symbols 300476,601138,688256 --start 20240101 --end 20260616
uv run python scripts/te03_history_smoke.py --symbols 300476,601138,688256 --start 20240101 --end 20260616
uv run python scripts/te07_factor_smoke.py --symbols 300476 --start 20240101 --end 20260616
```

5. 回到 `web/` 生成 dashboard：

```bash
cd ../web
npx tsx scripts/build-dashboard.ts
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

基金接口可用性和样本同步：

```bash
uv run python scripts/tushare_fund_smoke.py --symbols 300476.SZ,688256.SH
```

该脚本会尝试 `fund_basic` 和 `fund_portfolio`，成功的数据会写入 `fund_basic` / `fund_portfolio` 表。若 token 没有基金接口权限，脚本会逐项打印失败原因，不会打印 token。

## 结构化数据同步 smoke

本地结构化行情/财务表仍写入同一个 `cache.db`，但不影响原有 `cache` 响应缓存表。
先用小样本确认表结构和幂等 upsert：

```bash
uv run python scripts/tushare_sync_smoke.py
```

该脚本会同步 `trade_cal`、`stock_daily`、`adj_factor`、`stk_limit`、`moneyflow`、
`daily_basic`、`fina_indicator`、`income`、`cashflow`、`balancesheet` 和 `report_rc`。财报类接口如果
返回重复的 `ts_code + ann_date + end_date`，会在写入前按主键去重；`report_rc` 按 `ts_code + report_date + org_name` 去重。
常用参数：

| 参数 | 默认值 | 说明 |
|---|---|---|
| `--symbol` | `300476.SZ` | A 股 Tushare `ts_code`。 |
| `--start` | `20240101` | 开始日期，`YYYYMMDD`。 |
| `--end` | 当天 | 结束日期，`YYYYMMDD`。 |
| `--exchange` | `SSE` | 交易日历交易所。 |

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

## 缓存策略与清理

- `/klines` 的响应缓存 TTL 到下一次中国市场 15:30 收盘后刷新；`/spot` 和 `/spots` 为 30 秒；历史基本面、历史策略因子、分析师接口一般为 24 小时。
- `cache` 表保存序列化 HTTP 响应；结构化 Tushare 表保存可查询的原始数据。重复同步结构化表不会重置响应缓存 TTL。
- 只想强制端点重新组装响应时，清空 SQLite `cache` 表即可；不要删除结构化表。
- 需要从零重建本地市场数据时，可以停止 sidecar 后删除 `pyserver/cache.db`，再重新运行同步脚本。不要提交该文件。
- `report_rc` 和港股 Tushare 相关接口有限速；sidecar 对相关路径做了 token-bucket 限流，批量运行时仍应预期较长耗时。

## 验证清单

文档或脚本变更至少做语法检查；涉及 web 类型或数据 shape 时再跑 web 检查：

```bash
# Python 语法检查
uv run python -m py_compile main.py store.py scripts/tushare_smoke.py scripts/tushare_sync_smoke.py scripts/tushare_fund_smoke.py scripts/te02_route_smoke.py scripts/te03_history_smoke.py scripts/te07_factor_smoke.py

# 本地结构化数据和端点 smoke
uv run python scripts/tushare_sync_smoke.py --symbol 300476.SZ --start 20240101 --end 20260616
uv run python scripts/te02_route_smoke.py --symbols 300476,601138,688256 --start 20240101 --end 20260616
uv run python scripts/te03_history_smoke.py --symbols 300476,601138,688256 --start 20240101 --end 20260616
uv run python scripts/te07_factor_smoke.py --symbols 300476 --start 20240101 --end 20260616

# web 侧，从 ../web 执行
./node_modules/.bin/tsc --noEmit
node --test --import tsx test/dashboard-data.test.ts
node --test --import tsx test/dashboard.test.ts
node --test --import tsx test/pyserver.test.ts
node --test --import tsx test/backtest.test.ts
```

`npm test` 会覆盖全部 TypeScript tests，但依赖 `better-sqlite3` 原生绑定。若本机 Node 版本过新或缺少 C++ build tools，可能需要先解决原生模块安装问题。

## 已知限制

- 历史基本面和策略因子只来自本地结构化 Tushare 表；未同步标的或日期区间返回 `[]`，前端和回测会按缺失/中性处理。
- point-in-time 基本面优先使用 `fina_indicator.ann_date` 控制生效日；若未来数据源缺少公告日，只能使用保守披露滞后。
- `tushare_sync_smoke.py` 是单标的运营脚本，不是调度器；生产级全量刷新仍需要外部 cron、任务编排或后续批量脚本。
- AkShare、easy-tdx 和实时 Tushare fallback 仍可能受网络、限速和上游字段变更影响；本地结构化路径通过 smoke 脚本单独验证。
- Dashboard 默认依赖正在运行且可访问的 `PYSERVER_URL`；pyserver 未启动或本地同步覆盖不足时，生成脚本会跳过标的或失败。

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
