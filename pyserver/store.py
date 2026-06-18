"""Structured SQLite storage for local Tushare market data.

The existing `cache` table remains a short-lived response cache in `main.py`.
These tables are durable, queryable market-data tables used by the Tushare
enhancement work items. All writes are idempotent via primary-key upserts.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

import pandas as pd


DB_PATH = Path(__file__).parent / "cache.db"


SCHEMA = """
CREATE TABLE IF NOT EXISTS stock_daily (
  ts_code TEXT NOT NULL,
  trade_date TEXT NOT NULL,
  open REAL,
  high REAL,
  low REAL,
  close REAL,
  pre_close REAL,
  change REAL,
  pct_chg REAL,
  vol REAL,
  amount REAL,
  PRIMARY KEY (ts_code, trade_date)
);

CREATE TABLE IF NOT EXISTS adj_factor (
  ts_code TEXT NOT NULL,
  trade_date TEXT NOT NULL,
  adj_factor REAL,
  PRIMARY KEY (ts_code, trade_date)
);

CREATE TABLE IF NOT EXISTS stk_limit (
  ts_code TEXT NOT NULL,
  trade_date TEXT NOT NULL,
  up_limit REAL,
  down_limit REAL,
  PRIMARY KEY (ts_code, trade_date)
);

CREATE TABLE IF NOT EXISTS moneyflow (
  ts_code TEXT NOT NULL,
  trade_date TEXT NOT NULL,
  buy_sm_vol REAL,
  sell_sm_vol REAL,
  buy_lg_vol REAL,
  sell_lg_vol REAL,
  net_mf_vol REAL,
  net_mf_amount REAL,
  PRIMARY KEY (ts_code, trade_date)
);

CREATE TABLE IF NOT EXISTS daily_basic (
  ts_code TEXT NOT NULL,
  trade_date TEXT NOT NULL,
  close REAL,
  turnover_rate REAL,
  volume_ratio REAL,
  pe REAL,
  pe_ttm REAL,
  pb REAL,
  ps_ttm REAL,
  total_mv REAL,
  circ_mv REAL,
  PRIMARY KEY (ts_code, trade_date)
);

CREATE TABLE IF NOT EXISTS fina_indicator (
  ts_code TEXT NOT NULL,
  ann_date TEXT NOT NULL,
  end_date TEXT NOT NULL,
  roe REAL,
  grossprofit_margin REAL,
  netprofit_margin REAL,
  netprofit_yoy REAL,
  q_netprofit_yoy REAL,
  q_profit_yoy REAL,
  or_yoy REAL,
  q_sales_yoy REAL,
  ocf_to_profit REAL,
  PRIMARY KEY (ts_code, ann_date, end_date)
);

CREATE TABLE IF NOT EXISTS income (
  ts_code TEXT NOT NULL,
  ann_date TEXT NOT NULL,
  end_date TEXT NOT NULL,
  total_revenue REAL,
  revenue REAL,
  n_income REAL,
  n_income_attr_p REAL,
  PRIMARY KEY (ts_code, ann_date, end_date)
);

CREATE TABLE IF NOT EXISTS cashflow (
  ts_code TEXT NOT NULL,
  ann_date TEXT NOT NULL,
  end_date TEXT NOT NULL,
  n_cashflow_act REAL,
  free_cashflow REAL,
  PRIMARY KEY (ts_code, ann_date, end_date)
);

CREATE TABLE IF NOT EXISTS balancesheet (
  ts_code TEXT NOT NULL,
  ann_date TEXT NOT NULL,
  end_date TEXT NOT NULL,
  total_assets REAL,
  total_liab REAL,
  total_hldr_eqy_exc_min_int REAL,
  PRIMARY KEY (ts_code, ann_date, end_date)
);

CREATE TABLE IF NOT EXISTS report_rc (
  ts_code TEXT NOT NULL,
  name TEXT,
  report_date TEXT NOT NULL,
  org_name TEXT,
  rating TEXT,
  eps REAL,
  pe REAL,
  min_price REAL,
  max_price REAL,
  PRIMARY KEY (ts_code, report_date, org_name)
);

CREATE TABLE IF NOT EXISTS trade_cal (
  exchange TEXT NOT NULL,
  cal_date TEXT NOT NULL,
  is_open INTEGER,
  pretrade_date TEXT,
  PRIMARY KEY (exchange, cal_date)
);

CREATE TABLE IF NOT EXISTS fund_basic (
  ts_code TEXT NOT NULL,
  name TEXT,
  management TEXT,
  fund_type TEXT,
  found_date TEXT,
  list_date TEXT,
  status TEXT,
  invest_type TEXT,
  type TEXT,
  market TEXT,
  PRIMARY KEY (ts_code)
);

CREATE TABLE IF NOT EXISTS fund_portfolio (
  ts_code TEXT NOT NULL,
  ann_date TEXT NOT NULL,
  end_date TEXT NOT NULL,
  symbol TEXT NOT NULL,
  mkv REAL,
  amount REAL,
  stk_mkv_ratio REAL,
  stk_float_ratio REAL,
  PRIMARY KEY (ts_code, ann_date, end_date, symbol)
);

CREATE INDEX IF NOT EXISTS idx_stock_daily_trade_date
  ON stock_daily (trade_date);
CREATE INDEX IF NOT EXISTS idx_stk_limit_trade_date
  ON stk_limit (trade_date);
CREATE INDEX IF NOT EXISTS idx_moneyflow_trade_date
  ON moneyflow (ts_code, trade_date);
CREATE INDEX IF NOT EXISTS idx_daily_basic_trade_date
  ON daily_basic (trade_date);
CREATE INDEX IF NOT EXISTS idx_fina_indicator_effective
  ON fina_indicator (ts_code, ann_date, end_date);
CREATE INDEX IF NOT EXISTS idx_income_effective
  ON income (ts_code, ann_date, end_date);
CREATE INDEX IF NOT EXISTS idx_cashflow_effective
  ON cashflow (ts_code, ann_date, end_date);
CREATE INDEX IF NOT EXISTS idx_balancesheet_effective
  ON balancesheet (ts_code, ann_date, end_date);
CREATE INDEX IF NOT EXISTS idx_report_rc_report_date
  ON report_rc (ts_code, report_date);
CREATE INDEX IF NOT EXISTS idx_fund_portfolio_symbol_end_date
  ON fund_portfolio (symbol, end_date);
CREATE INDEX IF NOT EXISTS idx_fund_portfolio_fund
  ON fund_portfolio (ts_code, end_date);
"""


TABLE_COLUMNS: dict[str, tuple[str, ...]] = {
    "stock_daily": (
        "ts_code",
        "trade_date",
        "open",
        "high",
        "low",
        "close",
        "pre_close",
        "change",
        "pct_chg",
        "vol",
        "amount",
    ),
    "adj_factor": ("ts_code", "trade_date", "adj_factor"),
    "stk_limit": ("ts_code", "trade_date", "up_limit", "down_limit"),
    "moneyflow": (
        "ts_code",
        "trade_date",
        "buy_sm_vol",
        "sell_sm_vol",
        "buy_lg_vol",
        "sell_lg_vol",
        "net_mf_vol",
        "net_mf_amount",
    ),
    "daily_basic": (
        "ts_code",
        "trade_date",
        "close",
        "turnover_rate",
        "volume_ratio",
        "pe",
        "pe_ttm",
        "pb",
        "ps_ttm",
        "total_mv",
        "circ_mv",
    ),
    "fina_indicator": (
        "ts_code",
        "ann_date",
        "end_date",
        "roe",
        "grossprofit_margin",
        "netprofit_margin",
        "netprofit_yoy",
        "q_netprofit_yoy",
        "q_profit_yoy",
        "or_yoy",
        "q_sales_yoy",
        "ocf_to_profit",
    ),
    "income": (
        "ts_code",
        "ann_date",
        "end_date",
        "total_revenue",
        "revenue",
        "n_income",
        "n_income_attr_p",
    ),
    "cashflow": (
        "ts_code",
        "ann_date",
        "end_date",
        "n_cashflow_act",
        "free_cashflow",
    ),
    "balancesheet": (
        "ts_code",
        "ann_date",
        "end_date",
        "total_assets",
        "total_liab",
        "total_hldr_eqy_exc_min_int",
    ),
    "report_rc": (
        "ts_code",
        "name",
        "report_date",
        "org_name",
        "rating",
        "eps",
        "pe",
        "min_price",
        "max_price",
    ),
    "trade_cal": ("exchange", "cal_date", "is_open", "pretrade_date"),
    "fund_basic": (
        "ts_code",
        "name",
        "management",
        "fund_type",
        "found_date",
        "list_date",
        "status",
        "invest_type",
        "type",
        "market",
    ),
    "fund_portfolio": (
        "ts_code",
        "ann_date",
        "end_date",
        "symbol",
        "mkv",
        "amount",
        "stk_mkv_ratio",
        "stk_float_ratio",
    ),
}


PRIMARY_KEYS: dict[str, tuple[str, ...]] = {
    "stock_daily": ("ts_code", "trade_date"),
    "adj_factor": ("ts_code", "trade_date"),
    "stk_limit": ("ts_code", "trade_date"),
    "moneyflow": ("ts_code", "trade_date"),
    "daily_basic": ("ts_code", "trade_date"),
    "fina_indicator": ("ts_code", "ann_date", "end_date"),
    "income": ("ts_code", "ann_date", "end_date"),
    "cashflow": ("ts_code", "ann_date", "end_date"),
    "balancesheet": ("ts_code", "ann_date", "end_date"),
    "report_rc": ("ts_code", "report_date", "org_name"),
    "trade_cal": ("exchange", "cal_date"),
    "fund_basic": ("ts_code",),
    "fund_portfolio": ("ts_code", "ann_date", "end_date", "symbol"),
}


ENDPOINTS: dict[str, tuple[str, str]] = {
    "daily": ("stock_daily", ",".join(TABLE_COLUMNS["stock_daily"])),
    "adj_factor": ("adj_factor", ",".join(TABLE_COLUMNS["adj_factor"])),
    "stk_limit": ("stk_limit", ",".join(TABLE_COLUMNS["stk_limit"])),
    "moneyflow": ("moneyflow", ",".join(TABLE_COLUMNS["moneyflow"])),
    "daily_basic": ("daily_basic", ",".join(TABLE_COLUMNS["daily_basic"])),
    "fina_indicator": ("fina_indicator", ",".join(TABLE_COLUMNS["fina_indicator"])),
    "income": ("income", ",".join(TABLE_COLUMNS["income"])),
    "cashflow": ("cashflow", ",".join(TABLE_COLUMNS["cashflow"])),
    "balancesheet": ("balancesheet", ",".join(TABLE_COLUMNS["balancesheet"])),
    "report_rc": ("report_rc", ",".join(TABLE_COLUMNS["report_rc"])),
}

FUND_PORTFOLIO_FIELDS = ",".join(TABLE_COLUMNS["fund_portfolio"])
FUND_BASIC_FIELDS = ",".join(TABLE_COLUMNS["fund_basic"])
FUND_OPTIONAL_TABLES = {"fund_basic", "fund_portfolio"}


@dataclass(frozen=True)
class SyncResult:
    api: str
    table: str
    fetched_rows: int
    written_rows: int


@contextmanager
def connect(db_path: Path = DB_PATH):
    conn = sqlite3.connect(db_path)
    try:
        ensure_schema(conn)
        yield conn
        conn.commit()
    finally:
        conn.close()


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def sync_trade_cal(
    pro: Any,
    conn: sqlite3.Connection,
    *,
    start_date: str,
    end_date: str,
    exchange: str = "SSE",
) -> SyncResult:
    fields = ",".join(TABLE_COLUMNS["trade_cal"])
    df = pro.trade_cal(
        exchange=exchange,
        start_date=start_date,
        end_date=end_date,
        fields=fields,
    )
    return upsert_dataframe(conn, "trade_cal", df)


def sync_fund_basic(
    pro: Any,
    conn: sqlite3.Connection,
    *,
    market: str = "E",
) -> SyncResult:
    df = pro.fund_basic(
        market=market,
        fields=FUND_BASIC_FIELDS,
    )
    return upsert_dataframe(conn, "fund_basic", df, api=f"fund_basic:{market}")


def sync_fund_portfolio(
    pro: Any,
    conn: sqlite3.Connection,
    *,
    symbol: str | None = None,
    ts_code: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> SyncResult:
    params: dict[str, Any] = {"fields": FUND_PORTFOLIO_FIELDS}
    if symbol:
        params["symbol"] = symbol
    if ts_code:
        params["ts_code"] = ts_code
    if start_date:
        params["start_date"] = start_date
    if end_date:
        params["end_date"] = end_date
    df = pro.fund_portfolio(**params)
    return upsert_dataframe(conn, "fund_portfolio", df, api="fund_portfolio")


def sync_symbol_endpoint(
    pro: Any,
    conn: sqlite3.Connection,
    *,
    api: str,
    ts_code: str,
    start_date: str,
    end_date: str,
) -> SyncResult:
    if api not in ENDPOINTS:
        allowed = ", ".join(sorted(ENDPOINTS))
        raise ValueError(f"Unsupported symbol endpoint {api!r}; expected one of: {allowed}")
    table, fields = ENDPOINTS[api]
    method = getattr(pro, api)
    df = method(
        ts_code=ts_code,
        start_date=start_date,
        end_date=end_date,
        fields=fields,
    )
    return upsert_dataframe(conn, table, df, api=api)


def sync_symbol_market_data(
    pro: Any,
    conn: sqlite3.Connection,
    *,
    ts_code: str,
    start_date: str,
    end_date: str,
    apis: Iterable[str] | None = None,
) -> list[SyncResult]:
    selected = list(apis or ENDPOINTS)
    return [
        sync_symbol_endpoint(
            pro,
            conn,
            api=api,
            ts_code=ts_code,
            start_date=start_date,
            end_date=end_date,
        )
        for api in selected
    ]


def upsert_dataframe(
    conn: sqlite3.Connection,
    table: str,
    df: pd.DataFrame | None,
    *,
    api: str | None = None,
) -> SyncResult:
    if table not in TABLE_COLUMNS:
        raise ValueError(f"Unknown table {table!r}")

    columns = TABLE_COLUMNS[table]
    fetched_rows = 0 if df is None else int(len(df))
    if df is None or df.empty:
        return SyncResult(api=api or table, table=table, fetched_rows=0, written_rows=0)

    missing = [column for column in columns if column not in df.columns]
    if missing and table in FUND_OPTIONAL_TABLES:
        missing_keys = [column for column in missing if column in PRIMARY_KEYS[table]]
        if missing_keys:
            raise ValueError(f"{api or table} response missing key columns: {', '.join(missing_keys)}")
        df = df.copy()
        for column in missing:
            df[column] = None
    elif missing:
        raise ValueError(f"{api or table} response missing columns: {', '.join(missing)}")

    placeholders = ",".join("?" for _ in columns)
    column_sql = ",".join(columns)
    sql = f"INSERT OR REPLACE INTO {table} ({column_sql}) VALUES ({placeholders})"
    work = df.loc[:, columns].copy()
    if table == "report_rc":
        work["org_name"] = work["org_name"].fillna("")
    work = work.drop_duplicates(
        subset=list(PRIMARY_KEYS[table]),
        keep="last",
    )
    rows = [
        tuple(_clean_value(row[column]) for column in columns)
        for row in work.to_dict("records")
    ]
    conn.executemany(sql, rows)
    return SyncResult(
        api=api or table,
        table=table,
        fetched_rows=fetched_rows,
        written_rows=len(rows),
    )


def read_fund_holding_summaries(
    conn: sqlite3.Connection,
    *,
    ts_codes: Iterable[str],
    limit: int = 5,
    heavy_weight_threshold: float = 5.0,
) -> list[dict[str, Any]]:
    """Summarize latest disclosed fund holdings for each requested stock."""
    out: list[dict[str, Any]] = []
    for ts_code in ts_codes:
        aliases = _fund_symbol_aliases(ts_code)
        placeholders = ",".join("?" for _ in aliases)
        latest = conn.execute(
            f"""
            SELECT MAX(end_date)
            FROM fund_portfolio
            WHERE symbol IN ({placeholders})
            """,
            tuple(aliases),
        ).fetchone()
        latest_end_date = latest[0] if latest is not None else None
        if latest_end_date is None:
            out.append(_empty_fund_summary(ts_code))
            continue

        rows = conn.execute(
            f"""
            SELECT
              p.ts_code,
              p.ann_date,
              p.end_date,
              p.symbol,
              p.mkv,
              p.amount,
              p.stk_mkv_ratio,
              p.stk_float_ratio,
              b.name,
              b.management,
              b.fund_type
            FROM fund_portfolio p
            LEFT JOIN fund_basic b ON b.ts_code = p.ts_code
            WHERE p.symbol IN ({placeholders}) AND p.end_date = ?
            ORDER BY p.ann_date DESC,
                     p.stk_mkv_ratio DESC,
                     p.mkv DESC,
                     p.ts_code
            """,
            (*aliases, latest_end_date),
        ).fetchall()

        deduped: list[tuple[Any, ...]] = []
        seen_funds: set[str] = set()
        for row in rows:
            fund_code = str(row[0])
            if fund_code in seen_funds:
                continue
            seen_funds.add(fund_code)
            deduped.append(row)

        total_mkv = _sum_numbers(row[4] for row in deduped) or 0.0
        weights = [value for value in (_number_or_none(row[6]) for row in deduped) if value is not None]
        heavy_count = sum(1 for value in weights if value >= heavy_weight_threshold)
        top_rows = sorted(
            deduped,
            key=lambda row: (
                _number_or_none(row[6]) if _number_or_none(row[6]) is not None else -1.0,
                _number_or_none(row[4]) if _number_or_none(row[4]) is not None else -1.0,
            ),
            reverse=True,
        )[:max(limit, 0)]

        out.append({
            "symbol": ts_code,
            "report_date": _format_optional_ymd(latest_end_date),
            "fund_count": len(deduped),
            "heavy_count": heavy_count,
            "total_mkv": round(total_mkv, 4),
            "max_weight": round(max(weights), 4) if weights else None,
            "top_funds": [_fund_holding_row_to_dict(row) for row in top_rows],
        })
    return out


def table_counts(conn: sqlite3.Connection) -> dict[str, int]:
    return {
        table: int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
        for table in TABLE_COLUMNS
    }


def read_adjusted_klines(
    conn: sqlite3.Connection,
    *,
    ts_code: str,
    start_date: str,
    end_date: str,
    adjust: str,
) -> list[dict[str, float | str]] | None:
    rows = conn.execute(
        """
        SELECT
          d.trade_date,
          d.open,
          d.high,
          d.low,
          d.close,
          d.vol,
          a.adj_factor,
          l.up_limit,
          l.down_limit
        FROM stock_daily d
        LEFT JOIN adj_factor a
          ON a.ts_code = d.ts_code AND a.trade_date = d.trade_date
        LEFT JOIN stk_limit l
          ON l.ts_code = d.ts_code AND l.trade_date = d.trade_date
        WHERE d.ts_code = ? AND d.trade_date >= ? AND d.trade_date <= ?
        ORDER BY d.trade_date
        """,
        (ts_code, start_date, end_date),
    ).fetchall()
    if not rows:
        return None
    if not _has_reasonable_coverage(rows[0][0], rows[-1][0], start_date, end_date):
        return None

    if adjust not in {"", "qfq", "hfq"}:
        raise ValueError(f"Unsupported adjustment {adjust!r}")

    factors: list[float | None] = [
        None if row[6] is None else float(row[6])
        for row in rows
    ]
    if adjust in {"qfq", "hfq"} and any(factor is None or factor <= 0 for factor in factors):
        return None
    qfq_base = factors[-1] if adjust == "qfq" else None
    if adjust == "qfq" and (qfq_base is None or qfq_base <= 0):
        return None

    out: list[dict[str, float | str]] = []
    for row, factor in zip(rows, factors):
        trade_date, open_, high, low, close, vol, _, up_limit, down_limit = row
        prices = (open_, high, low, close)
        if any(value is None for value in prices):
            return None
        multiplier = 1.0
        if adjust == "qfq":
            multiplier = float(factor) / float(qfq_base)
        elif adjust == "hfq":
            multiplier = float(factor)
        out.append({
            "date": _format_ymd(str(trade_date)),
            "open": _round_price(float(open_) * multiplier),
            "high": _round_price(float(high) * multiplier),
            "low": _round_price(float(low) * multiplier),
            "close": _round_price(float(close) * multiplier),
            "volume": float(vol or 0),
        })
        if up_limit is not None:
            out[-1]["limit_up"] = _round_price(float(up_limit) * multiplier)
        if down_limit is not None:
            out[-1]["limit_down"] = _round_price(float(down_limit) * multiplier)
    return out


def read_latest_fundamental(
    conn: sqlite3.Connection,
    *,
    ts_code: str,
) -> dict[str, float] | None:
    out: dict[str, float] = {}
    basic = conn.execute(
        """
        SELECT pe_ttm, pb, total_mv
        FROM daily_basic
        WHERE ts_code = ?
        ORDER BY trade_date DESC
        LIMIT 1
        """,
        (ts_code,),
    ).fetchone()
    if basic is not None:
        pe_ttm, pb, total_mv = basic
        _set_number(out, "pe_ttm", pe_ttm)
        _set_number(out, "pb", pb)
        if total_mv is not None:
            # Tushare daily_basic total_mv is in 10k CNY; API returns 100M CNY.
            out["market_cap"] = float(total_mv) / 1e4

    indicator = conn.execute(
        """
        SELECT
          roe,
          grossprofit_margin,
          netprofit_margin,
          netprofit_yoy,
          q_netprofit_yoy,
          q_profit_yoy,
          or_yoy,
          q_sales_yoy,
          ocf_to_profit
        FROM fina_indicator
        WHERE ts_code = ?
        ORDER BY ann_date DESC, end_date DESC
        LIMIT 1
        """,
        (ts_code,),
    ).fetchone()
    if indicator is not None:
        (
            roe,
            grossprofit_margin,
            netprofit_margin,
            netprofit_yoy,
            q_netprofit_yoy,
            q_profit_yoy,
            or_yoy,
            q_sales_yoy,
            ocf_to_profit,
        ) = indicator
        profit_yoy = _first_number(netprofit_yoy, q_netprofit_yoy, q_profit_yoy)
        revenue_yoy = _first_number(or_yoy, q_sales_yoy)
        q_profit = _first_number(q_netprofit_yoy, q_profit_yoy)
        if profit_yoy is not None:
            out["profit_yoy"] = profit_yoy
        if revenue_yoy is not None:
            out["revenue_yoy"] = revenue_yoy
        if q_profit is not None:
            out["q_profit_yoy"] = q_profit
        if q_sales_yoy is not None:
            out["q_revenue_yoy"] = float(q_sales_yoy)
        _set_number(out, "roe", roe)
        _set_number(out, "gross_margin", grossprofit_margin)
        _set_number(out, "net_margin", netprofit_margin)
        _set_number(out, "ocf_to_profit", ocf_to_profit)

    return out or None


def read_historical_fundamentals(
    conn: sqlite3.Connection,
    *,
    ts_code: str,
    start_date: str,
    end_date: str,
) -> list[dict[str, float | str | None]]:
    """Return report snapshots only once their announcement date is known.

    Tushare financial tables provide `ann_date`; that is the point-in-time
    effective date. If a future source ever lacks it, fall back to conservative
    statutory-style lags from the report period.
    """
    rows = conn.execute(
        """
        SELECT
          ann_date,
          end_date,
          roe,
          grossprofit_margin,
          netprofit_margin,
          netprofit_yoy,
          q_netprofit_yoy,
          q_profit_yoy,
          or_yoy,
          q_sales_yoy,
          ocf_to_profit
        FROM fina_indicator
        WHERE ts_code = ?
        ORDER BY ann_date, end_date
        """,
        (ts_code,),
    ).fetchall()
    if not rows:
        return []

    out: list[dict[str, float | str | None]] = []
    for row in rows:
        (
            ann_date,
            report_end_date,
            roe,
            grossprofit_margin,
            netprofit_margin,
            netprofit_yoy,
            q_netprofit_yoy,
            q_profit_yoy,
            or_yoy,
            q_sales_yoy,
            ocf_to_profit,
        ) = row
        report_date = _compact_date_or_none(report_end_date)
        effective_date = _effective_disclosure_date(ann_date, report_date)
        if effective_date is None or report_date is None:
            continue
        if effective_date < start_date or effective_date > end_date:
            continue

        basic = conn.execute(
            """
            SELECT pe_ttm, pb, total_mv
            FROM daily_basic
            WHERE ts_code = ? AND trade_date <= ?
            ORDER BY trade_date DESC
            LIMIT 1
            """,
            (ts_code, effective_date),
        ).fetchone()

        snapshot: dict[str, float | str | None] = {
            "effective_date": _format_ymd(effective_date),
            "report_date": _format_ymd(report_date),
        }
        if basic is not None:
            pe_ttm, pb, total_mv = basic
            _set_optional_number(snapshot, "pe_ttm", pe_ttm)
            _set_optional_number(snapshot, "pb", pb)
            if total_mv is not None:
                # Tushare daily_basic total_mv is in 10k CNY; API returns 100M CNY.
                snapshot["market_cap"] = float(total_mv) / 1e4

        revenue_yoy = _first_number(or_yoy, q_sales_yoy)
        profit_yoy = _first_number(netprofit_yoy, q_netprofit_yoy, q_profit_yoy)
        q_profit = _first_number(q_netprofit_yoy, q_profit_yoy)
        _set_optional_number(snapshot, "revenue_yoy", revenue_yoy)
        _set_optional_number(snapshot, "profit_yoy", profit_yoy)
        _set_optional_number(snapshot, "q_revenue_yoy", q_sales_yoy)
        _set_optional_number(snapshot, "q_profit_yoy", q_profit)
        _set_optional_number(snapshot, "roe", roe)
        _set_optional_number(snapshot, "gross_margin", grossprofit_margin)
        _set_optional_number(snapshot, "net_margin", netprofit_margin)
        _set_optional_number(snapshot, "ocf_to_profit", ocf_to_profit)
        out.append(snapshot)

    out.sort(key=lambda item: (str(item["effective_date"]), str(item["report_date"])))
    return out


def read_latest_signal_factors(
    conn: sqlite3.Connection,
    *,
    ts_code: str,
) -> dict[str, float | int] | None:
    dates = [
        row[0]
        for row in (
            conn.execute(
                "SELECT MAX(trade_date) FROM moneyflow WHERE ts_code = ?",
                (ts_code,),
            ).fetchone(),
            conn.execute(
                "SELECT MAX(report_date) FROM report_rc WHERE ts_code = ?",
                (ts_code,),
            ).fetchone(),
        )
        if row is not None and row[0] is not None
    ]
    if not dates:
        return None
    out = _read_signal_factors_as_of(conn, ts_code=ts_code, as_of=max(str(d) for d in dates))
    out.pop("effective_date", None)
    return out or None


def read_historical_signal_factors(
    conn: sqlite3.Connection,
    *,
    ts_code: str,
    start_date: str,
    end_date: str,
) -> list[dict[str, float | int | str]]:
    rows = conn.execute(
        """
        SELECT trade_date AS effective_date
        FROM moneyflow
        WHERE ts_code = ? AND trade_date >= ? AND trade_date <= ?
        UNION
        SELECT report_date AS effective_date
        FROM report_rc
        WHERE ts_code = ? AND report_date >= ? AND report_date <= ?
        ORDER BY effective_date
        """,
        (ts_code, start_date, end_date, ts_code, start_date, end_date),
    ).fetchall()
    out: list[dict[str, float | int | str]] = []
    for (effective_date,) in rows:
        factors = _read_signal_factors_as_of(
            conn,
            ts_code=ts_code,
            as_of=str(effective_date),
        )
        if factors:
            out.append(factors)
    return out


def _read_signal_factors_as_of(
    conn: sqlite3.Connection,
    *,
    ts_code: str,
    as_of: str,
) -> dict[str, float | int | str]:
    effective_date = _compact_date_or_none(as_of)
    if effective_date is None:
        return {}

    out: dict[str, float | int | str] = {"effective_date": _format_ymd(effective_date)}
    _attach_moneyflow_window(out, conn, ts_code=ts_code, as_of=effective_date, days=5)
    _attach_moneyflow_window(out, conn, ts_code=ts_code, as_of=effective_date, days=20)
    _attach_research_window(out, conn, ts_code=ts_code, as_of=effective_date)
    return out if len(out) > 1 else {}


def _attach_moneyflow_window(
    out: dict[str, float | int | str],
    conn: sqlite3.Connection,
    *,
    ts_code: str,
    as_of: str,
    days: int,
) -> None:
    rows = conn.execute(
        """
        SELECT buy_sm_vol, sell_sm_vol, buy_lg_vol, sell_lg_vol, net_mf_amount
        FROM moneyflow
        WHERE ts_code = ? AND trade_date <= ?
        ORDER BY trade_date DESC
        LIMIT ?
        """,
        (ts_code, as_of, days),
    ).fetchall()
    if not rows:
        return

    net_amount = _sum_numbers(row[4] for row in rows)
    circ_mv_row = conn.execute(
        """
        SELECT circ_mv
        FROM daily_basic
        WHERE ts_code = ? AND trade_date <= ?
        ORDER BY trade_date DESC
        LIMIT 1
        """,
        (ts_code, as_of),
    ).fetchone()
    circ_mv = _number_or_none(circ_mv_row[0]) if circ_mv_row is not None else None
    if net_amount is not None and circ_mv is not None and circ_mv > 0:
        # Tushare moneyflow net_mf_amount and daily_basic circ_mv are both in
        # 10k CNY, so this is net main-force flow as percent of free-float MV.
        out[f"moneyflow_main_pct_{days}d"] = round(net_amount / circ_mv * 100, 4)

    if days == 5:
        large_net = _sum_diffs((row[2], row[3]) for row in rows)
        retail_net = _sum_diffs((row[0], row[1]) for row in rows)
        if large_net is not None:
            out["moneyflow_large_net_vol_5d"] = round(large_net, 4)
        if retail_net is not None:
            out["moneyflow_retail_net_vol_5d"] = round(retail_net, 4)


def _attach_research_window(
    out: dict[str, float | int | str],
    conn: sqlite3.Connection,
    *,
    ts_code: str,
    as_of: str,
) -> None:
    since_180 = _shift_ymd(as_of, -180)
    rows = conn.execute(
        """
        SELECT report_date, rating, eps, min_price, max_price
        FROM report_rc
        WHERE ts_code = ? AND report_date <= ? AND report_date >= ?
        ORDER BY report_date
        """,
        (ts_code, as_of, since_180),
    ).fetchall()
    if not rows:
        return

    out["research_report_count"] = len(rows)
    buy_count = sum(1 for row in rows if _is_bullish_rating(row[1]))
    out["research_buy_ratio"] = round(buy_count / len(rows), 4)

    eps_values = [value for value in (_number_or_none(row[2]) for row in rows) if value is not None]
    eps_median = _median(eps_values)
    if eps_median is not None:
        out["research_eps_median"] = round(eps_median, 4)

    targets = [
        target
        for target in (
            _target_from_range(_number_or_none(row[3]), _number_or_none(row[4]))
            for row in rows
        )
        if target is not None
    ]
    target_median = _median(targets)
    if target_median is not None:
        out["research_target_median"] = round(target_median, 4)
        current = _latest_close_as_of(conn, ts_code=ts_code, as_of=as_of)
        if current is not None and current > 0:
            out["research_upside_pct"] = round((target_median / current - 1) * 100, 4)

    recent_since = _shift_ymd(as_of, -60)
    prior_since = _shift_ymd(as_of, -120)
    recent_eps = [
        value
        for value in (
            _number_or_none(row[2])
            for row in rows
            if str(row[0]) > recent_since
        )
        if value is not None
    ]
    prior_eps = [
        value
        for value in (
            _number_or_none(row[2])
            for row in rows
            if prior_since < str(row[0]) <= recent_since
        )
        if value is not None
    ]
    recent_median = _median(recent_eps)
    prior_median = _median(prior_eps)
    if recent_median is not None and prior_median is not None and prior_median > 0:
        out["research_revision_pct"] = round((recent_median / prior_median - 1) * 100, 4)


def _latest_close_as_of(
    conn: sqlite3.Connection,
    *,
    ts_code: str,
    as_of: str,
) -> float | None:
    row = conn.execute(
        """
        SELECT close
        FROM daily_basic
        WHERE ts_code = ? AND trade_date <= ?
        ORDER BY trade_date DESC
        LIMIT 1
        """,
        (ts_code, as_of),
    ).fetchone()
    if row is None or row[0] is None:
        row = conn.execute(
            """
            SELECT close
            FROM stock_daily
            WHERE ts_code = ? AND trade_date <= ?
            ORDER BY trade_date DESC
            LIMIT 1
            """,
            (ts_code, as_of),
        ).fetchone()
    return _number_or_none(row[0]) if row is not None else None


def _fund_symbol_aliases(ts_code: str) -> list[str]:
    compact = ts_code.split(".")[0]
    aliases: list[str] = []
    for value in (ts_code.upper(), compact):
        if value and value not in aliases:
            aliases.append(value)
    return aliases


def _empty_fund_summary(ts_code: str) -> dict[str, Any]:
    return {
        "symbol": ts_code,
        "report_date": None,
        "fund_count": 0,
        "heavy_count": 0,
        "total_mkv": 0.0,
        "max_weight": None,
        "top_funds": [],
    }


def _fund_holding_row_to_dict(row: tuple[Any, ...]) -> dict[str, Any]:
    (
        fund_code,
        ann_date,
        report_date,
        _symbol,
        mkv,
        amount,
        stk_mkv_ratio,
        stk_float_ratio,
        fund_name,
        management,
        fund_type,
    ) = row
    return {
        "fund_code": fund_code,
        "fund_name": fund_name,
        "management": management,
        "fund_type": fund_type,
        "report_date": _format_optional_ymd(report_date),
        "ann_date": _format_optional_ymd(ann_date),
        "mkv": _number_or_none(mkv),
        "amount": _number_or_none(amount),
        "stk_mkv_ratio": _number_or_none(stk_mkv_ratio),
        "stk_float_ratio": _number_or_none(stk_float_ratio),
    }


def _is_bullish_rating(value: Any) -> bool:
    text = str(value or "")
    return any(
        token in text
        for token in (
            "\u4e70\u5165",  # buy
            "\u63a8\u8350",  # recommend
            "\u5f3a\u70c8\u63a8\u8350",  # strong recommend
            "\u589e\u6301",  # overweight
        )
    )


def _target_from_range(min_price: float | None, max_price: float | None) -> float | None:
    if min_price is not None and max_price is not None and min_price > 0 and max_price > 0:
        return (min_price + max_price) / 2
    if min_price is not None and min_price > 0:
        return min_price
    if max_price is not None and max_price > 0:
        return max_price
    return None


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    return float(pd.Series(values).median())


def _number_or_none(value: Any) -> float | None:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except TypeError:
        pass
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if pd.notna(number) else None


def _sum_numbers(values: Iterable[Any]) -> float | None:
    total = 0.0
    count = 0
    for value in values:
        number = _number_or_none(value)
        if number is None:
            continue
        total += number
        count += 1
    return total if count else None


def _sum_diffs(values: Iterable[tuple[Any, Any]]) -> float | None:
    total = 0.0
    count = 0
    for buy, sell in values:
        buy_number = _number_or_none(buy)
        sell_number = _number_or_none(sell)
        if buy_number is None and sell_number is None:
            continue
        total += (buy_number or 0.0) - (sell_number or 0.0)
        count += 1
    return total if count else None


def _shift_ymd(value: str, days: int) -> str:
    return (_parse_ymd(value) + timedelta(days=days)).strftime("%Y%m%d")


def _clean_value(value: Any) -> Any:
    if value is None:
        return None
    if pd.isna(value):
        return None
    if hasattr(value, "item"):
        try:
            return value.item()
        except (TypeError, ValueError):
            pass
    return value


def _format_ymd(value: str) -> str:
    return f"{value[:4]}-{value[4:6]}-{value[6:]}"


def _format_optional_ymd(value: Any) -> str | None:
    compact = _compact_date_or_none(value)
    return _format_ymd(compact) if compact is not None else None


def _round_price(value: float) -> float:
    return round(value, 4)


def _set_number(out: dict[str, float], key: str, value: Any) -> None:
    if value is not None:
        out[key] = float(value)


def _set_optional_number(out: dict[str, float | str | None], key: str, value: Any) -> None:
    if value is not None:
        out[key] = float(value)


def _first_number(*values: Any) -> float | None:
    for value in values:
        if value is not None:
            return float(value)
    return None


def _has_reasonable_coverage(
    first_trade_date: str,
    last_trade_date: str,
    start_date: str,
    end_date: str,
) -> bool:
    """Reject obvious partial local ranges so callers can use live fallbacks."""
    try:
        start = _parse_ymd(start_date)
        end = _parse_ymd(end_date)
        first = _parse_ymd(first_trade_date)
        last = _parse_ymd(last_trade_date)
    except ValueError:
        return False
    if first > start + timedelta(days=10):
        return False
    if last < end - timedelta(days=10):
        return False
    return True


def _parse_ymd(value: str) -> datetime:
    return datetime.strptime(value, "%Y%m%d")


def _compact_date_or_none(value: Any) -> str | None:
    if value is None:
        return None
    compact = str(value).replace("-", "").strip()
    if not compact or compact.lower() == "nan":
        return None
    try:
        _parse_ymd(compact)
    except ValueError:
        return None
    return compact


def _effective_disclosure_date(ann_date: Any, report_date: str | None) -> str | None:
    announced = _compact_date_or_none(ann_date)
    if announced is not None:
        return announced
    if report_date is None:
        return None
    report = _parse_ymd(report_date)
    month_day = report_date[4:]
    if month_day == "1231":
        lag_days = 120
    elif month_day == "0630":
        lag_days = 62
    else:
        lag_days = 30
    return (report + timedelta(days=lag_days)).strftime("%Y%m%d")
