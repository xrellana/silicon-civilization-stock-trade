import { loadEntries } from "@/lib/universe";
import { fetchKlines, fetchFundamental, fetchSpot } from "@/lib/pyserver";
import { scoreSymbols, type SymbolSnapshot } from "@/lib/deepseek";
import { mapPool } from "@/lib/concurrent";
import Link from "next/link";

export const dynamic = "force-dynamic";

const LOAD_CONCURRENCY = Number(process.env.SIGNALS_LOAD_CONCURRENCY ?? 6);

type LiveSnapshot = SymbolSnapshot & { spotPrice?: number };

function calcPeg(pe?: number | null, profitYoyPct?: number | null) {
  if (pe == null || profitYoyPct == null || pe <= 0 || profitYoyPct <= 0) {
    return null;
  }
  return pe / profitYoyPct;
}

function fmtPct(value?: number | null, digits = 1) {
  return value == null ? "—" : `${value.toFixed(digits)}%`;
}

async function loadSignals() {
  const universe = loadEntries();
  const start = (() => {
    const d = new Date();
    d.setDate(d.getDate() - 90);
    return d.toISOString().slice(0, 10).replaceAll("-", "");
  })();

  const snapshots: LiveSnapshot[] = await mapPool(
    universe,
    LOAD_CONCURRENCY,
    async (e) => {
      const [klines, fund, spot] = await Promise.all([
        fetchKlines(e.symbol, start).catch(() => []),
        fetchFundamental(e.symbol).catch(() => undefined),
        fetchSpot(e.symbol).catch(() => undefined),
      ]);
      return {
        symbol: e.symbol,
        name: e.name,
        theme: e.theme,
        spotPrice: spot?.price,
        closes: klines.map((k) => k.close),
        fundamental: fund
          ? {
              pe_ttm: fund.pe_ttm,
              pb: fund.pb,
              market_cap: fund.market_cap,
              revenue_yoy: fund.revenue_yoy,
              profit_yoy: fund.profit_yoy,
              q_revenue_yoy: fund.q_revenue_yoy,
              q_profit_yoy: fund.q_profit_yoy,
              roe: fund.roe,
              gross_margin: fund.gross_margin,
              net_margin: fund.net_margin,
              ocf_to_profit: fund.ocf_to_profit,
              moneyflow_main_pct_5d: fund.moneyflow_main_pct_5d,
              moneyflow_main_pct_20d: fund.moneyflow_main_pct_20d,
              moneyflow_large_net_vol_5d: fund.moneyflow_large_net_vol_5d,
              moneyflow_retail_net_vol_5d: fund.moneyflow_retail_net_vol_5d,
              research_report_count: fund.research_report_count,
              research_buy_ratio: fund.research_buy_ratio,
              research_eps_median: fund.research_eps_median,
              research_target_median: fund.research_target_median,
              research_revision_pct: fund.research_revision_pct,
              research_upside_pct: fund.research_upside_pct,
            }
          : undefined,
      };
    },
  );

  const usable = snapshots.filter((s) => s.closes.length >= 10);
  const signals = await scoreSymbols(usable);
  const byId = new Map(signals.map((s) => [s.symbol, s]));

  return universe.map((e) => ({
    entry: e,
    snapshot: snapshots.find((s) => s.symbol === e.symbol),
    signal: byId.get(e.symbol),
  }));
}

export default async function SignalsPage() {
  let rows: Awaited<ReturnType<typeof loadSignals>> = [];
  let error: string | null = null;
  try {
    rows = await loadSignals();
  } catch (e) {
    error = e instanceof Error ? e.message : String(e);
  }

  return (
    <div className="container">
      <Link href="/" className="back-link">返回股票池</Link>
      <header className="page-header compact">
        <div>
          <div className="eyebrow">Live scoring</div>
          <h1>实时信号</h1>
          <p>以 PEG 和利润增速/估值匹配为主，短期价格指标降权，生成 5-20 个交易日动作建议。</p>
        </div>
      </header>
      {error && (
        <div className="card" style={{ borderColor: "var(--danger)" }}>
          <strong>加载失败：</strong> {error}
          <p style={{ color: "var(--muted)" }}>
            请确认 pyserver 运行在 <code>{process.env.PYSERVER_URL ?? "http://localhost:8001"}</code>，
            且 <code>DEEPSEEK_API_KEY</code> 已配置。
          </p>
        </div>
      )}
      {!error && (
        <div className="theme-panel">
          <div className="theme-title">
            <strong>信号列表</strong>
            <span>{rows.filter((r) => r.signal?.action === "buy").length} 买入 · {rows.filter((r) => r.signal?.action === "sell").length} 卖出</span>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>代码</th>
                  <th>名称</th>
                  <th>主题</th>
                  <th>动作</th>
                  <th className="num">现价</th>
                  <th className="num">置信度</th>
                  <th className="num">仓位</th>
                  <th className="num">PE(TTM)</th>
                  <th className="num">利润同比</th>
                  <th className="num">PEG</th>
                  <th className="num">主力5日</th>
                  <th className="num">EPS修正</th>
                  <th>理由</th>
                </tr>
              </thead>
              <tbody>
                {rows.map(({ entry, signal, snapshot }) => (
                  <tr key={entry.symbol}>
                    <td className="mono">{entry.symbol}</td>
                    <td>{entry.name}</td>
                    <td>{entry.theme}</td>
                    <td>
                      {signal ? (
                        <span className={`badge ${signal.action}`}>{signal.action}</span>
                      ) : (
                        <span className="badge">n/a</span>
                      )}
                    </td>
                    <td className="num">{snapshot?.spotPrice?.toFixed(2) ?? snapshot?.closes.at(-1)?.toFixed(2) ?? "—"}</td>
                    <td className="num">{signal ? (signal.confidence * 100).toFixed(0) + "%" : "—"}</td>
                    <td className="num">{signal ? (signal.size * 100).toFixed(0) + "%" : "—"}</td>
                    <td className="num">{snapshot?.fundamental?.pe_ttm?.toFixed(1) ?? "—"}</td>
                    <td className="num">{fmtPct(snapshot?.fundamental?.profit_yoy)}</td>
                    <td className="num">{calcPeg(snapshot?.fundamental?.pe_ttm, snapshot?.fundamental?.profit_yoy)?.toFixed(2) ?? "—"}</td>
                    <td className="num">{fmtPct(snapshot?.fundamental?.moneyflow_main_pct_5d, 2)}</td>
                    <td className="num">{fmtPct(snapshot?.fundamental?.research_revision_pct)}</td>
                    <td className="muted signal-reason">{signal?.rationale ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
