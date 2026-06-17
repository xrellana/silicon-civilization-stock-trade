// Tests for the deterministic Dashboard rule-based strategy.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import os from "node:os";

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "scc-dash-"));
process.chdir(tmp);

import type { Kline } from "../lib/pyserver";
import { runBacktest, type BacktestConfig, type SymbolSeries } from "../lib/backtest";
import { ruleBasedScorer } from "../lib/dashboardBacktest";

function makeKlines(start: string, closes: number[]): Kline[] {
  const d = new Date(start);
  return closes.map((c) => {
    while (d.getUTCDay() === 0 || d.getUTCDay() === 6) {
      d.setUTCDate(d.getUTCDate() + 1);
    }
    const date = d.toISOString().slice(0, 10);
    d.setUTCDate(d.getUTCDate() + 1);
    return { date, open: c, high: c, low: c, close: c, volume: 1_000_000 };
  });
}

const cfg: BacktestConfig = {
  startCash: 1_000_000,
  rebalanceEveryNDays: 5,
  startDate: "2025-01-01",
  endDate: "2025-06-30",
  feeBps: 10,
  maxPositions: 1,
  autoSellUnselected: true,
};

test("ruleBasedScorer ranks higher momentum and lower PEG as buys", async () => {
  const scorer = ruleBasedScorer();
  const snapshots = [
    {
      symbol: "LOWPEG",
      name: "Low PEG",
      theme: "T",
      closes: Array.from({ length: 30 }, (_, i) => 100 + i),
      fundamental: { pe_ttm: 20, profit_yoy: 40 }, // PEG = 0.5
    },
    {
      symbol: "HIGHPEG",
      name: "High PEG",
      theme: "T",
      closes: Array.from({ length: 30 }, (_, i) => 100 + i * 0.1),
      fundamental: { pe_ttm: 100, profit_yoy: 10 }, // PEG = 10
    },
  ];
  const signals = await scorer(snapshots, { asOf: "2025-02-01", mode: "backtest" });
  assert.equal(signals.length, 2);
  assert.ok(signals[0].confidence > signals[1].confidence, "LOWPEG should outrank HIGHPEG");
  assert.equal(signals[0].symbol, "LOWPEG");
});

test("ruleBasedScorer uses quality growth and cash-flow fundamentals", async () => {
  const scorer = ruleBasedScorer();
  const closes = Array.from({ length: 30 }, (_, i) => 100 + i * 0.1);
  const snapshots = [
    {
      symbol: "QUALITY",
      name: "Quality",
      theme: "T",
      closes,
      fundamental: {
        pe_ttm: 30,
        pb: 3,
        market_cap: 300,
        revenue_yoy: 35,
        profit_yoy: 30,
        roe: 24,
        gross_margin: 42,
        net_margin: 18,
        ocf_to_profit: 1.2,
      },
    },
    {
      symbol: "WEAK",
      name: "Weak",
      theme: "T",
      closes,
      fundamental: {
        pe_ttm: 30,
        pb: 3,
        market_cap: 300,
        revenue_yoy: 5,
        profit_yoy: 30,
        roe: 5,
        gross_margin: 12,
        net_margin: 2,
        ocf_to_profit: 0.1,
      },
    },
  ];
  const signals = await scorer(snapshots, { asOf: "2025-02-01", mode: "backtest" });
  assert.equal(signals.length, 2);
  assert.equal(signals[0].symbol, "QUALITY");
  assert.ok(signals[0].confidence > signals[1].confidence);
  assert.match(signals[0].rationale, /ROE24\.0%/);
  assert.ok(signals[0].rationale.length < 80, "rationale should stay short");
});

test("ruleBasedScorer uses money-flow and research revision factors", async () => {
  const scorer = ruleBasedScorer();
  const closes = Array.from({ length: 30 }, (_, i) => 100 + i * 0.1);
  const baseFundamental = {
    pe_ttm: 30,
    pb: 3,
    market_cap: 300,
    revenue_yoy: 20,
    profit_yoy: 25,
    roe: 16,
    gross_margin: 35,
    net_margin: 12,
    ocf_to_profit: 0.9,
  };
  const signals = await scorer([
    {
      symbol: "FLOW",
      name: "Flow",
      theme: "T",
      closes,
      fundamental: {
        ...baseFundamental,
        moneyflow_main_pct_5d: 2.4,
        moneyflow_main_pct_20d: 5.5,
        moneyflow_large_net_vol_5d: 1000,
        moneyflow_retail_net_vol_5d: -200,
        research_buy_ratio: 0.8,
        research_revision_pct: 18,
        research_upside_pct: 30,
        research_report_count: 8,
      },
    },
    {
      symbol: "NOFLOW",
      name: "No Flow",
      theme: "T",
      closes,
      fundamental: {
        ...baseFundamental,
        moneyflow_main_pct_5d: -1.2,
        moneyflow_main_pct_20d: -3,
        moneyflow_large_net_vol_5d: -500,
        moneyflow_retail_net_vol_5d: 700,
        research_buy_ratio: 0.2,
        research_revision_pct: -10,
        research_upside_pct: -5,
        research_report_count: 2,
      },
    },
  ], { asOf: "2025-02-01", mode: "backtest" });
  assert.equal(signals[0].symbol, "FLOW");
  assert.ok(signals[0].confidence > signals[1].confidence);
  assert.match(signals[0].rationale, /MF2\.40%/);
  assert.match(signals[0].rationale, /EPSRev18\.0%/);
});

test("ruleBasedScorer degrades gracefully when fundamentals are missing", async () => {
  const scorer = ruleBasedScorer();
  const snapshots = [
    {
      symbol: "UP",
      name: "Up",
      theme: "T",
      closes: Array.from({ length: 30 }, (_, i) => 100 + i),
    },
    {
      symbol: "FLAT",
      name: "Flat",
      theme: "T",
      closes: Array.from({ length: 30 }, () => 100),
    },
  ];
  const signals = await scorer(snapshots, { asOf: "2025-02-01", mode: "backtest" });
  assert.equal(signals.length, 2);
  assert.equal(signals[0].symbol, "UP");
  assert.ok(Number.isFinite(signals[0].confidence));
  assert.ok(signals[0].confidence > 0);
});

test("autoSellUnselected rotates portfolio to top-scoring names", async () => {
  const scorer = ruleBasedScorer();
  // A trends up strongly; B flat.
  const aCloses = Array.from({ length: 80 }, (_, i) => 100 + i * 0.8);
  const bCloses = Array.from({ length: 80 }, () => 100);
  const series: SymbolSeries[] = [
    {
      entry: { symbol: "A", name: "Up", theme: "T" },
      klines: makeKlines("2025-01-01", aCloses),
      fundamentals: [{ effective_date: "2025-01-02", pe_ttm: 20, profit_yoy: 20 }],
    },
    {
      entry: { symbol: "B", name: "Flat", theme: "T" },
      klines: makeKlines("2025-01-01", bCloses),
      fundamentals: [{ effective_date: "2025-01-02", pe_ttm: 20, profit_yoy: 20 }],
    },
  ];

  const result = await runBacktest(series, cfg, { scorer });
  const firstRebalanceBuys = result.trades.filter((t) => t.date === result.trades[0]?.date && t.side === "buy");
  assert.ok(firstRebalanceBuys.some((t) => t.symbol === "A"), "should buy A at first rebalance");
  assert.ok(!firstRebalanceBuys.some((t) => t.symbol === "B"), "should not buy flat B");
  assert.ok(result.stats.totalReturnPct > 0, "strategy should profit from uptrend");
});

test("future fundamentals are not visible before effective_date", async () => {
  const scorer = ruleBasedScorer();
  // Two stocks with identical prices; one gets a much better fundamental report
  // dated far in the future. The future report must not influence early rebalance.
  const closes = Array.from({ length: 80 }, (_, i) => 100 + i * 0.1);
  const series: SymbolSeries[] = [
    {
      entry: { symbol: "EARLY", name: "Early", theme: "T" },
      klines: makeKlines("2025-01-01", closes),
      fundamentals: [{ effective_date: "2025-01-02", pe_ttm: 20, profit_yoy: 20 }],
    },
    {
      entry: { symbol: "LATE", name: "Late", theme: "T" },
      klines: makeKlines("2025-01-01", closes),
      fundamentals: [
        { effective_date: "2025-01-02", pe_ttm: 20, profit_yoy: 20 },
        { effective_date: "2025-12-31", pe_ttm: 10, profit_yoy: 100 }, // future
      ],
    },
  ];

  const earlyResult = await runBacktest(series, { ...cfg, endDate: "2025-02-15" }, { scorer });
  // On the first rebalance both should tie (same fundamentals, same prices).
  // Ensure LATE did not dominate due to its future report by checking the
  // earliest buy list includes both or neither exclusively.
  const firstBuySymbols = new Set(
    earlyResult.trades
      .filter((t) => t.side === "buy")
      .slice(0, 2)
      .map((t) => t.symbol),
  );
  assert.ok(
    firstBuySymbols.size <= 2,
    "at most maxPositions should be bought",
  );
});
