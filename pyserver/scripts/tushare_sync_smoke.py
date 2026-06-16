"""Small TE-01 sync smoke for structured Tushare SQLite tables."""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date
from pathlib import Path

import tushare as ts
from dotenv import load_dotenv


PYSERVER_DIR = Path(__file__).resolve().parents[1]
if str(PYSERVER_DIR) not in sys.path:
    sys.path.insert(0, str(PYSERVER_DIR))

from store import connect, sync_symbol_market_data, sync_trade_cal, table_counts  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch a small Tushare sample into structured SQLite tables.",
    )
    parser.add_argument("--symbol", default="300476.SZ", help="A-share ts_code to sync.")
    parser.add_argument("--start", default="20240101", help="Start date in YYYYMMDD form.")
    parser.add_argument(
        "--end",
        default=date.today().strftime("%Y%m%d"),
        help="End date in YYYYMMDD form.",
    )
    parser.add_argument("--exchange", default="SSE", help="Trade calendar exchange.")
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


def main() -> int:
    args = parse_args()
    try:
        pro = configure_tushare()
    except Exception as exc:  # noqa: BLE001 - operator-facing script.
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    print("Tushare structured sync smoke")
    print(f"symbol: {args.symbol}")
    print(f"range: {args.start}..{args.end}")
    print(f"exchange: {args.exchange}")
    print("token: configured")
    print(f"api_url: {'custom' if os.environ.get('TUSHARE_API_URL') else 'default'}")

    with connect() as conn:
        results = [
            sync_trade_cal(
                pro,
                conn,
                exchange=args.exchange,
                start_date=args.start,
                end_date=args.end,
            ),
            *sync_symbol_market_data(
                pro,
                conn,
                ts_code=args.symbol,
                start_date=args.start,
                end_date=args.end,
            ),
        ]
        counts = table_counts(conn)

    failures = 0
    for result in results:
        status = "ok" if result.written_rows > 0 else "empty"
        print(
            f"{result.api} -> {result.table}: {status}; "
            f"fetched={result.fetched_rows}, written={result.written_rows}",
        )
        if result.written_rows == 0:
            failures += 1

    print("table counts:")
    for table, count in counts.items():
        print(f"- {table}: {count}")

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
