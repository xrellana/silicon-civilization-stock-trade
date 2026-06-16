"""Structured SQLite storage for local Tushare market data.

The existing `cache` table remains a short-lived response cache in `main.py`.
These tables are durable, queryable market-data tables used by the Tushare
enhancement work items. All writes are idempotent via primary-key upserts.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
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

CREATE TABLE IF NOT EXISTS trade_cal (
  exchange TEXT NOT NULL,
  cal_date TEXT NOT NULL,
  is_open INTEGER,
  pretrade_date TEXT,
  PRIMARY KEY (exchange, cal_date)
);

CREATE INDEX IF NOT EXISTS idx_stock_daily_trade_date
  ON stock_daily (trade_date);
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
    "trade_cal": ("exchange", "cal_date", "is_open", "pretrade_date"),
}


PRIMARY_KEYS: dict[str, tuple[str, ...]] = {
    "stock_daily": ("ts_code", "trade_date"),
    "adj_factor": ("ts_code", "trade_date"),
    "daily_basic": ("ts_code", "trade_date"),
    "fina_indicator": ("ts_code", "ann_date", "end_date"),
    "income": ("ts_code", "ann_date", "end_date"),
    "cashflow": ("ts_code", "ann_date", "end_date"),
    "balancesheet": ("ts_code", "ann_date", "end_date"),
    "trade_cal": ("exchange", "cal_date"),
}


ENDPOINTS: dict[str, tuple[str, str]] = {
    "daily": ("stock_daily", ",".join(TABLE_COLUMNS["stock_daily"])),
    "adj_factor": ("adj_factor", ",".join(TABLE_COLUMNS["adj_factor"])),
    "daily_basic": ("daily_basic", ",".join(TABLE_COLUMNS["daily_basic"])),
    "fina_indicator": ("fina_indicator", ",".join(TABLE_COLUMNS["fina_indicator"])),
    "income": ("income", ",".join(TABLE_COLUMNS["income"])),
    "cashflow": ("cashflow", ",".join(TABLE_COLUMNS["cashflow"])),
    "balancesheet": ("balancesheet", ",".join(TABLE_COLUMNS["balancesheet"])),
}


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
    if missing:
        raise ValueError(f"{api or table} response missing columns: {', '.join(missing)}")

    placeholders = ",".join("?" for _ in columns)
    column_sql = ",".join(columns)
    sql = f"INSERT OR REPLACE INTO {table} ({column_sql}) VALUES ({placeholders})"
    work = df.loc[:, columns].drop_duplicates(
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


def table_counts(conn: sqlite3.Connection) -> dict[str, int]:
    return {
        table: int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
        for table in TABLE_COLUMNS
    }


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
