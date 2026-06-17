"""TE-07 smoke: verify local money-flow and research factor route output."""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path
from typing import Any


PYSERVER_DIR = Path(__file__).resolve().parents[1]
if str(PYSERVER_DIR) not in sys.path:
    sys.path.insert(0, str(PYSERVER_DIR))

import main  # noqa: E402


FACTOR_FIELDS = (
    "moneyflow_main_pct_5d",
    "moneyflow_main_pct_20d",
    "moneyflow_large_net_vol_5d",
    "moneyflow_retail_net_vol_5d",
    "research_report_count",
    "research_buy_ratio",
    "research_eps_median",
    "research_target_median",
    "research_revision_pct",
    "research_upside_pct",
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Verify TE-07 /factors/history local point-in-time factors.",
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


def require(value: Any, message: str) -> None:
    if not value:
        raise AssertionError(message)


def clear_route_cache(symbols: list[str], start: str, end: str) -> None:
    with main.db() as conn:
        for symbol in symbols:
            conn.execute(
                "DELETE FROM cache WHERE key = ?",
                (f"factorhist:v1:{symbol}:{start}:{end}",),
            )
            conn.execute("DELETE FROM cache WHERE key = ?", (f"fund:v5:{symbol}",))


def seed_name_cache(symbols: list[str]) -> None:
    for symbol in symbols:
        ts_code, _ = main._to_ts_code(symbol)
        main._NAME_CACHE[ts_code] = symbol


def validate_symbol(symbol: str, start: str, end: str) -> None:
    rows = main.factors_history(symbol=symbol, start=start, end=end)
    require(isinstance(rows, list), f"{symbol} returned non-list factor history")
    require(rows, f"{symbol} returned no factor snapshots")

    previous = ""
    rows_with_factor = 0
    for row in rows:
        effective = compact(str(row.get("effective_date", "")))
        require(start <= effective <= end, f"{symbol} effective_date outside requested range")
        require(previous <= effective, f"{symbol} rows are not sorted")
        previous = effective
        if any(row.get(field) is not None for field in FACTOR_FIELDS):
            rows_with_factor += 1

    require(rows_with_factor > 0, f"{symbol} has no populated factor fields")
    latest = rows[-1]
    current = main.fundamental(symbol=symbol)
    require(
        any(current.get(field) is not None for field in FACTOR_FIELDS),
        f"{symbol} /fundamental did not expose latest signal factors",
    )
    print(
        f"- {symbol}: snapshots={len(rows)}, "
        f"latest={latest['effective_date']}, "
        f"mf5={latest.get('moneyflow_main_pct_5d')}, "
        f"buy_ratio={latest.get('research_buy_ratio')}, "
        f"revision={latest.get('research_revision_pct')}",
    )


def main_cli() -> int:
    args = parse_args()
    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    require(symbols, "no symbols supplied")
    clear_route_cache(symbols, args.start, args.end)
    seed_name_cache(symbols)

    print("TE-07 signal factor smoke")
    print(f"symbols: {', '.join(symbols)}")
    print(f"range: {args.start}..{args.end}")

    for symbol in symbols:
        validate_symbol(symbol, args.start, args.end)

    return 0


if __name__ == "__main__":
    raise SystemExit(main_cli())
