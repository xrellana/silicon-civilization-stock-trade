# Tushare Enhancement Tracker

Last updated: 2026-06-17
Current focus: Tushare enhancement complete; no open TE items

This file is the handoff point for multi-session development. New sessions should read `AGENTS.md` and this tracker first, then continue from the first item whose status is not `done`.

Status legend:

- `todo`: not started.
- `in-progress`: currently being implemented.
- `blocked`: cannot proceed without token, data, network access, or a product decision.
- `done`: implemented and verified.

## Work Items

| ID | Feature | Status | Acceptance Criteria | Main Files | Verification |
|---|---|---|---|---|---|
| TE-00 | Tushare capability audit | done | Local smoke test confirms available APIs, fields, sample rows, latency, and failures for the configured token. | `pyserver/scripts/*`, `pyserver/README.md` | `cd pyserver && uv run python scripts/tushare_smoke.py` |
| TE-01 | Structured SQLite market data layer | done | Local tables exist for daily prices, adjustment factors, basic valuation data, financial indicators, and trade calendar; sync helpers write idempotently. | `pyserver/main.py` or `pyserver/store.py` | `python -m py_compile pyserver/main.py` plus sync smoke test |
| TE-02 | Tushare-backed K-line and valuation reads | done | `/klines` and `/fundamental` can read from structured local Tushare data before falling back to existing TDX/AkShare paths. | `pyserver/main.py`, `pyserver/store.py`, `pyserver/scripts/te02_route_smoke.py` | API smoke tests against 2-3 symbols |
| TE-03 | Historical fundamentals API | done | `/fundamentals/history` returns point-in-time snapshots with `effective_date` and never exposes report-period data before disclosure. | `pyserver/main.py`, `web/lib/pyserver.ts` | Unit tests or API smoke test with known historical dates |
| TE-04 | Backtest consumes historical fundamentals | done | `/api/backtest` passes historical fundamentals into `SymbolSeries`; regression test proves future reports do not affect earlier rebalances. | `web/app/api/backtest/route.ts`, `web/lib/backtest.ts`, `web/test/backtest.test.ts` | `cd web && npm test` |
| TE-05 | Rule scorer fundamental enhancement | done | Rule-based scorer uses PEG, ROE/profitability, revenue growth, profit growth, and optional cash-flow quality when fields are present. | `web/lib/dashboardBacktest.ts`, `web/lib/deepseek.ts`, `web/test/dashboard.test.ts` | `cd web && npm test` |
| TE-06 | Real A-share trading constraints | done | Backtest uses real limit-up/limit-down and suspension data where available instead of only board-level heuristics. | `pyserver/main.py`, `web/lib/backtest.ts`, `web/test/backtest.test.ts` | `cd web && npm test` |
| TE-07 | Money-flow and research revision factors | done | Strategy inputs include Tushare money flow and sell-side revision signals without breaking existing signal pages when data is missing. | `pyserver/main.py`, `web/lib/deepseek.ts`, `web/app/signals/page.tsx` | API smoke tests plus `cd web && npm test` |
| TE-08 | Dashboard data automation | done | Dashboard build no longer requires agent-only kimi-datasource CSVs; it can build from local Tushare-backed data. | `web/lib/dashboardData.ts`, `web/scripts/build-dashboard.ts`, `AGENTS.md`, `README.md` | `cd web && npx tsx scripts/build-dashboard.ts` |
| TE-09 | Documentation and operating guide | done | README files explain data sync, required env vars, cache policy, verification commands, and known limitations. | `README.md`, `pyserver/README.md`, this file | Manual doc review |

## TE-00 Tushare Capability Audit

Status: done

Goal:
Measure what the configured `TUSHARE_TOKEN` can actually call before wiring production code to assumptions.

Scope:

- Add a local script under `pyserver/scripts/`.
- Load `pyserver/.env`.
- Call a small sample for:
  - `trade_cal`
  - `daily`
  - `adj_factor`
  - `daily_basic`
  - `fina_indicator`
  - `income`
  - `balancesheet`
  - `cashflow`
  - `moneyflow`
  - `stk_limit` or the available limit-price endpoint
  - `report_rc`
- Print API name, success/failure, elapsed time, returned columns, row count, and one sanitized sample row.

Acceptance:

- The script never prints the Tushare token.
- Failures are reported per API without aborting the whole run.
- Output is useful enough to decide which endpoints are primary data sources.
- If network access is blocked in the session, mark this item `blocked` and record the exact error.

## TE-01 Structured SQLite Market Data Layer

Status: done

Goal:
Move from generic key-value response caching to reusable local market-data tables.

Proposed tables:

- `stock_daily`: `ts_code`, `trade_date`, `open`, `high`, `low`, `close`, `pre_close`, `change`, `pct_chg`, `vol`, `amount`.
- `adj_factor`: `ts_code`, `trade_date`, `adj_factor`.
- `daily_basic`: `ts_code`, `trade_date`, `close`, `turnover_rate`, `volume_ratio`, `pe`, `pe_ttm`, `pb`, `ps_ttm`, `total_mv`, `circ_mv`.
- `fina_indicator`: `ts_code`, `ann_date`, `end_date`, selected profitability/growth/cash-flow quality fields.
- `income`: `ts_code`, `ann_date`, `end_date`, selected revenue/profit fields.
- `cashflow`: `ts_code`, `ann_date`, `end_date`, selected operating cash-flow fields.
- `balancesheet`: `ts_code`, `ann_date`, `end_date`, selected asset/liability fields.
- `trade_cal`: `exchange`, `cal_date`, `is_open`, `pretrade_date`.

Acceptance:

- Sync helpers are idempotent via primary keys or replace/upsert behavior.
- Existing response cache remains intact for short TTL endpoint responses.
- No `.env`, token, generated DB, or large cache file is committed.

## TE-02 Tushare-Backed K-Line And Valuation Reads

Status: done

Goal:
Make Tushare local data the primary source for A-share historical daily bars and valuation fields, while preserving existing fallbacks.

Acceptance:

- `/klines` can serve adjusted A-share bars from local Tushare `daily + adj_factor` or a validated Tushare bar source.
- `/fundamental` can serve current valuation data from local `daily_basic` and financial growth data from `fina_indicator`.
- TDX remains useful for realtime spot quotes.
- AkShare remains a fallback, not the main A-share historical data path.

Implemented:

- `/klines` now checks local `stock_daily + adj_factor` first for A-share daily bars, with qfq/hfq/raw adjustment support and a coverage guard before falling back.
- `/fundamental` now checks local `daily_basic + fina_indicator` first, then only fills missing valuation/growth fields from the existing AkShare/Tushare fallbacks.
- Cache keys were versioned to `kline:v2` and `fund:v3` so existing response-cache rows do not mask the new source order.
- Added `scripts/te02_route_smoke.py`, which disables upstream fallbacks and verifies route handlers can serve synced local rows.

## TE-03 Historical Fundamentals API

Status: done

Goal:
Provide point-in-time fundamental snapshots to the web app.

Planned API:

```text
GET /fundamentals/history?symbol=300476&start=20240101&end=20260616
```

Planned response:

```json
[
  {
    "symbol": "300476",
    "effective_date": "2024-04-26",
    "report_date": "2023-12-31",
    "pe_ttm": 35.2,
    "pb": 6.1,
    "market_cap": 520.3,
    "revenue_yoy": 12.4,
    "profit_yoy": 38.7,
    "roe": 18.5,
    "gross_margin": 24.1,
    "ocf_to_profit": 0.9
  }
]
```

Acceptance:

- `effective_date` uses real `ann_date` or disclosure date when available.
- If only report-period dates exist, use a conservative lag and document it.
- Empty data returns `[]`, not a 500.
- The route does not reuse `/fundamental`, because `/fundamental` is today's snapshot.

Implemented:

- Added `GET /fundamentals/history`, backed only by local structured Tushare tables.
- Added point-in-time report snapshots from `fina_indicator.ann_date`; if a future source lacks `ann_date`, the store helper falls back to conservative period-end disclosure lags.
- Valuation fields use the latest `daily_basic` row whose `trade_date <= effective_date`, so later valuation rows are not pulled into earlier snapshots.
- Added a typed web client helper `fetchHistoricalFundamentals`.
- Added `scripts/te03_history_smoke.py` to verify known synced symbols return snapshots, that the first report does not appear before its disclosure date, and that empty early ranges return `[]`.

## TE-04 Backtest Consumes Historical Fundamentals

Status: done

Goal:
Wire TE-03 into the existing backtest path.

Implementation notes:

- `web/lib/backtest.ts` already supports `SymbolSeries.fundamentals`.
- `runBacktest` already selects the latest snapshot whose `effective_date <= rebalance date`.
- The main work is fetching and passing the data in `web/app/api/backtest/route.ts`.

Acceptance:

- Backtest loading phase fetches K lines and historical fundamentals together.
- A regression test demonstrates a future report does not affect an earlier rebalance.
- Missing fundamentals do not exclude a symbol if price data is usable.

Implemented:

- `/api/backtest` now loads adjusted K lines and `/fundamentals/history` snapshots concurrently per symbol.
- Historical fundamentals are fetched with a 550-day pre-window pad so early rebalances can see already-disclosed prior reports.
- Historical fundamental fetch failures are counted but do not exclude symbols with usable K-line data.
- Updated the backtest look-ahead regression to prove a later `effective_date` snapshot does not affect an earlier rebalance.
- The default DeepSeek scorer is imported lazily so deterministic injected-scorer tests can run without loading the SQLite-backed cache.

## TE-05 Rule Scorer Fundamental Enhancement

Status: done

Goal:
Improve deterministic scoring before adding more LLM complexity.

Proposed factor groups:

- Fundamental quality: ROE, gross margin, net margin, operating cash flow to net profit.
- Growth: revenue YoY, profit YoY, quarter-over-quarter acceleration if available.
- Valuation: PEG, PE/PB ranks, market-cap sanity checks.
- Momentum: existing 20-day momentum and moving-average ratio.
- Theme strength: existing theme average momentum, later enhanced by money flow.

Acceptance:

- Missing fields degrade gracefully.
- Existing tests continue to pass.
- Rationale text remains short and readable in the UI.

Implemented:

- Reworked the dashboard rule scorer's 40% fundamental component into valuation, quality, and growth groups.
- Valuation now uses PEG plus PE/PB rank and a market-cap sanity score.
- Quality now uses ROE, gross margin, net margin, and optional operating cash flow to net profit when available.
- Growth now uses revenue YoY, profit YoY, and optional quarterly acceleration fields when available.
- Missing fundamental fields are ignored within their factor group; symbols with no fundamentals receive a neutral fundamental score so price/theme momentum can still rank them.
- `/fundamental` and `/fundamentals/history` response models now expose local Tushare quality, cash-flow, and quarterly growth fields when the structured tables contain them.
- DeepSeek scoring payloads now include the same expanded fundamental fields for live signal scoring.

## TE-06 Real A-Share Trading Constraints

Status: done

Goal:
Use actual market constraints where Tushare data is available.

Acceptance:

- Buy logic checks real limit-up state or limit-up price.
- Sell logic checks real limit-down state or limit-down price.
- Suspension or missing-trade-day data marks positions at last available close and blocks trades.
- Existing board-level limit heuristic remains a fallback.

Implemented:

- Added a structured local `stk_limit` table synced from Tushare with `up_limit` and `down_limit`.
- `/klines` local Tushare reads now join `stock_daily + adj_factor + stk_limit` and return optional adjusted `limit_up` / `limit_down` fields.
- Backtest buy logic now checks real `limit_up` first; sell and deferred-sell retry logic checks real `limit_down` first.
- If real limit fields are absent, the existing board-level limit heuristic remains the fallback.
- Existing missing-bar suspension behavior remains in place: untraded symbols cannot trade and held positions mark at last available close.

## TE-07 Money-Flow And Research Revision Factors

Status: done

Goal:
Make the "theme prosperity" component more data-driven.

Candidate inputs:

- `moneyflow`: main-force net inflow, retail flow, large-order behavior.
- `report_rc`: EPS forecast median, target-price median, rating mix, revision direction.
- Optional margin or northbound-flow data if token access allows it.

Acceptance:

- Signal pages still render when these fields are absent.
- Backtest inputs are point-in-time.
- No endpoint repeatedly hammers Tushare on page refresh; data is cached or locally synced.

Implemented:

- Added structured local `moneyflow` and `report_rc` tables and included them in the idempotent sync helper.
- Added `/factors/history`, backed only by local structured Tushare tables, using `moneyflow.trade_date` and `report_rc.report_date` as point-in-time `effective_date` values.
- Extended `/fundamental` to expose latest optional money-flow and research revision factors when local data exists.
- Backtest loading now fetches `/factors/history` alongside K-lines and historical fundamentals; the engine merges snapshots as of each rebalance date so later factor snapshots do not leak backward.
- DeepSeek live scoring payloads and the deterministic dashboard scorer now consume optional money-flow and sell-side revision fields.
- Signal page and static snapshot data include optional `moneyflow_main_pct_5d` and `research_revision_pct` summaries without requiring those fields to exist.

## TE-08 Dashboard Data Automation

Status: done

Goal:
Replace the current agent-only kimi-datasource CSV dependency with local Tushare-backed data.

Acceptance:

- `web/scripts/build-dashboard.ts` can build from local pyserver/Tushare data.
- Existing dashboard output shape remains compatible with `web/app/dashboard/page.tsx`.
- README and AGENTS instructions are updated.

Implemented:

- Added a pyserver-backed dashboard data builder that loads adjusted K-lines, historical fundamentals, and historical money-flow/research factors from the local sidecar.
- Kept the old kimi-datasource CSV reader as an explicit compatibility mode via `DASHBOARD_SOURCE=csv`.
- Updated `scripts/build-dashboard.ts` so `DASHBOARD_SOURCE=pyserver` is the default and the generated `dashboard-backtest.json` shape remains unchanged.
- Updated dashboard page copy, README, and AGENTS instructions to describe the pyserver/Tushare flow.
- Added focused tests for point-in-time factor merging and pyserver-backed dashboard input loading.

## TE-09 Documentation And Operating Guide

Status: done

Goal:
Make the enhanced system easy to operate in future sessions.

Acceptance:

- `README.md` explains the enhanced Tushare flow.
- `pyserver/README.md` documents new endpoints and data sync commands.
- This tracker is updated after every implementation session.
- Each completed item records verification commands and any known caveats.

Implemented:

- Root README now documents required env vars, Tushare data operating flow, dashboard generation, cache boundaries, cleanup guidance, and known limitations.
- `pyserver/README.md` now documents the two-layer `cache.db` model, structured Tushare tables, sync commands, endpoint cache policy, verification checklist, and operator caveats.
- Tracker status now reflects that all TE-00 through TE-09 items are complete.

## Session Handoff Template

At the end of each development session, update this section or add a dated note below.

```md
## Session Note - YYYY-MM-DD

Completed:
- TE-xx ...

Changed files:
- path/to/file

Verification:
- command
- command

Blocked:
- None, or exact blocker.

Next:
- Start with TE-xx.
```

## Session Note - 2026-06-16

Completed:

- Created this tracker.

Changed files:

- `docs/tushare-enhancement-tracker.md`

Verification:

- Not run; documentation-only change.

Blocked:

- None.

Next:

- Start with TE-00.

## Session Note - 2026-06-16 TE-00

Completed:

- Implemented TE-00 Tushare capability audit script.
- Confirmed the configured token can access all 11 audited APIs: `trade_cal`, `daily`, `adj_factor`, `daily_basic`, `fina_indicator`, `income`, `balancesheet`, `cashflow`, `moneyflow`, `stk_limit`, and `report_rc`.
- Updated current focus to TE-01.

Changed files:

- `pyserver/scripts/tushare_smoke.py`
- `pyserver/README.md`
- `docs/tushare-enhancement-tracker.md`

Verification:

- `cd pyserver && uv run python -m py_compile scripts\tushare_smoke.py`
- `cd pyserver && uv run python scripts\tushare_smoke.py`
- Smoke result: 11/11 APIs succeeded for `300476.SZ`, range `20240101..20260616`, using the configured custom Tushare API URL.

Audit notes:

- `cashflow` returns usable rows with `n_cashflow_act` and `free_cashflow`; `n_cash_flows_oper_act` is not a valid field for this endpoint.
- `report_rc` returns `eps`, `pe`, `min_price`, and `max_price` rather than `forecast_eps`, `forecast_pe`, and `target_price`.

Blocked:

- None.

Next:

- Start with TE-01.

## Session Note - 2026-06-16 TE-01

Completed:

- Implemented structured SQLite market-data schema in `pyserver/store.py`.
- Added idempotent `INSERT OR REPLACE` sync helpers for `trade_cal`, `daily`, `adj_factor`, `daily_basic`, `fina_indicator`, `income`, `cashflow`, and `balancesheet`.
- Added a local sync smoke script for a small Tushare sample.
- Updated current focus to TE-02; no TE-02 endpoint behavior was changed.

Changed files:

- `pyserver/store.py`
- `pyserver/scripts/tushare_sync_smoke.py`
- `pyserver/README.md`
- `docs/tushare-enhancement-tracker.md`

Verification:

- `cd pyserver && uv run python -m py_compile main.py store.py scripts\tushare_smoke.py scripts\tushare_sync_smoke.py`
- `cd pyserver && uv run python scripts\tushare_sync_smoke.py`
- Sync smoke result for `300476.SZ`, range `20240101..20260616`: `trade_cal` 898 rows, `stock_daily` 592, `adj_factor` 592, `daily_basic` 592, `fina_indicator` 9, `income` 10, `cashflow` 10 unique rows, `balancesheet` 10 unique rows.

Audit notes:

- Tushare returned duplicate `ts_code + ann_date + end_date` rows for `cashflow` and `balancesheet`; sync helpers deduplicate by table primary key before upsert.
- Existing `cache` response table remains untouched in the same `cache.db`.

Blocked:

- None.

Next:

- Start with TE-02.

## Session Note - 2026-06-16 TE-02

Completed:

- Implemented Tushare-backed local reads for `/klines` and `/fundamental`.
- Added local qfq/hfq/raw kline construction from `stock_daily + adj_factor`.
- Added current valuation and growth snapshots from `daily_basic + fina_indicator`.
- Preserved TDX/AkShare/live Tushare fallbacks for missing or insufficient local coverage.
- Added `scripts/te02_route_smoke.py` to prove local route reads work with upstream fallbacks disabled.

Changed files:

- `pyserver/main.py`
- `pyserver/store.py`
- `pyserver/scripts/te02_route_smoke.py`
- `pyserver/README.md`
- `docs/tushare-enhancement-tracker.md`

Verification:

- `cd pyserver && uv run python -m py_compile main.py store.py scripts\te02_route_smoke.py scripts\tushare_sync_smoke.py`
- `cd pyserver && uv run python scripts\tushare_sync_smoke.py --symbol 601138.SH --start 20240101 --end 20260616`
- `cd pyserver && uv run python scripts\tushare_sync_smoke.py --symbol 688256.SH --start 20240101 --end 20260616`
- `cd pyserver && uv run python scripts\te02_route_smoke.py --symbols 300476,601138,688256 --start 20240101 --end 20260616`
- HTTP smoke via temporary uvicorn on port 8014 for `300476`, `601138`, and `688256`: each returned 592 bars from `2024-01-02` to `2026-06-16` plus non-null `pe_ttm`, `pb`, `market_cap`, and `profit_yoy`.

Audit notes:

- The local route smoke temporarily disables TDX, AkShare, and live Tushare fallback helpers, so success proves the structured SQLite read path is sufficient for the synced symbols.
- `uv run` needed escalation once because uv tried to initialize a user-level cache under `AppData\Local\uv`; the same smoke then completed successfully.
- The temporary HTTP smoke also needed escalation because the sandbox blocked launching a background venv Python process.

Blocked:

- None.

Next:

- Start with TE-03.

## Session Note - 2026-06-16 TE-03

Completed:

- Implemented TE-03 historical fundamentals API.
- Added local point-in-time snapshots using `fina_indicator.ann_date` as `effective_date`.
- Added latest-known valuation lookup from `daily_basic` with `trade_date <= effective_date`.
- Added typed web client support and a route smoke script.
- Updated current focus to TE-04.

Changed files:

- `pyserver/store.py`
- `pyserver/main.py`
- `pyserver/scripts/te03_history_smoke.py`
- `web/lib/pyserver.ts`
- `web/test/pyserver.test.ts`
- `pyserver/README.md`
- `docs/tushare-enhancement-tracker.md`

Verification:

- `cd pyserver && uv run python -m py_compile main.py store.py scripts\te03_history_smoke.py`
- `cd pyserver && uv run python scripts\te03_history_smoke.py --symbols 300476,601138,688256 --start 20240101 --end 20260616`
- `cd web && .\node_modules\.bin\tsc --noEmit`
- `cd web && node --test --import tsx test\pyserver.test.ts`
- `cd web && npm run test` was attempted after `npm install --ignore-scripts`; 14 tests passed, including the new pyserver client test, but the full suite failed because `better-sqlite3` native bindings were unavailable under local Node v24.15.0 without Visual Studio C++ build tools.

Audit notes:

- Smoke result: `300476`, `601138`, and `688256` each returned 9 historical snapshots for `20240101..20260616`.
- The route intentionally does not call live Tushare/AkShare fallbacks; unsynced local history returns `[]`.
- `npm install` without `--ignore-scripts` failed because `better-sqlite3` had no Node v24 prebuilt binary and node-gyp could not find a Visual Studio C++ toolchain.

Blocked:

- Full web test suite in this environment is blocked by the missing `better-sqlite3` native binding.

Next:

- Start with TE-04.

## Session Note - 2026-06-16 TE-04

Completed:

- Implemented TE-04 backtest historical fundamentals wiring.
- `/api/backtest` now passes point-in-time historical fundamentals into each `SymbolSeries`.
- Missing or failed historical fundamentals degrade to price-only backtest inputs instead of skipping symbols.
- Added a backtest regression asserting future `effective_date` snapshots do not affect earlier rebalances.
- Lazy-loaded the default DeepSeek scorer so injected-scorer backtests no longer require `better-sqlite3`.
- Updated current focus to TE-05.

Changed files:

- `web/app/api/backtest/route.ts`
- `web/lib/backtest.ts`
- `web/test/backtest.test.ts`
- `docs/tushare-enhancement-tracker.md`

Verification:

- `cd web && .\node_modules\.bin\tsc --noEmit`
- `cd web && node --test --import tsx test\backtest.test.ts` (15 passed)
- `cd web && node --test --import tsx test\dashboard.test.ts` (3 passed)
- `cd web && npm run test` was attempted; 32 tests passed, and the remaining 13 failures were the same missing `better-sqlite3` native binding issue.

Blocked:

- Runtime execution of tests importing `web/lib/cache.ts` remains blocked in this environment by missing `better-sqlite3` native bindings.

Next:

- Start with TE-05.

## Session Note - 2026-06-16 TE-05

Completed:

- Implemented TE-05 rule scorer fundamental enhancement.
- Expanded deterministic dashboard scoring to use valuation, profitability/quality, growth, and optional cash-flow quality factors.
- Added graceful missing-field handling with a neutral fallback fundamental score.
- Exposed local Tushare quality, cash-flow, and quarterly growth fields through pyserver fundamental responses and web client types.
- Updated DeepSeek live scoring payloads to include the same expanded fundamental fields.
- Updated current focus to TE-06.

Changed files:

- `pyserver/main.py`
- `pyserver/store.py`
- `web/app/signals/page.tsx`
- `web/lib/backtest.ts`
- `web/lib/dashboardBacktest.ts`
- `web/lib/deepseek.ts`
- `web/lib/pyserver.ts`
- `web/scripts/snapshot.ts`
- `web/test/dashboard.test.ts`
- `docs/tushare-enhancement-tracker.md`

Verification:

- `cd pyserver && uv run python -m py_compile main.py store.py`
- `cd web && .\node_modules\.bin\tsc --noEmit`
- `cd web && node --test --import tsx test\dashboard.test.ts` (5 passed)
- `cd web && npm test` was attempted; 34 tests passed, and the remaining 13 failures were the same missing `better-sqlite3` native binding issue under local Node v24.15.0.

Blocked:

- Full web test suite remains blocked in this environment by the missing `better-sqlite3` native binding.

Next:

- Start with TE-06.

## Session Note - 2026-06-16 TE-06

Completed:

- Implemented TE-06 real A-share trading constraints.
- Added local Tushare `stk_limit` storage and sync wiring.
- Exposed optional adjusted `limit_up` / `limit_down` fields from `/klines`.
- Updated the backtest engine to prefer real limit-up and limit-down prices before falling back to board-level heuristics.
- Kept the existing missing-bar suspension behavior for blocked trades and last-close mark-to-market.
- Updated current focus to TE-07.

Changed files:

- `pyserver/store.py`
- `pyserver/main.py`
- `pyserver/scripts/te02_route_smoke.py`
- `pyserver/README.md`
- `web/lib/pyserver.ts`
- `web/lib/backtest.ts`
- `web/test/backtest.test.ts`
- `docs/tushare-enhancement-tracker.md`

Verification:

- `cd pyserver && uv run python -m py_compile main.py store.py scripts\te02_route_smoke.py scripts\tushare_sync_smoke.py`
- `cd pyserver && uv run python -c "...in-memory stk_limit join smoke..."` returned an adjusted K-line row with `limit_up` and `limit_down`.
- `cd web && .\node_modules\.bin\tsc --noEmit`
- `cd web && node --test --import tsx test\backtest.test.ts` (17 passed)
- `cd web && npm test` was attempted; 36 tests passed, and the remaining 13 failures were the existing missing `better-sqlite3` native binding issue under local Node v24.15.0.

Blocked:

- Full web test suite remains blocked in this environment by the missing `better-sqlite3` native binding.

Next:

- Start with TE-07.

## Session Note - 2026-06-17 TE-07

Completed:

- Implemented TE-07 money-flow and research revision factors.
- Added local structured `moneyflow` and `report_rc` storage and sync support.
- Added `/factors/history` for point-in-time strategy factors and exposed latest factors through `/fundamental`.
- Wired historical factors into `/api/backtest`; factor and fundamental snapshots are merged as of each rebalance date.
- Extended DeepSeek payloads, the deterministic dashboard scorer, the live signals page, and static snapshot output with optional money-flow/research fields.
- Updated current focus to TE-08.

Changed files:

- `pyserver/store.py`
- `pyserver/main.py`
- `pyserver/scripts/te02_route_smoke.py`
- `pyserver/scripts/te07_factor_smoke.py`
- `pyserver/README.md`
- `web/lib/pyserver.ts`
- `web/lib/deepseek.ts`
- `web/lib/backtest.ts`
- `web/lib/dashboardBacktest.ts`
- `web/app/api/backtest/route.ts`
- `web/app/signals/page.tsx`
- `web/scripts/snapshot.ts`
- `web/test/backtest.test.ts`
- `web/test/dashboard.test.ts`
- `web/test/pyserver.test.ts`
- `docs/tushare-enhancement-tracker.md`

Verification:

- `cd pyserver && uv run python -m py_compile main.py store.py scripts\te07_factor_smoke.py scripts\tushare_sync_smoke.py scripts\te02_route_smoke.py`
- `cd web && .\node_modules\.bin\tsc --noEmit`
- `cd web && node --test --import tsx test\backtest.test.ts` (17 passed)
- `cd web && node --test --import tsx test\dashboard.test.ts` (6 passed)
- `cd web && node --test --import tsx test\pyserver.test.ts` (3 passed)
- `cd pyserver && uv run python scripts\tushare_sync_smoke.py --symbol 300476.SZ --start 20240101 --end 20260616`
- `cd pyserver && uv run python scripts\te07_factor_smoke.py --symbols 300476 --start 20240101 --end 20260616`
- `cd web && npm test` was attempted; 38 tests passed, and the remaining 13 failures were the existing missing `better-sqlite3` native binding issue under local Node v24.15.0.

Smoke result:

- Sync smoke wrote `moneyflow` 592 rows and `report_rc` 162 rows for `300476.SZ`.
- TE-07 route smoke returned 619 factor snapshots for `300476`, latest `2026-06-16`, with `mf5=0.262`, `buy_ratio=0.5581`, and `revision=9.6616`.

Blocked:

- Full web test suite remains blocked in this environment by the missing `better-sqlite3` native binding.

Next:

- Start with TE-08.

## Session Note - 2026-06-17 TE-08

Completed:

- Implemented TE-08 dashboard data automation.
- `web/scripts/build-dashboard.ts` now defaults to local pyserver/Tushare data instead of agent-only kimi-datasource CSVs.
- Added `DASHBOARD_SOURCE=csv` as the explicit legacy CSV compatibility path.
- Dashboard input loading now fetches `/klines`, `/fundamentals/history`, and `/factors/history`, then merges point-in-time factor snapshots for the deterministic scorer.
- Updated dashboard page copy, README, and AGENTS instructions.

Changed files:

- `web/lib/dashboardData.ts`
- `web/scripts/build-dashboard.ts`
- `web/test/dashboard-data.test.ts`
- `web/app/dashboard/page.tsx`
- `AGENTS.md`
- `README.md`
- `docs/tushare-enhancement-tracker.md`

Verification:

- `cd web && .\node_modules\.bin\tsc --noEmit`
- `cd web && node --test --import tsx test\dashboard-data.test.ts` (2 passed)
- `cd web && node --test --import tsx test\dashboard.test.ts` (6 passed)
- `cd web && node --test --import tsx test\pyserver.test.ts` (3 passed)
- `cd web && node --test --import tsx test\backtest.test.ts` (17 passed)
- `cd web && npm test` was attempted; 40 tests passed, and the remaining 13 failures were the existing missing `better-sqlite3` native binding issue under local Node v24.15.0.

Blocked:

- Live `cd web && npx tsx scripts/build-dashboard.ts` verification was not completed because `http://localhost:8001/health` timed out in this session. The script path is covered by mocked pyserver tests; full generation still requires a responsive pyserver and sufficient local Tushare sync coverage.

Next:

- Start with TE-09.

## Session Note - 2026-06-17 TE-09

Completed:

- Implemented TE-09 documentation and operating guide.
- Added root README guidance for env vars, Tushare sync flow, dashboard generation, cache policy, cleanup, verification, and known limitations.
- Added pyserver operating guidance for structured Tushare tables, one-symbol sync commands, endpoint cache policy, verification checklist, and sidecar caveats.
- Marked the Tushare enhancement tracker complete with no remaining open TE items.

Changed files:

- `README.md`
- `pyserver/README.md`
- `docs/tushare-enhancement-tracker.md`

Verification:

- Manual documentation review.
- `git -c safe.directory=C:/Users/zanec/tmp/silicon-civilization-stock-trade diff --check` (passed; only CRLF normalization warnings for touched README files).
- `rg -n "环境变量|Tushare 数据运营流程|缓存策略|已知限制|结构化 Tushare 表|验证清单|Status: done|Session Note - 2026-06-17 TE-09|no open TE items" README.md pyserver\README.md docs\tushare-enhancement-tracker.md`

Blocked:

- None.

Next:

- No open Tushare enhancement item remains. Future work should start from a new tracker item or a focused follow-up request.
