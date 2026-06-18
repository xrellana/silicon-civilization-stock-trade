// Typed client for the Python Tushare sidecar. Adds a thin in-process dedupe
// on top of pyserver's own SQLite cache to coalesce burst calls within a render.
const BASE = process.env.PYSERVER_URL ?? "http://localhost:8001";
// Default 180s — Tushare HK endpoints are rate-limited at 2/min, so a few
// HK symbols may need to wait in pyserver's token bucket before being served.
const TIMEOUT_MS = Number(process.env.PYSERVER_TIMEOUT_MS ?? 180_000);

export interface Kline {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  limit_up?: number | null;
  limit_down?: number | null;
}

export interface Fundamental {
  symbol: string;
  name?: string | null;
  pe_ttm?: number | null;
  pb?: number | null;
  market_cap?: number | null;
  revenue_yoy?: number | null;
  profit_yoy?: number | null;
  q_revenue_yoy?: number | null;
  q_profit_yoy?: number | null;
  roe?: number | null;
  gross_margin?: number | null;
  net_margin?: number | null;
  ocf_to_profit?: number | null;
  moneyflow_main_pct_5d?: number | null;
  moneyflow_main_pct_20d?: number | null;
  moneyflow_large_net_vol_5d?: number | null;
  moneyflow_retail_net_vol_5d?: number | null;
  research_report_count?: number | null;
  research_buy_ratio?: number | null;
  research_eps_median?: number | null;
  research_target_median?: number | null;
  research_revision_pct?: number | null;
  research_upside_pct?: number | null;
}

export interface HistoricalFundamental {
  symbol: string;
  effective_date: string;
  report_date: string;
  pe_ttm?: number | null;
  pb?: number | null;
  market_cap?: number | null;
  revenue_yoy?: number | null;
  profit_yoy?: number | null;
  q_revenue_yoy?: number | null;
  q_profit_yoy?: number | null;
  roe?: number | null;
  gross_margin?: number | null;
  net_margin?: number | null;
  ocf_to_profit?: number | null;
  moneyflow_main_pct_5d?: number | null;
  moneyflow_main_pct_20d?: number | null;
  moneyflow_large_net_vol_5d?: number | null;
  moneyflow_retail_net_vol_5d?: number | null;
  research_report_count?: number | null;
  research_buy_ratio?: number | null;
  research_eps_median?: number | null;
  research_target_median?: number | null;
  research_revision_pct?: number | null;
  research_upside_pct?: number | null;
}

export interface HistoricalSignalFactor {
  symbol: string;
  effective_date: string;
  moneyflow_main_pct_5d?: number | null;
  moneyflow_main_pct_20d?: number | null;
  moneyflow_large_net_vol_5d?: number | null;
  moneyflow_retail_net_vol_5d?: number | null;
  research_report_count?: number | null;
  research_buy_ratio?: number | null;
  research_eps_median?: number | null;
  research_target_median?: number | null;
  research_revision_pct?: number | null;
  research_upside_pct?: number | null;
}

const inflight = new Map<string, Promise<unknown>>();

async function get<T>(path: string, params: Record<string, string>): Promise<T> {
  const qs = new URLSearchParams(params).toString();
  const key = `${path}?${qs}`;
  const existing = inflight.get(key);
  if (existing) return existing as Promise<T>;
  const p = (async () => {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), TIMEOUT_MS);
    try {
      const r = await fetch(`${BASE}${path}?${qs}`, { cache: "no-store", signal: ctrl.signal });
      if (!r.ok) throw new Error(`pyserver ${path} ${r.status}: ${await r.text()}`);
      return (await r.json()) as T;
    } finally {
      clearTimeout(timer);
    }
  })();
  inflight.set(key, p);
  try {
    return await p;
  } finally {
    // brief dedupe only — release after settle so cache layer below handles repeats
    setTimeout(() => inflight.delete(key), 100);
  }
}

export function fetchKlines(symbol: string, start = "20230101", end?: string) {
  const params: Record<string, string> = { symbol, start, adjust: "qfq" };
  if (end) params.end = end;
  return get<Kline[]>("/klines", params);
}

export function fetchFundamental(symbol: string) {
  return get<Fundamental>("/fundamental", { symbol });
}

export function fetchHistoricalFundamentals(symbol: string, start = "20230101", end?: string) {
  const params: Record<string, string> = { symbol, start };
  if (end) params.end = end;
  return get<HistoricalFundamental[]>("/fundamentals/history", params);
}

export function fetchHistoricalSignalFactors(symbol: string, start = "20230101", end?: string) {
  const params: Record<string, string> = { symbol, start };
  if (end) params.end = end;
  return get<HistoricalSignalFactor[]>("/factors/history", params);
}

export interface FundHolding {
  fund_code: string;
  fund_name?: string | null;
  management?: string | null;
  fund_type?: string | null;
  report_date?: string | null;
  ann_date?: string | null;
  mkv?: number | null;
  amount?: number | null;
  stk_mkv_ratio?: number | null;
  stk_float_ratio?: number | null;
}

export interface FundHoldingSummary {
  symbol: string;
  report_date?: string | null;
  fund_count: number;
  heavy_count: number;
  total_mkv: number;
  max_weight?: number | null;
  top_funds: FundHolding[];
}

export function fetchFundHoldings(symbols: string[], limit = 5) {
  const uniq = [...new Set(symbols.map((s) => s.trim()).filter(Boolean))];
  if (uniq.length === 0) return Promise.resolve([] as FundHoldingSummary[]);
  return get<FundHoldingSummary[]>("/fund-holdings", {
    symbols: uniq.join(","),
    limit: String(limit),
  });
}

export interface Analyst {
  symbol: string;
  buy_count?: number | null;
  total_count?: number | null;
  buy_ratio?: number | null;
  consensus_eps_next?: number | null;
  implied_target?: number | null;
  current_price?: number | null;
  upside_pct?: number | null;
}

export function fetchAnalyst(symbol: string) {
  return get<Analyst>("/analyst", { symbol });
}

export function fetchAnalysts(symbols: string[]) {
  const uniq = [...new Set(symbols.map((s) => s.trim()).filter(Boolean))];
  if (uniq.length === 0) return Promise.resolve([] as Analyst[]);
  return get<Analyst[]>("/analysts", { symbols: uniq.join(",") });
}

export function fetchSpot(symbol: string) {
  return get<{ symbol: string; name: string; price: number; change_pct: number }>(
    "/spot",
    { symbol },
  );
}

export interface Spot {
  symbol: string;
  name: string;
  price: number;
  change_pct: number;
  volume?: number;
  turnover?: number;
}

export function fetchSpots(symbols: string[]) {
  const uniq = [...new Set(symbols.map((s) => s.trim()).filter(Boolean))];
  if (uniq.length === 0) return Promise.resolve([] as Spot[]);
  return get<Spot[]>("/spots", { symbols: uniq.join(",") });
}
