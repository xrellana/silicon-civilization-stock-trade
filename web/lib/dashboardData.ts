// Utilities for loading dashboard backtest inputs. The default dashboard build
// path reads from the local pyserver/Tushare sidecar; the CSV helpers remain as
// an explicit compatibility path for older .cache/datasource snapshots.
import fs from "node:fs";
import path from "node:path";
import { mapPool } from "./concurrent";
import {
  fetchHistoricalFundamentals,
  fetchHistoricalSignalFactors,
  fetchKlines,
  type HistoricalFundamental,
  type HistoricalSignalFactor,
  type Kline,
} from "./pyserver";
import type { FundamentalSnapshot, SymbolSeries } from "./backtest";
import type { UniverseEntry } from "./universe";

export interface PriceRow {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  ticker: string;
  name?: string;
}

export interface FinancialRow {
  ticker: string;
  reportDate: string; // YYYYMMDD
  eps?: number | null;
  profitYoy?: number | null;
  revenueYoy?: number | null;
}

export interface PyserverDashboardBuildOptions {
  startDate: string; // YYYY-MM-DD
  endDate: string; // YYYY-MM-DD
  concurrency?: number;
  minBars?: number;
  benchmarkSymbol?: string;
  onProgress?: (progress: { done: number; total: number }) => void;
  onLog?: (message: string) => void;
}

export interface PyserverDashboardBuildStats {
  total: number;
  loaded: number;
  skipped: number;
  klineFailed: number;
  fundamentalsFailed: number;
  factorsFailed: number;
  benchmarkFailed: boolean;
}

export interface DashboardSeriesBuildResult {
  series: SymbolSeries[];
  benchmark: PriceRow[];
  stats: PyserverDashboardBuildStats;
}

/** Convert project symbol (e.g. "300308") to data-source ticker ("300308.SZ"). */
export function toDataSourceTicker(symbol: string): string {
  const s = symbol.trim();
  const prefixed = s.match(/^(sh|sz|bj)(\d+)$/i);
  if (prefixed) return `${prefixed[2]}.${prefixed[1].toUpperCase()}`;
  if (/\.(SH|SZ|BJ|HK)$/i.test(s)) return s.toUpperCase();
  if (/^(60|68|9)/.test(s)) return `${s}.SH`;
  if (/^(00|30|20)/.test(s)) return `${s}.SZ`;
  if (/^(4|8|92)/.test(s)) return `${s}.BJ`;
  return s;
}

/** Inverse of toDataSourceTicker — strip the exchange suffix. */
export function toProjectSymbol(ticker: string): string {
  return ticker.replace(/\.(SH|SZ|BJ|HK)$/i, "");
}

function compactDate(date: string): string {
  return date.replaceAll("-", "");
}

function addDays(date: string, days: number): string {
  const d = new Date(`${date}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

function positiveInteger(value: number | undefined, fallback: number): number {
  return typeof value === "number" && Number.isFinite(value) && value > 0
    ? Math.floor(value)
    : fallback;
}

function klineToPriceRow(symbol: string, row: Kline): PriceRow {
  return {
    date: row.date,
    open: row.open,
    high: row.high,
    low: row.low,
    close: row.close,
    volume: row.volume,
    ticker: toDataSourceTicker(symbol),
  };
}

export function mergePointInTimeSnapshots(
  fundamentals: HistoricalFundamental[],
  factors: HistoricalSignalFactor[],
): FundamentalSnapshot[] | undefined {
  const merged: FundamentalSnapshot[] = [...fundamentals, ...factors]
    .filter((snapshot) => Boolean(snapshot.effective_date))
    .sort((a, b) => a.effective_date!.localeCompare(b.effective_date!));
  return merged.length > 0 ? merged : undefined;
}

function parseNumber(v: string | undefined): number | null {
  if (v == null || v === "" || v === "NA" || v === "null") return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

/** Parse a price CSV written by stock_finance_data_get_price. */
export function parsePriceCsv(content: string): PriceRow[] {
  const lines = content
    .replace(/\r\n/g, "\n")
    .split("\n")
    .filter((l) => l.trim());
  if (lines.length < 2) return [];
  const headers = lines[0].split(",").map((h) => h.trim());
  const idx = {
    open: headers.indexOf("open"),
    high: headers.indexOf("high"),
    low: headers.indexOf("low"),
    close: headers.indexOf("close"),
    volume: headers.indexOf("volume"),
    ticker: headers.indexOf("thscode"),
    time: headers.indexOf("time"),
    name: headers.indexOf("thsname_cn"),
  };
  const rows: PriceRow[] = [];
  for (let i = 1; i < lines.length; i++) {
    const cols = lines[i].split(",");
    const date = cols[idx.time]?.trim();
    if (!date) continue;
    rows.push({
      date,
      open: parseNumber(cols[idx.open]) ?? 0,
      high: parseNumber(cols[idx.high]) ?? 0,
      low: parseNumber(cols[idx.low]) ?? 0,
      close: parseNumber(cols[idx.close]) ?? 0,
      volume: parseNumber(cols[idx.volume]) ?? 0,
      ticker: cols[idx.ticker]?.trim() ?? "",
      name: cols[idx.name]?.trim() || undefined,
    });
  }
  return rows;
}

/** Parse a growth or profitability CSV from stock_finance_data. */
export function parseFinancialCsv(content: string, category: "growth" | "profitability"): FinancialRow[] {
  const lines = content
    .replace(/\r\n/g, "\n")
    .split("\n")
    .filter((l) => l.trim());
  if (lines.length < 2) return [];
  const headers = lines[0].split(",").map((h) => h.trim());
  const tickerIdx = headers.indexOf("thscode");
  const timeIdx = headers.indexOf("time");

  const colMap: Record<string, string> = {
    growth: "ths_np_atsopc_yoy_stock",
    profitability: "ths_eps_basic_stock",
  };
  const valueIdx = headers.indexOf(colMap[category]);
  if (valueIdx < 0) return [];

  const rows: FinancialRow[] = [];
  for (let i = 1; i < lines.length; i++) {
    const cols = lines[i].split(",");
    const ticker = cols[tickerIdx]?.trim();
    const reportDate = cols[timeIdx]?.trim();
    if (!ticker) continue;
    const value = parseNumber(cols[valueIdx]);
    const base: FinancialRow = { ticker, reportDate };
    if (category === "growth") base.profitYoy = value;
    else base.eps = value;
    rows.push(base);
  }
  return rows;
}

/** Report disclosure lag used to avoid look-ahead bias. */
function effectiveDateForReport(reportDate: string): string {
  if (reportDate.length !== 8) return reportDate;
  const year = Number(reportDate.slice(0, 4));
  const month = Number(reportDate.slice(4, 6));
  const day = Number(reportDate.slice(6, 8));
  const d = new Date(year, month - 1, day);
  // Approximate regulatory disclosure deadlines:
  // Annual (1231) -> end of April; H1 (0630) -> end of August;
  // Q1 (0331) -> end of April; Q3 (0930) -> end of October.
  if (month === 12) d.setUTCDate(d.getUTCDate() + 120);
  else if (month === 6) d.setUTCDate(d.getUTCDate() + 62);
  else d.setUTCDate(d.getUTCDate() + 30);
  return d.toISOString().slice(0, 10).replaceAll("-", "");
}

/** Merge growth and profitability rows into point-in-time fundamentals. */
export function buildFundamentals(
  growthRows: FinancialRow[],
  profitRows: FinancialRow[],
  priceMap: Map<string, PriceRow[]>,
): Map<string, FundamentalSnapshot[]> {
  const bySymbol = new Map<string, FundamentalSnapshot[]>();

  // Index profit rows by ticker+reportDate
  const profitByKey = new Map<string, FinancialRow>();
  for (const r of profitRows) {
    if (r.eps == null) continue;
    profitByKey.set(`${r.ticker}|${r.reportDate}`, r);
  }

  for (const g of growthRows) {
    if (g.profitYoy == null) continue;
    const p = profitByKey.get(`${g.ticker}|${g.reportDate}`);
    if (!p || p.eps == null || p.eps <= 0) continue;

    const ticker = g.ticker;
    const prices = priceMap.get(ticker);
    const effective = effectiveDateForReport(g.reportDate);

    // Approximate PE using the close on the effective date (or next available bar).
    let pe_ttm: number | null = null;
    if (prices && prices.length > 0) {
      const row = prices.find((r) => r.date.replaceAll("-", "") >= effective);
      if (row) {
        pe_ttm = row.close / p.eps;
        if (!Number.isFinite(pe_ttm) || pe_ttm < 0) pe_ttm = null;
      }
    }

    const sym = toProjectSymbol(ticker);
    if (!bySymbol.has(sym)) bySymbol.set(sym, []);
    bySymbol.get(sym)!.push({
      pe_ttm,
      profit_yoy: g.profitYoy,
      revenue_yoy: g.revenueYoy,
      effective_date: effective,
    });
  }

  // Sort each symbol's fundamentals by effective_date ascending.
  for (const [, arr] of bySymbol) {
    arr.sort((a, b) => (a.effective_date! < b.effective_date! ? -1 : 1));
  }

  return bySymbol;
}

/** Load all price CSVs in a directory and group by project symbol. */
export function loadPriceMap(cacheDir: string): Map<string, PriceRow[]> {
  const dir = path.join(cacheDir, "prices");
  const map = new Map<string, PriceRow[]>();
  if (!fs.existsSync(dir)) return map;
  for (const file of fs.readdirSync(dir)) {
    if (!file.endsWith(".csv")) continue;
    const content = fs.readFileSync(path.join(dir, file), "utf-8");
    for (const row of parsePriceCsv(content)) {
      const sym = toProjectSymbol(row.ticker);
      if (!map.has(sym)) map.set(sym, []);
      map.get(sym)!.push(row);
    }
  }
  for (const [sym, rows] of map) {
    rows.sort((a, b) => (a.date < b.date ? -1 : 1));
    map.set(sym, rows);
  }
  return map;
}

/** Load all financial CSVs in a directory. */
export function loadFinancialRows(cacheDir: string): {
  growth: FinancialRow[];
  profitability: FinancialRow[];
} {
  const dir = path.join(cacheDir, "financials");
  const growth: FinancialRow[] = [];
  const profitability: FinancialRow[] = [];
  if (!fs.existsSync(dir)) return { growth, profitability };
  for (const file of fs.readdirSync(dir)) {
    if (!file.endsWith(".csv")) continue;
    const content = fs.readFileSync(path.join(dir, file), "utf-8");
    if (file.includes("growth")) {
      growth.push(...parseFinancialCsv(content, "growth"));
    } else if (file.includes("profit")) {
      profitability.push(...parseFinancialCsv(content, "profitability"));
    }
  }
  return { growth, profitability };
}

/** Build SymbolSeries list from the local pyserver/Tushare sidecar. */
export async function buildSymbolSeriesFromPyserver(
  entries: UniverseEntry[],
  options: PyserverDashboardBuildOptions,
): Promise<DashboardSeriesBuildResult> {
  const concurrency = positiveInteger(options.concurrency, 6);
  const minBars = positiveInteger(options.minBars, 30);
  const klineStart = compactDate(addDays(options.startDate, -120));
  const fundamentalsStart = compactDate(addDays(options.startDate, -550));
  const end = compactDate(options.endDate);
  const benchmarkSymbol = options.benchmarkSymbol ?? "sh000300";

  const stats: PyserverDashboardBuildStats = {
    total: entries.length,
    loaded: 0,
    skipped: 0,
    klineFailed: 0,
    fundamentalsFailed: 0,
    factorsFailed: 0,
    benchmarkFailed: false,
  };

  let done = 0;
  options.onProgress?.({ done, total: entries.length });
  const loaded = await mapPool(entries, concurrency, async (entry): Promise<SymbolSeries | null> => {
    let why = "";
    const [klineResult, fundamentalResult, factorResult] = await Promise.allSettled([
      fetchKlines(entry.symbol, klineStart, end),
      fetchHistoricalFundamentals(entry.symbol, fundamentalsStart, end),
      fetchHistoricalSignalFactors(entry.symbol, fundamentalsStart, end),
    ]);

    let klines: Kline[] | null = null;
    if (klineResult.status === "fulfilled") {
      klines = klineResult.value;
    } else {
      stats.klineFailed++;
      why = klineResult.reason instanceof Error
        ? klineResult.reason.message
        : String(klineResult.reason);
    }

    const fundamentals = fundamentalResult.status === "fulfilled"
      ? fundamentalResult.value
      : [];
    if (fundamentalResult.status === "rejected") {
      stats.fundamentalsFailed++;
    }

    const factors = factorResult.status === "fulfilled" ? factorResult.value : [];
    if (factorResult.status === "rejected") {
      stats.factorsFailed++;
    }

    done++;
    options.onProgress?.({ done, total: entries.length });

    if (!klines || klines.length < minBars) {
      stats.skipped++;
      const reason = why || `only ${klines?.length ?? 0} bars`;
      options.onLog?.(`skip ${entry.symbol} ${entry.name}: ${reason.slice(0, 160)}`);
      return null;
    }

    stats.loaded++;
    return {
      entry,
      klines,
      fundamentals: mergePointInTimeSnapshots(fundamentals, factors),
    };
  });

  let benchmark: PriceRow[] = [];
  try {
    const rows = await fetchKlines(benchmarkSymbol, klineStart, end);
    benchmark = rows.map((row) => klineToPriceRow(benchmarkSymbol, row));
  } catch (error) {
    stats.benchmarkFailed = true;
    options.onLog?.(
      `benchmark ${benchmarkSymbol} unavailable: ${
        error instanceof Error ? error.message : String(error)
      }`,
    );
  }

  return {
    series: loaded.filter((item): item is SymbolSeries => item !== null),
    benchmark,
    stats,
  };
}

/** Build SymbolSeries list ready for runBacktest. */
export function buildSymbolSeries(
  entries: UniverseEntry[],
  cacheDir: string,
): { series: SymbolSeries[]; benchmark: PriceRow[] } {
  const priceMap = loadPriceMap(cacheDir);
  const { growth, profitability } = loadFinancialRows(cacheDir);
  const fundamentals = buildFundamentals(growth, profitability, priceMap);

  const series: SymbolSeries[] = [];
  for (const entry of entries) {
    const rows = priceMap.get(entry.symbol);
    if (!rows || rows.length < 30) continue;
    const klines: Kline[] = rows.map((r) => ({
      date: r.date,
      open: r.open,
      high: r.high,
      low: r.low,
      close: r.close,
      volume: r.volume,
    }));
    series.push({
      entry,
      klines,
      fundamentals: fundamentals.get(entry.symbol),
    });
  }

  const benchmark = priceMap.get("000300") ?? [];
  return { series, benchmark };
}
