"""TE-02 smoke: verify local structured Tushare reads serve route handlers.

This intentionally patches upstream fallbacks to fail. If the smoke succeeds,
`/klines` was served from `stock_daily + adj_factor + stk_limit`, and
`/fundamental` was served from `daily_basic + fina_indicator`.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path
from typing import Any, Callable


PYSERVER_DIR = Path(__file__).resolve().parents[1]
if str(PYSERVER_DIR) not in sys.path:
    sys.path.insert(0, str(PYSERVER_DIR))

import main  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Verify TE-02 local route reads without live upstream fallbacks.",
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


def fail(name: str) -> Callable[..., Any]:
    def _fail(*_: Any, **__: Any) -> Any:
        raise AssertionError(f"unexpected fallback call: {name}")

    return _fail


def clear_route_cache(symbols: list[str], start: str, end: str) -> None:
    with main.db() as conn:
        for symbol in symbols:
            conn.execute(
                "DELETE FROM cache WHERE key = ?",
                (f"kline:v3:{symbol}:{start}:{end}:qfq",),
            )
            conn.execute("DELETE FROM cache WHERE key = ?", (f"fund:v4:{symbol}",))


def seed_name_cache(symbols: list[str]) -> None:
    for symbol in symbols:
        ts_code, _ = main._to_ts_code(symbol)
        main._NAME_CACHE[ts_code] = symbol


def disable_fallbacks() -> None:
    main._tdx_klines = fail("tdx klines")
    main._ak_a_spot = fail("akshare spot/fundamental")
    main._with_retries = fail("live Tushare/AkShare request")
    main._latest_profit_yoy = fail("live fina_indicator growth fallback")


def require(value: Any, message: str) -> None:
    if not value:
        raise AssertionError(message)


def main_cli() -> int:
    args = parse_args()
    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    require(symbols, "no symbols supplied")

    clear_route_cache(symbols, args.start, args.end)
    seed_name_cache(symbols)
    disable_fallbacks()

    print("TE-02 local route smoke")
    print(f"symbols: {', '.join(symbols)}")
    print(f"range: {args.start}..{args.end}")

    for symbol in symbols:
        klines = main.klines(symbol=symbol, start=args.start, end=args.end, adjust="qfq")
        require(isinstance(klines, list) and klines, f"{symbol} returned no klines")
        fundamental = main.fundamental(symbol=symbol)
        for field in ("pe_ttm", "pb", "market_cap", "profit_yoy"):
            require(fundamental.get(field) is not None, f"{symbol} missing {field}")
        print(
            f"- {symbol}: bars={len(klines)}, "
            f"first={klines[0]['date']}, last={klines[-1]['date']}, "
            f"pe_ttm={fundamental['pe_ttm']}, pb={fundamental['pb']}, "
            f"market_cap={fundamental['market_cap']}, "
            f"profit_yoy={fundamental['profit_yoy']}, "
            f"revenue_yoy={fundamental.get('revenue_yoy')}",
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main_cli())
