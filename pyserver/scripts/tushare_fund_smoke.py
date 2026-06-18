"""Smoke-sync Tushare public-fund basics and portfolio holdings."""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

import tushare as ts
from dotenv import load_dotenv


PYSERVER_DIR = Path(__file__).resolve().parents[1]
if str(PYSERVER_DIR) not in sys.path:
    sys.path.insert(0, str(PYSERVER_DIR))

from store import connect, sync_fund_basic, sync_fund_portfolio, table_counts  # noqa: E402


def parse_csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch a small Tushare fund-holdings sample into SQLite.",
    )
    parser.add_argument(
        "--symbols",
        default="300476.SZ",
        help="Comma-separated A-share ts_codes to query in fund_portfolio.",
    )
    parser.add_argument(
        "--start",
        default=(date.today() - timedelta(days=760)).strftime("%Y%m%d"),
        help="Start date in YYYYMMDD form.",
    )
    parser.add_argument(
        "--end",
        default=date.today().strftime("%Y%m%d"),
        help="End date in YYYYMMDD form.",
    )
    parser.add_argument(
        "--markets",
        default="E,O",
        help="Comma-separated fund_basic markets to sync, usually E,O.",
    )
    parser.add_argument(
        "--skip-fund-basic",
        action="store_true",
        help="Only sync fund_portfolio holdings.",
    )
    return parser.parse_args()


def configure_tushare():
    load_dotenv(PYSERVER_DIR / ".env")
    token = os.environ.get("TUSHARE_TOKEN")
    if not token:
        raise RuntimeError("TUSHARE_TOKEN is not set in pyserver/.env or the environment.")

    api_url = os.environ.get("TUSHARE_API_URL", "").strip()
    if api_url:
        from tushare.pro import client as tushare_client

        tushare_client.DataApi._DataApi__http_url = api_url

    ts.set_token(token)
    return ts.pro_api()


def compact_symbol(ts_code: str) -> str:
    return ts_code.split(".")[0]


def run_step(label: str, fn: Callable[[], object]) -> bool:
    try:
        result = fn()
    except Exception as exc:  # noqa: BLE001 - operator-facing smoke should continue.
        print(f"{label}: failed; {type(exc).__name__}: {exc}")
        return False
    print(f"{label}: {result}")
    return True


def main() -> int:
    args = parse_args()
    symbols = parse_csv(args.symbols)
    markets = parse_csv(args.markets)
    if not symbols:
        print("--symbols is required", file=sys.stderr)
        return 2

    try:
        pro = configure_tushare()
    except Exception as exc:  # noqa: BLE001 - operator-facing script.
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    print("Tushare fund holdings smoke")
    print(f"symbols: {', '.join(symbols)}")
    print(f"range: {args.start}..{args.end}")
    print(f"fund_basic markets: {'skipped' if args.skip_fund_basic else ', '.join(markets)}")
    print("token: configured")
    print(f"api_url: {'custom' if os.environ.get('TUSHARE_API_URL') else 'default'}")

    failures = 0
    with connect() as conn:
        if not args.skip_fund_basic:
            for market in markets:
                ok = run_step(
                    f"fund_basic:{market}",
                    lambda market=market: sync_fund_basic(pro, conn, market=market),
                )
                failures += 0 if ok else 1

        for symbol in symbols:
            def sync_symbol(symbol: str = symbol):
                result = sync_fund_portfolio(
                    pro,
                    conn,
                    symbol=symbol,
                    start_date=args.start,
                    end_date=args.end,
                )
                if result.written_rows == 0 and "." in symbol:
                    fallback = sync_fund_portfolio(
                        pro,
                        conn,
                        symbol=compact_symbol(symbol),
                        start_date=args.start,
                        end_date=args.end,
                    )
                    if fallback.written_rows > result.written_rows:
                        return fallback
                return result

            ok = run_step(f"fund_portfolio:{symbol}", sync_symbol)
            failures += 0 if ok else 1

        counts = table_counts(conn)

    print("table counts:")
    for table in ("fund_basic", "fund_portfolio"):
        print(f"- {table}: {counts.get(table, 0)}")

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
