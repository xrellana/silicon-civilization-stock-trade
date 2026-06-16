"""TE-03 smoke: verify point-in-time historical fundamentals route output."""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any


PYSERVER_DIR = Path(__file__).resolve().parents[1]
if str(PYSERVER_DIR) not in sys.path:
    sys.path.insert(0, str(PYSERVER_DIR))

import main  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Verify TE-03 /fundamentals/history local point-in-time snapshots.",
    )
    parser.add_argument(
        "--symbols",
        default="300476,601138,688256",
        help="Comma-separated A-share symbols already synced into cache.db.",
    )
    parser.add_argument("--start", default="20240101", help="Start date in YYYYMMDD form.")
    parser.add_argument(
        "--end",
        default=date.today().strftime("%Y%m%d"),
        help="End date in YYYYMMDD form.",
    )
    return parser.parse_args()


def compact(value: str) -> str:
    return value.replace("-", "")


def previous_day(value: str) -> str:
    return (datetime.strptime(value, "%Y%m%d") - timedelta(days=1)).strftime("%Y%m%d")


def require(value: Any, message: str) -> None:
    if not value:
        raise AssertionError(message)


def clear_route_cache(symbols: list[str]) -> None:
    with main.db() as conn:
        for symbol in symbols:
            conn.execute("DELETE FROM cache WHERE key LIKE ?", (f"fundhist:v1:{symbol}:%",))


def history(symbol: str, start: str, end: str) -> list[dict[str, Any]]:
    rows = main.fundamentals_history(symbol=symbol, start=start, end=end)
    require(isinstance(rows, list), f"{symbol} returned non-list history")
    return rows


def validate_symbol(symbol: str, start: str, end: str) -> None:
    rows = history(symbol, start, end)
    require(rows, f"{symbol} returned no historical fundamental snapshots")

    previous_key: tuple[str, str] | None = None
    for row in rows:
        effective = compact(str(row.get("effective_date", "")))
        report = compact(str(row.get("report_date", "")))
        require(start <= effective <= end, f"{symbol} effective_date outside requested range")
        require(report <= effective, f"{symbol} report_date appears after effective_date")
        key = (effective, report)
        if previous_key is not None:
            require(previous_key <= key, f"{symbol} rows are not sorted")
        previous_key = key

    first = rows[0]
    first_effective = compact(str(first["effective_date"]))
    before_rows = history(symbol, start, previous_day(first_effective))
    leaked = [
        row for row in before_rows
        if row.get("effective_date") == first["effective_date"]
        and row.get("report_date") == first["report_date"]
    ]
    require(not leaked, f"{symbol} first report leaked before disclosure date")

    empty_rows = history(symbol, "19900101", "19900102")
    require(empty_rows == [], f"{symbol} early empty range should return []")

    last = rows[-1]
    require(
        any(row.get("profit_yoy") is not None for row in rows),
        f"{symbol} has no profit_yoy values",
    )
    print(
        f"- {symbol}: snapshots={len(rows)}, "
        f"first={first['effective_date']} report={first['report_date']}, "
        f"last={last['effective_date']} report={last['report_date']}, "
        f"latest pe_ttm={last.get('pe_ttm')}, profit_yoy={last.get('profit_yoy')}",
    )


def main_cli() -> int:
    args = parse_args()
    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    require(symbols, "no symbols supplied")
    clear_route_cache(symbols)

    print("TE-03 historical fundamentals smoke")
    print(f"symbols: {', '.join(symbols)}")
    print(f"range: {args.start}..{args.end}")

    for symbol in symbols:
        validate_symbol(symbol, args.start, args.end)

    return 0


if __name__ == "__main__":
    raise SystemExit(main_cli())
