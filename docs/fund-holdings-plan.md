# Fund Holdings Plan

Last updated: 2026-06-18
Status: implemented

Goal:
Use Tushare fund data to show whether the local silicon-civilization stock pool is held by public funds, especially in reported heavy holdings. Treat this as an institutional validation and crowding signal, not as realtime trading data.

## Scope

- Add structured SQLite tables for fund basics and fund portfolio holdings.
- Add sync helpers and smoke tooling so the configured `TUSHARE_TOKEN` can be audited before relying on the data.
- Add a pyserver endpoint that accepts stock symbols and returns fund-holding summaries plus top holder funds.
- Add a typed web client and show the signal in the stock-pool table.
- Keep missing/permission-limited Tushare data non-fatal: pages should continue to render with empty fund-holding fields.

## Data Sources

Tushare Pro APIs to use:

- `fund_basic`: fund metadata such as fund code, name, manager, type, and status.
- `fund_portfolio`: public-fund stock holdings by report period and announcement date.

Important data caveat:
Fund portfolio data is quarterly or periodic disclosure data. It can lag the market and must not be treated as realtime fund buying or selling.

## Planned Tables

`fund_basic`

- Primary key: `ts_code`
- Columns: `ts_code`, `name`, `management`, `fund_type`, `found_date`, `list_date`, `status`, `invest_type`, `type`, `market`

`fund_portfolio`

- Primary key: `ts_code`, `ann_date`, `end_date`, `symbol`
- Columns: `ts_code`, `ann_date`, `end_date`, `symbol`, `mkv`, `amount`, `stk_mkv_ratio`, `stk_float_ratio`
- Index: `symbol`, `end_date`

## Planned API

```text
GET /fund-holdings?symbols=300476,688256&limit=5
```

Response shape:

```json
[
  {
    "symbol": "300476",
    "report_date": "2026-03-31",
    "fund_count": 18,
    "heavy_count": 7,
    "total_mkv": 1234567890,
    "max_weight": 6.2,
    "top_funds": [
      {
        "fund_code": "000001.OF",
        "fund_name": "Example Fund",
        "report_date": "2026-03-31",
        "ann_date": "2026-04-21",
        "mkv": 120000000,
        "amount": 3000000,
        "stk_mkv_ratio": 6.2,
        "stk_float_ratio": 0.5
      }
    ]
  }
]
```

Notes:

- `heavy_count` counts holdings whose `stk_mkv_ratio` is at least 5%.
- `total_mkv` keeps Tushare's source unit. UI labels should avoid pretending it is realtime tradable flow.
- The endpoint reads local structured tables first. If local data is missing and the request contains no more than `FUND_LIVE_MAX_SYMBOLS` stocks, it may attempt a bounded live `fund_portfolio(symbol=...)` fetch and cache the result. Large page requests only read local tables so the UI is not blocked by Tushare.

## Implementation Steps

1. `done`: Write this plan in `docs/`.
2. `done`: Extend `pyserver/store.py` with `fund_basic` and `fund_portfolio` tables, upsert support, sync helpers, and fund-holding summary readers.
3. `done`: Extend `pyserver/main.py` with response models and `GET /fund-holdings`.
4. `done`: Add a pyserver smoke script for fund APIs and document the operational commands.
5. `done`: Add TypeScript client types/functions and a Next.js batch API route.
6. `done`: Add stock-pool table columns for fund count, heavy-fund count, and top holder fund.
7. `done`: Add focused tests for the TypeScript client and Python syntax/store behavior where practical.
8. `done`: Run verification commands and record any environment blockers.

## Verification

Minimum local checks:

```bash
cd pyserver
uv run python -m py_compile main.py store.py scripts/tushare_fund_smoke.py

cd ../web
node --test --import tsx test/pyserver.test.ts
./node_modules/.bin/tsc --noEmit
```

Optional live-data checks when the token has permission:

```bash
cd pyserver
uv run python scripts/tushare_fund_smoke.py --symbols 300476.SZ,688256.SH
uv run uvicorn main:app --port 8001 --reload
curl 'http://localhost:8001/fund-holdings?symbols=300476,688256&limit=5'
```

Completed verification:

```bash
python3 -m py_compile pyserver/main.py pyserver/store.py pyserver/scripts/tushare_fund_smoke.py
cd web && node --test --import tsx test/pyserver.test.ts
cd web && ./node_modules/.bin/tsc --noEmit
cd web && npm test
curl -sS http://127.0.0.1:8001/health
curl -sS --max-time 20 'http://127.0.0.1:8001/fund-holdings?symbols=300476,688256,688041,688047,300474,002049&limit=1'
```

Not run:

- Live `tushare_fund_smoke.py`, because it is the explicit token-permission audit and can consume Tushare quota. The local endpoint path was verified with an empty structured fund table.
