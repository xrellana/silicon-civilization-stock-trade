// Deterministic, rule-based strategy implementation of the project's 40/30/30
// selection logic. Used by the Dashboard backtest path so results are reproducible
// and do not consume LLM tokens.
//
// Scoring weights follow the DeepSeek system prompt in lib/deepseek.ts:
//   40% fundamentals (valuation + quality + growth)
//   30% theme momentum (average 20-day return of the sub-theme)
//   30% price momentum (individual 20-day return vs 20-day MA)
//
// All inputs are point-in-time: rebalance at date D only sees closes before D
// and fundamentals whose effective_date <= D (handled in runBacktest).
import type { Signal, SymbolSnapshot } from "./deepseek";
import type { Scorer } from "./backtest";

export interface RuleBasedScorerOptions {
  /** Minimum number of historical closes required to score a symbol. */
  minCloses?: number;
  /** Lookback window for momentum calculations. */
  momentumDays?: number;
  /** Fundamental weight (0-1). */
  fundamentalWeight?: number;
  /** Theme momentum weight (0-1). */
  themeWeight?: number;
  /** Price momentum weight (0-1). */
  priceWeight?: number;
}

interface ScoredStock {
  symbol: string;
  name?: string | null;
  theme?: string;
  momentum20: number;
  maRatio: number;
  peTtm: number | null;
  pb: number | null;
  marketCap: number | null;
  peg: number | null;
  revenueYoy: number | null;
  profitYoy: number | null;
  qRevenueYoy: number | null;
  qProfitYoy: number | null;
  roe: number | null;
  grossMargin: number | null;
  netMargin: number | null;
  ocfToProfit: number | null;
  moneyflowMainPct5d: number | null;
  moneyflowMainPct20d: number | null;
  moneyflowLargeNetVol5d: number | null;
  moneyflowRetailNetVol5d: number | null;
  researchReportCount: number | null;
  researchBuyRatio: number | null;
  researchRevisionPct: number | null;
  researchUpsidePct: number | null;
}

function finiteOrNull(value: number | null | undefined): number | null {
  return value != null && Number.isFinite(value) ? value : null;
}

function positiveOrNull(value: number | null | undefined): number | null {
  const n = finiteOrNull(value);
  return n != null && n > 0 ? n : null;
}

function clamp01(value: number): number {
  return Math.max(0, Math.min(1, value));
}

function weightedAverage(values: Array<[number | null | undefined, number]>): number | null {
  let total = 0;
  let weight = 0;
  for (const [value, w] of values) {
    if (value == null || !Number.isFinite(value) || w <= 0) continue;
    total += value * w;
    weight += w;
  }
  return weight > 0 ? total / weight : null;
}

function rankScores(
  values: Array<number | null | undefined>,
  direction: "higher" | "lower" = "higher",
): Array<number | null> {
  const valid = values
    .map((value, i) => {
      const n = finiteOrNull(value);
      return n == null ? null : { value: direction === "higher" ? n : -n, i };
    })
    .filter((x): x is { value: number; i: number } => x !== null);
  if (valid.length === 0) return values.map(() => null);
  valid.sort((a, b) => a.value - b.value);

  const ranks = new Array<number | null>(values.length).fill(null);
  let start = 0;
  for (let i = 1; i <= valid.length; i++) {
    if (i === valid.length || valid[i].value !== valid[start].value) {
      const avgRank = (start + i - 1) / 2;
      const normalized = valid.length === 1 ? 0.5 : avgRank / (valid.length - 1);
      for (let j = start; j < i; j++) {
        ranks[valid[j].i] = normalized;
      }
      start = i;
    }
  }
  return ranks;
}

function marketCapSanityScore(marketCapYi: number | null): number | null {
  if (marketCapYi == null || marketCapYi <= 0) return null;
  if (marketCapYi < 30) return 0.2;
  if (marketCapYi < 80) return 0.55;
  if (marketCapYi <= 2500) return 1;
  if (marketCapYi <= 6000) return 0.75;
  return 0.55;
}

function cashFlowQualityScore(ocfToProfit: number | null): number | null {
  if (ocfToProfit == null) return null;
  return clamp01((ocfToProfit + 0.2) / 1.2);
}

function pctText(value: number | null, digits = 1): string | null {
  return value == null ? null : `${value.toFixed(digits)}%`;
}

/** Build a scorer that ranks the universe by the 40/30/30 rule. */
export function ruleBasedScorer(options: RuleBasedScorerOptions = {}): Scorer {
  const {
    minCloses = 25,
    momentumDays = 20,
    fundamentalWeight = 0.4,
    themeWeight = 0.3,
    priceWeight = 0.3,
  } = options;
  const totalWeight = fundamentalWeight + themeWeight + priceWeight;

  return async (snapshots: SymbolSnapshot[], { asOf: _asOf }): Promise<Signal[]> => {
    const scored: ScoredStock[] = [];
    for (const s of snapshots) {
      const closes = s.closes;
      if (closes.length < minCloses || closes.length <= momentumDays) continue;
      const current = closes[closes.length - 1];
      const past = closes[closes.length - 1 - momentumDays];
      if (current <= 0 || past <= 0) continue;
      const momentum20 = current / past - 1;
      const ma20 = closes.slice(-momentumDays).reduce((a, b) => a + b, 0) / momentumDays;
      const maRatio = ma20 > 0 ? current / ma20 : 1;

      const peTtm = positiveOrNull(s.fundamental?.pe_ttm);
      const profitYoy = finiteOrNull(s.fundamental?.profit_yoy);
      const profitYoyForPeg = positiveOrNull(s.fundamental?.profit_yoy);
      const peg = peTtm != null && profitYoyForPeg != null ? peTtm / profitYoyForPeg : null;

      scored.push({
        symbol: s.symbol,
        name: s.name,
        theme: s.theme,
        momentum20,
        maRatio,
        peTtm,
        pb: positiveOrNull(s.fundamental?.pb),
        marketCap: positiveOrNull(s.fundamental?.market_cap),
        peg,
        revenueYoy: finiteOrNull(s.fundamental?.revenue_yoy),
        profitYoy,
        qRevenueYoy: finiteOrNull(s.fundamental?.q_revenue_yoy),
        qProfitYoy: finiteOrNull(s.fundamental?.q_profit_yoy),
        roe: finiteOrNull(s.fundamental?.roe),
        grossMargin: finiteOrNull(s.fundamental?.gross_margin),
        netMargin: finiteOrNull(s.fundamental?.net_margin),
        ocfToProfit: finiteOrNull(s.fundamental?.ocf_to_profit),
        moneyflowMainPct5d: finiteOrNull(s.fundamental?.moneyflow_main_pct_5d),
        moneyflowMainPct20d: finiteOrNull(s.fundamental?.moneyflow_main_pct_20d),
        moneyflowLargeNetVol5d: finiteOrNull(s.fundamental?.moneyflow_large_net_vol_5d),
        moneyflowRetailNetVol5d: finiteOrNull(s.fundamental?.moneyflow_retail_net_vol_5d),
        researchReportCount: finiteOrNull(s.fundamental?.research_report_count),
        researchBuyRatio: finiteOrNull(s.fundamental?.research_buy_ratio),
        researchRevisionPct: finiteOrNull(s.fundamental?.research_revision_pct),
        researchUpsidePct: finiteOrNull(s.fundamental?.research_upside_pct),
      });
    }
    if (scored.length === 0) return [];

    // Theme-level momentum: average 20-day return of members.
    const themeSum = new Map<string, number>();
    const themeCount = new Map<string, number>();
    for (const s of scored) {
      const theme = s.theme || "unclassified";
      themeSum.set(theme, (themeSum.get(theme) ?? 0) + s.momentum20);
      themeCount.set(theme, (themeCount.get(theme) ?? 0) + 1);
    }
    const themeAvg = new Map<string, number>();
    for (const [theme, sum] of themeSum) {
      themeAvg.set(theme, sum / (themeCount.get(theme) ?? 1));
    }

    const pegScores = rankScores(scored.map((s) => s.peg), "lower");
    const peScores = rankScores(scored.map((s) => s.peTtm), "lower");
    const pbScores = rankScores(scored.map((s) => s.pb), "lower");
    const revenueScores = rankScores(scored.map((s) => s.revenueYoy), "higher");
    const profitScores = rankScores(scored.map((s) => s.profitYoy), "higher");
    const qRevenueAccelerationScores = rankScores(
      scored.map((s) =>
        s.qRevenueYoy != null && s.revenueYoy != null ? s.qRevenueYoy - s.revenueYoy : null,
      ),
      "higher",
    );
    const qProfitAccelerationScores = rankScores(
      scored.map((s) =>
        s.qProfitYoy != null && s.profitYoy != null ? s.qProfitYoy - s.profitYoy : null,
      ),
      "higher",
    );
    const roeScores = rankScores(scored.map((s) => s.roe), "higher");
    const grossMarginScores = rankScores(scored.map((s) => s.grossMargin), "higher");
    const netMarginScores = rankScores(scored.map((s) => s.netMargin), "higher");
    const momentumScores = rankScores(scored.map((s) => s.momentum20), "higher");
    const maScores = rankScores(scored.map((s) => s.maRatio), "higher");
    const themeScores = rankScores(
      scored.map((s) => themeAvg.get(s.theme || "unclassified") ?? 0),
      "higher",
    );
    const moneyflow5dScores = rankScores(scored.map((s) => s.moneyflowMainPct5d), "higher");
    const moneyflow20dScores = rankScores(scored.map((s) => s.moneyflowMainPct20d), "higher");
    const largeFlowScores = rankScores(scored.map((s) => s.moneyflowLargeNetVol5d), "higher");
    const retailFlowScores = rankScores(scored.map((s) => s.moneyflowRetailNetVol5d), "lower");
    const researchCountScores = rankScores(scored.map((s) => s.researchReportCount), "higher");
    const researchBuyScores = rankScores(scored.map((s) => s.researchBuyRatio), "higher");
    const researchRevisionScores = rankScores(scored.map((s) => s.researchRevisionPct), "higher");
    const researchUpsideScores = rankScores(scored.map((s) => s.researchUpsidePct), "higher");

    const fScores = scored.map((s, i) => {
      const valuation = weightedAverage([
        [pegScores[i], 0.5],
        [peScores[i], 0.2],
        [pbScores[i], 0.2],
        [marketCapSanityScore(s.marketCap), 0.1],
      ]);
      const quality = weightedAverage([
        [roeScores[i], 0.4],
        [grossMarginScores[i], 0.25],
        [netMarginScores[i], 0.25],
        [cashFlowQualityScore(s.ocfToProfit), 0.1],
      ]);
      const growth = weightedAverage([
        [profitScores[i], 0.45],
        [revenueScores[i], 0.35],
        [qProfitAccelerationScores[i], 0.1],
        [qRevenueAccelerationScores[i], 0.1],
      ]);
      return weightedAverage([
        [valuation, 0.4],
        [quality, 0.3],
        [growth, 0.3],
      ]) ?? 0.5;
    });
    const pScores = scored.map((_, i) =>
      weightedAverage([
        [momentumScores[i], 0.7],
        [maScores[i], 0.3],
      ]) ?? 0.5,
    );
    const moneyflowScores = scored.map((_, i) =>
      weightedAverage([
        [moneyflow5dScores[i], 0.45],
        [moneyflow20dScores[i], 0.25],
        [largeFlowScores[i], 0.2],
        [retailFlowScores[i], 0.1],
      ]),
    );
    const researchScores = scored.map((_, i) =>
      weightedAverage([
        [researchBuyScores[i], 0.35],
        [researchRevisionScores[i], 0.35],
        [researchUpsideScores[i], 0.2],
        [researchCountScores[i], 0.1],
      ]),
    );
    const tScores = scored.map((_, i) =>
      weightedAverage([
        [themeScores[i] ?? 0.5, 0.5],
        [moneyflowScores[i], 0.3],
        [researchScores[i], 0.2],
      ]) ?? 0.5,
    );

    const denominator = totalWeight > 0 ? totalWeight : 1;
    const signals: Signal[] = scored.map((s, i) => {
      const total =
        (fundamentalWeight * fScores[i] +
          themeWeight * tScores[i] +
          priceWeight * pScores[i]) /
        denominator;
      const reason = [
        `F${Math.round(fScores[i] * 100)}`,
        s.peg != null ? `PEG${s.peg.toFixed(2)}` : null,
        pctText(s.roe) ? `ROE${pctText(s.roe)}` : null,
        pctText(s.revenueYoy) ? `Rev${pctText(s.revenueYoy)}` : null,
        `Mom${pctText(s.momentum20 * 100)}`,
        `Theme${Math.round(tScores[i] * 100)}`,
        pctText(s.moneyflowMainPct5d, 2) ? `MF${pctText(s.moneyflowMainPct5d, 2)}` : null,
        pctText(s.researchRevisionPct) ? `EPSRev${pctText(s.researchRevisionPct)}` : null,
      ].filter((part): part is string => part != null);
      return {
        symbol: s.symbol,
        action: "buy",
        confidence: clamp01(total),
        size: 1,
        rationale: reason.join(" "),
      };
    });

    return signals.sort((a, b) => b.confidence - a.confidence);
  };
}
