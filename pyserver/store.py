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
CREATE INDEX IF NOT EXISTS idx_stk_limit_trade_date
  ON stk_limit (trade_date);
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
    "stk_limit": ("ts_code", "trade_date", "up_limit", "down_limit"),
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
    "stk_limit": ("ts_code", "trade_date"),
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
    "stk_limit": ("stk_limit", ",".join(TABLE_COLUMNS["stk_limit"])),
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
