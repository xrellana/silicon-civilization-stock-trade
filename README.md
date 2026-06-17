# 硅基文明消费股交易系统

一个面向中国市场的主题研究与交易仪表盘，聚焦 **硅基文明消费股**：AI 基础设施为了存在、扩张和迭代所持续消耗的算力、互连、散热、电力、IDC、存储、半导体设备与材料等供给链。

静态快照站点：<https://scs.maxlv.net>

## 主题定义

“硅基文明消费”不是指人类购买 AI 产品，而是假设人工智能形成基于硅的文明后，它们自身为了运行和扩张所需要消费的东西。系统做多这些“喂养”硅基文明的卖铲人：

- 算力芯片、AI 服务器、云计算与 IDC 数据中心
- 光模块、高速互连、高速 PCB、HBM/存储
- 液冷散热、电力、绿电与核电
- 半导体设备、材料、晶圆代工与相关制造链

## 功能

- 主题股票池：按子主题维护 A 股标的，数据源为 `web/data/universe.json`。
- 实时行情与目标价：从本地 Python sidecar 拉取现价、估值、分析师目标价和上涨空间。
- DeepSeek 策略信号：支持实时信号页和 TypeScript 回测引擎。
- 前端加载体验：从 pyserver 拉取行情时显示进度条；行情/分析师缓存集中在 pyserver SQLite，前端不写浏览器缓存。
- 静态快照：生成 `docs/` 下的 GitHub Pages 静态页面，包含社交卡片、站点图标和自定义域名。

## 架构

```mermaid
flowchart LR
  web["Next.js 15 App Router<br/>web/<br/><br/>自选股 / 信号 / 回测 UI<br/>API routes 与 TypeScript 回测<br/>DeepSeek 策略与缓存"]
  py["FastAPI sidecar<br/>pyserver/<br/><br/>Tushare Pro + AkShare<br/>SQLite 市场数据缓存<br/>批量行情 / 分析师接口"]
  docs["GitHub Pages snapshot<br/>docs/<br/><br/>https://scs.maxlv.net<br/>社交卡片 / 图标 / CNAME"]

  web -- HTTP --> py
  web --> docs
```

## 数据与缓存

| 层 | 位置 | 用途 | TTL |
|---|---|---|---|
| Python 市场数据缓存 | `pyserver/cache.db` | K 线、基本面、现价、分析师数据 | 分层 TTL |
| DeepSeek 回包缓存 | `web` SQLite cache | `sha256(prompt+model)` 对应的大模型响应 | 12 小时 |
| 回测信号缓存 | `web` SQLite cache | 已命中的历史调仓信号 | 长期复用 |

pyserver 当前数据源策略：

- `/klines`：A 股优先读取本地结构化 Tushare `stock_daily + adj_factor + stk_limit`，覆盖不足时回退 easy-tdx / Tushare；港股使用 AkShare 港股历史行情。
- `/fundamental`：A 股优先读取本地结构化 `daily_basic + fina_indicator`，并附带已同步的 `moneyflow + report_rc` 最新策略因子，缺失字段再回退 AkShare / Tushare。
- `/fundamentals/history`：从本地 Tushare 财务表返回 point-in-time 基本面快照，按 `ann_date` 控制披露日期。
- `/factors/history`：从本地 `moneyflow + report_rc` 返回 point-in-time 资金流与研报修正因子。
- `/analyst` 与 `/analysts`：优先 AkShare 研报/盈利预测，失败后回退 Tushare `report_rc`。
- `/spot` 与 `/spots`：A 股优先 AkShare 东方财富快照，港股使用 AkShare 港股历史行情，失败后回退 Tushare 日线。

## 环境变量

`pyserver/.env`：

| 变量 | 必填 | 用途 |
|---|---|---|
| `TUSHARE_TOKEN` | 是 | Tushare Pro token，用于同步结构化行情、估值、财务、资金流、涨跌停和研报数据。 |
| `TUSHARE_API_URL` | 否 | 自定义 Tushare API 代理地址；不设置时使用 SDK 默认地址。 |

`web/.env.local`：

| 变量 | 必填 | 用途 |
|---|---|---|
| `PYSERVER_URL` | 建议 | pyserver 地址，默认 `http://localhost:8001`。 |
| `DEEPSEEK_API_KEY` | 信号/回测需要 | DeepSeek API key。 |
| `DEEPSEEK_BASE_URL` | 信号/回测需要 | DeepSeek OpenAI-compatible base URL。 |
| `DEEPSEEK_MODEL` | 否 | 实时信号页使用的模型。 |
| `DEEPSEEK_MODEL_BACKTEST` | 否 | LLM 回测 sweep 使用的模型。 |

Dashboard 生成脚本还支持这些运行时变量：`DASHBOARD_SOURCE`、`DASHBOARD_START`、`DASHBOARD_END`、`DASHBOARD_REBALANCE`、`DASHBOARD_MAX_POSITIONS`、`DASHBOARD_MIN_HOLD_BARS`、`DASHBOARD_REBALANCE_THRESHOLD_PCT`、`DASHBOARD_PYSERVER_CONCURRENCY`、`DASHBOARD_BENCHMARK_SYMBOL` 和 `DASHBOARD_CACHE`。默认 `DASHBOARD_SOURCE=pyserver`。

## Tushare 数据运营流程

1. 配置并审计 token：

```bash
cd pyserver
cp env.example .env
# 在 .env 中设置 TUSHARE_TOKEN；如需代理再设置 TUSHARE_API_URL
uv sync
uv run python scripts/tushare_smoke.py
```

2. 同步结构化本地数据。当前同步脚本按单个 A 股 `ts_code` 写入 `pyserver/cache.db`，包括 `stock_daily`、`adj_factor`、`stk_limit`、`moneyflow`、`daily_basic`、`fina_indicator`、`income`、`cashflow`、`balancesheet`、`report_rc` 和 `trade_cal`：

```bash
cd pyserver
uv run python scripts/tushare_sync_smoke.py --symbol 300476.SZ --start 20240101 --end 20260616
uv run python scripts/tushare_sync_smoke.py --symbol 601138.SH --start 20240101 --end 20260616
uv run python scripts/tushare_sync_smoke.py --symbol 688256.SH --start 20240101 --end 20260616
```

全量运营时对 `web/data/universe.json` 中的 A 股逐只执行同类同步；港股历史行情仍走 AkShare，不写入这些 Tushare 结构化表。同步脚本是幂等 upsert，可以重复跑同一日期区间来补齐或刷新数据。

3. 启动 sidecar 并做本地读取验证：

```bash
cd pyserver
uv run uvicorn main:app --port 8001 --reload

# 另开一个终端
curl http://localhost:8001/health
uv run python scripts/te02_route_smoke.py --symbols 300476,601138,688256 --start 20240101 --end 20260616
uv run python scripts/te03_history_smoke.py --symbols 300476,601138,688256 --start 20240101 --end 20260616
uv run python scripts/te07_factor_smoke.py --symbols 300476 --start 20240101 --end 20260616
```

4. 生成 dashboard 数据：

```bash
cd web
npx tsx scripts/build-dashboard.ts
```

如果需要离线复现旧 CSV 快照，显式设置：

```bash
cd web
DASHBOARD_SOURCE=csv DASHBOARD_CACHE=.cache/datasource npx tsx scripts/build-dashboard.ts
```

## 缓存策略与清理

- `pyserver/cache.db` 同时保存两类数据：短 TTL HTTP 响应缓存表 `cache`，以及长期复用的结构化 Tushare 表。
- 结构化表通过主键 `INSERT OR REPLACE` 幂等更新；删除整个 `cache.db` 会同时清掉响应缓存和已同步市场数据。
- 如果只想让 `/klines`、`/fundamental`、`/spot` 等端点重新取数，清空 SQLite 的 `cache` 表即可；不要删除结构化表，除非要从零重建本地 Tushare 数据。
- `web` 侧 SQLite 缓存用于 DeepSeek 回包和历史回测信号，避免重复调用模型；生成物 `web/data/dashboard-backtest.json` 是可重建输出。

## 已知限制

- point-in-time 基本面和策略因子只覆盖已经同步进 `pyserver/cache.db` 的标的和日期区间；未同步历史返回空数组或按中性缺失处理。
- 财报披露日优先使用 Tushare `ann_date`；如果未来数据源缺少披露日，代码会使用保守滞后规则，精度低于真实公告日。
- `report_rc` 和港股 Tushare 相关接口有较强限速，sidecar 已限流，但批量同步仍可能较慢。
- Dashboard 默认依赖正在运行的 pyserver；`http://localhost:8001/health` 不通时，`scripts/build-dashboard.ts` 无法从 Tushare 本地表构建。
- `npm test` 依赖 `better-sqlite3` 原生绑定；在 Node 版本过新或缺少 C++ build tools 的机器上可能需要切换到项目支持的 Node 版本或安装本机构建工具。

## 快速开始

### 1. 启动 Python sidecar

```bash
cd pyserver
cp env.example .env
# 在 .env 中设置 TUSHARE_TOKEN
uv sync
uv run uvicorn main:app --port 8001 --reload
```

### 2. 启动 Next.js Web App

```bash
cd web
npm install
cp env.example.txt .env.local
# 在 .env.local 中设置 DEEPSEEK_API_KEY、DEEPSEEK_BASE_URL、PYSERVER_URL
npm run dev
```

打开 <http://localhost:3000>。

`web/.env.local` 示例：

```bash
DEEPSEEK_API_KEY=sk-...
DEEPSEEK_MODEL=deepseek-v4-pro
DEEPSEEK_MODEL_BACKTEST=deepseek-v4-flash
DEEPSEEK_BASE_URL=https://api.deepseek.com
PYSERVER_URL=http://localhost:8001
```

### 3. 生成 Dashboard 回测数据

先启动 `pyserver`，并按上面的 Tushare 数据运营流程确认需要的 A 股标的已经同步进 `pyserver/cache.db` 的结构化 Tushare 表，然后运行：

```bash
cd web
npx tsx scripts/build-dashboard.ts
```

脚本默认通过 `PYSERVER_URL` 读取本地 pyserver/Tushare 数据，并写出 `web/data/dashboard-backtest.json`。旧的 CSV 快照路径仍可用于离线复现：

```bash
cd web
DASHBOARD_SOURCE=csv DASHBOARD_CACHE=.cache/datasource npx tsx scripts/build-dashboard.ts
```

## 静态快照

静态站点发布自 `docs/`，GitHub Pages 自定义域名为 `scs.maxlv.net`，域名配置保存在 `docs/CNAME`。

生成快照：

```bash
cd web
npx tsx scripts/snapshot.ts
```

如果只想快速刷新股票池静态页，可以跳过信号和回测：

```bash
cd web
SNAPSHOT_SKIP_SIGNALS=1 SNAPSHOT_SKIP_BACKTEST=1 npx tsx scripts/snapshot.ts
```

本地预览：

```bash
python3 -m http.server 8765 --directory docs
```

## 目录结构

```
silicon-civilization-stock-trade/
├── docs/                      # GitHub Pages 静态快照、图标、社交卡片、CNAME
├── pyserver/                  # FastAPI + Tushare Pro/AkShare sidecar
│   ├── main.py
│   ├── env.example
│   ├── pyproject.toml
│   └── uv.lock
└── web/                       # Next.js 15 App Router
    ├── app/
    │   ├── page.tsx
    │   ├── signals/page.tsx
    │   ├── backtest/page.tsx
    │   └── api/
    │       ├── analyst/batch/route.ts
    │       ├── spot/batch/route.ts
    │       └── backtest/route.ts
    ├── data/universe.json     # 可编辑股票池
    ├── lib/
    │   ├── universe.ts
    │   ├── pyserver.ts
    │   ├── deepseek.ts
    │   ├── backtest.ts
    │   └── cache.ts
    └── test/
```

## 开发命令

| 目的 | 命令 |
|---|---|
| 启动 sidecar | `cd pyserver && uv run uvicorn main:app --port 8001 --reload` |
| 启动 Web dev server | `cd web && npm run dev` |
| 类型检查 | `cd web && ./node_modules/.bin/tsc --noEmit` |
| 单元测试 | `cd web && npm test` |
| 生产构建 | `cd web && npm run build` |
| Python 语法检查 | `python3 -m py_compile pyserver/main.py` |
| 生成 Dashboard 数据 | `cd web && npx tsx scripts/build-dashboard.ts` |
| 刷新静态快照 | `cd web && npx tsx scripts/snapshot.ts` |

不要在同一个工作区里同时运行 `npm run dev` 和 `npm run build`，否则 `.next` 产物可能互相干扰。需要构建前先停止 dev server。

停止本地服务：

```bash
lsof -ti:3000,8001 | xargs kill
```

## 安全与配置

- 不要提交 `.env`、`.env.local`、`cache.db`、`.cache/`、`.next/`、`node_modules/` 或任何 API key。
- `TUSHARE_TOKEN` 仅放在 `pyserver/.env`。
- `DEEPSEEK_API_KEY`、`DEEPSEEK_BASE_URL`、`PYSERVER_URL` 仅放在 `web/.env.local`。
- 对外文档和默认配置不要写入私有服务器地址、真实 token 或临时调试 URL。

## 提交流程

本仓库要求线性历史。处理冲突时使用 rebase 或 cherry-pick，推送已重写分支时使用 `--force-with-lease`；不要引入 merge commit。
