"""Smoke-test configured Tushare Pro endpoint access.

This is an operator-facing audit script for TE-00. It intentionally avoids the
FastAPI response cache and prints enough shape information to decide which
Tushare APIs can be used as primary data sources in later work items.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import tushare as ts
from dotenv import load_dotenv


PYSERVER_DIR = Path(__file__).resolve().parents[1]
ENV_PATH = PYSERVER_DIR / ".env"


@dataclass(frozen=True)
class ApiCheck:
    name: str
    params: dict[str, Any]
    fields: str | None = None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Audit which Tushare Pro APIs are available for this token.",
    )
    parser.add_argument(
        "--symbol",
        default="300476.SZ",
        help="A-share ts_code used for symbol-scoped endpoints.",
    )
    parser.add_argument(
        "--start",
        default="20240101",
        help="Start date in YYYYMMDD form for range endpoints.",
    )
    parser.add_argument(
        "--end",
        default=date.today().strftime("%Y%m%d"),
        help="End date in YYYYMMDD form for range endpoints.",
    )
    parser.add_argument(
        "--trade-date",
        default=None,
        help="Trade date in YYYYMMDD form for date-scoped endpoints; defaults to --end.",
    )
    return parser.parse_args()


def configure_tushare() -> str:
    load_dotenv(ENV_PATH)
    token = os.environ.get("TUSHARE_TOKEN")
    if not token:
        raise RuntimeError("TUSHARE_TOKEN is not set in pyserver/.env or the environment.")

    api_url = os.environ.get("TUSHARE_API_URL", "").strip()
    if api_url:
        from tushare.pro import client as tushare_client

        tushare_client.DataApi._DataApi__http_url = api_url

    ts.set_token(token)
    return token


def build_checks(args: argparse.Namespace) -> list[ApiCheck]:
    symbol = args.symbol
    start = args.start
    end = args.end
    trade_date = args.trade_date or end

    return [
        ApiCheck(
            "trade_cal",
            {"exchange": "SSE", "start_date": start, "end_date": end},
            "exchange,cal_date,is_open,pretrade_date",
        ),
        ApiCheck(
            "daily",
            {"ts_code": symbol, "start_date": start, "end_date": end},
            "ts_code,trade_date,open,high,low,close,pre_close,change,pct_chg,vol,amount",
        ),
        ApiCheck(
            "adj_factor",
            {"ts_code": symbol, "start_date": start, "end_date": end},
            "ts_code,trade_date,adj_factor",
        ),
        ApiCheck(
            "daily_basic",
            {"ts_code": symbol, "start_date": start, "end_date": end},
            "ts_code,trade_date,close,turnover_rate,volume_ratio,pe,pe_ttm,pb,ps_ttm,total_mv,circ_mv",
        ),
        ApiCheck(
            "fina_indicator",
            {"ts_code": symbol, "start_date": start, "end_date": end},
            "ts_code,ann_date,end_date,roe,grossprofit_margin,netprofit_margin,netprofit_yoy,or_yoy,ocf_to_profit",
        ),
        ApiCheck(
            "income",
            {"ts_code": symbol, "start_date": start, "end_date": end},
            "ts_code,ann_date,end_date,total_revenue,revenue,n_income,n_income_attr_p",
        ),
        ApiCheck(
            "balancesheet",
            {"ts_code": symbol, "start_date": start, "end_date": end},
            "ts_code,ann_date,end_date,total_assets,total_liab,total_hldr_eqy_exc_min_int",
        ),
        ApiCheck(
            "cashflow",
            {"ts_code": symbol, "start_date": start, "end_date": end},
            "ts_code,ann_date,end_date,n_cashflow_act,free_cashflow",
        ),
        ApiCheck(
            "moneyflow",
            {"ts_code": symbol, "start_date": start, "end_date": end},
            "ts_code,trade_date,buy_sm_vol,sell_sm_vol,buy_lg_vol,sell_lg_vol,net_mf_vol,net_mf_amount",
        ),
        ApiCheck(
            "stk_limit",
            {"trade_date": trade_date},
            "ts_code,trade_date,up_limit,down_limit",
        ),
        ApiCheck(
            "report_rc",
            {"ts_code": symbol, "start_date": start, "end_date": end},
            "ts_code,name,report_date,org_name,rating,eps,pe,min_price,max_price",
        ),
    ]


def call_tushare(
    pro: Any,
    check: ApiCheck,
    *,
    sanitizer: Callable[[Any], Any],
) -> dict[str, Any]:
    params = dict(check.params)
    if check.fields:
        params["fields"] = check.fields

    started = time.perf_counter()
    try:
        method = getattr(pro, check.name, None)
        if method is None:
            df = pro.query(check.name, **params)
        else:
            df = method(**params)
        elapsed_ms = round((time.perf_counter() - started) * 1000, 1)

        if df is None:
            columns: list[str] = []
            rows = 0
            sample = None
        elif isinstance(df, pd.DataFrame):
            columns = [str(column) for column in df.columns]
            rows = int(len(df))
            sample = df.head(1).to_dict("records")[0] if rows else None
        else:
            columns = []
            rows = 1
            sample = df

        return {
            "api": check.name,
            "ok": True,
            "elapsed_ms": elapsed_ms,
            "rows": rows,
            "columns": columns,
            "sample": sanitizer(sample),
        }
    except Exception as exc:  # noqa: BLE001 - smoke audit must continue per API.
        elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
        return {
            "api": check.name,
            "ok": False,
            "elapsed_ms": elapsed_ms,
            "rows": 0,
            "columns": [],
            "error": sanitizer(f"{type(exc).__name__}: {exc}"),
        }


def make_sanitizer(token: str) -> Callable[[Any], Any]:
    def sanitize(value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, str):
            return value.replace(token, "[redacted]")
        if isinstance(value, bool):
            return value
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            return value if math.isfinite(value) else None
        if isinstance(value, dict):
            return {str(key): sanitize(inner) for key, inner in value.items()}
        if isinstance(value, (list, tuple)):
            return [sanitize(inner) for inner in value]
        if pd.isna(value):
            return None
        if hasattr(value, "item"):
            try:
                return sanitize(value.item())
            except (TypeError, ValueError):
                pass
        if hasattr(value, "isoformat"):
            try:
                return value.isoformat()
            except (TypeError, ValueError):
                pass
        return str(value).replace(token, "[redacted]")

    return sanitize


def print_result(result: dict[str, Any]) -> None:
    status = "ok" if result["ok"] else "failed"
    print(f"\n[{result['api']}] {status} ({result['elapsed_ms']} ms)")
    print(f"rows: {result['rows']}")
    print(f"columns: {', '.join(result['columns']) if result['columns'] else '(none)'}")
    if result["ok"]:
        print(
            "sample: "
            + json.dumps(result["sample"], ensure_ascii=False, sort_keys=True),
        )
    else:
        print(f"error: {result['error']}")


def main() -> int:
    args = parse_args()
    try:
        token = configure_tushare()
    except Exception as exc:  # noqa: BLE001 - produce a concise operator error.
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    sanitizer = make_sanitizer(token)
    pro = ts.pro_api()
    checks = build_checks(args)

    print("Tushare capability smoke audit")
    print(f"env_file: {ENV_PATH}")
    print("token: configured")
    print(f"api_url: {'custom' if os.environ.get('TUSHARE_API_URL') else 'default'}")
    print(f"symbol: {args.symbol}")
    print(f"range: {args.start}..{args.end}")
    print(f"trade_date: {args.trade_date or args.end}")

    failures = 0
    for check in checks:
        result = call_tushare(pro, check, sanitizer=sanitizer)
        print_result(result)
        if not result["ok"]:
            failures += 1

    print(f"\nSummary: {len(checks) - failures}/{len(checks)} APIs succeeded.")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
