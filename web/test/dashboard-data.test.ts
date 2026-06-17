import { test } from "node:test";
import assert from "node:assert/strict";

import {
  buildSymbolSeriesFromPyserver,
  mergePointInTimeSnapshots,
} from "../lib/dashboardData";

function makeKlines(start: string, count: number) {
  const d = new Date(`${start}T00:00:00Z`);
  return Array.from({ length: count }, (_, i) => {
    const date = d.toISOString().slice(0, 10);
    d.setUTCDate(d.getUTCDate() + 1);
    const close = 10 + i;
    return {
      date,
      open: close - 0.1,
      high: close + 0.2,
      low: close - 0.2,
      close,
      volume: 1000 + i,
    };
  });
}

test("mergePointInTimeSnapshots combines fundamentals and signal factors by effective date", () => {
  const merged = mergePointInTimeSnapshots(
    [
      {
        symbol: "300476",
        effective_date: "2025-04-20",
        report_date: "2025-03-31",
        pe_ttm: 25,
        profit_yoy: 30,
      },
    ],
    [
      {
        symbol: "300476",
        effective_date: "2025-01-03",
        moneyflow_main_pct_5d: 1.2,
      },
    ],
  );

  assert.equal(merged?.length, 2);
  assert.equal(merged?.[0].effective_date, "2025-01-03");
  assert.equal(merged?.[1].effective_date, "2025-04-20");
  assert.equal(merged?.[0].moneyflow_main_pct_5d, 1.2);
  assert.equal(merged?.[1].profit_yoy, 30);
});

test("buildSymbolSeriesFromPyserver loads prices fundamentals factors and benchmark", async () => {
  const calls: URL[] = [];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async (input: string | URL | Request) => {
    const url = new URL(String(input));
    calls.push(url);
    const symbol = url.searchParams.get("symbol");

    if (url.pathname === "/klines") {
      const rows = symbol === "MISS" ? [] : makeKlines("2025-01-01", 35);
      return new Response(JSON.stringify(rows), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    }

    if (url.pathname === "/fundamentals/history") {
      return new Response(JSON.stringify([
        {
          symbol,
          effective_date: "2025-02-01",
          report_date: "2024-12-31",
          pe_ttm: 20,
          profit_yoy: 25,
        },
      ]), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    }

    if (url.pathname === "/factors/history") {
      return new Response(JSON.stringify([
        {
          symbol,
          effective_date: "2025-02-03",
          moneyflow_main_pct_5d: 0.8,
          research_revision_pct: 6,
        },
      ]), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    }

    return new Response("not found", { status: 404 });
  }) as typeof fetch;

  try {
    const logs: string[] = [];
    const result = await buildSymbolSeriesFromPyserver(
      [
        { symbol: "300476", name: "A", theme: "T" },
        { symbol: "MISS", name: "Missing", theme: "T" },
      ],
      {
        startDate: "2025-01-01",
        endDate: "2025-03-31",
        benchmarkSymbol: "sh000300",
        concurrency: 2,
        onLog: (message) => logs.push(message),
      },
    );

    assert.equal(result.series.length, 1);
    assert.equal(result.series[0].entry.symbol, "300476");
    assert.equal(result.series[0].klines.length, 35);
    assert.equal(result.series[0].fundamentals?.length, 2);
    assert.equal(result.series[0].fundamentals?.[1].research_revision_pct, 6);
    assert.equal(result.benchmark.length, 35);
    assert.equal(result.benchmark[0].ticker, "000300.SH");
    assert.equal(result.stats.loaded, 1);
    assert.equal(result.stats.skipped, 1);
    assert.ok(logs.some((message) => message.includes("skip MISS")));

    const klineCall = calls.find(
      (url) => url.pathname === "/klines" && url.searchParams.get("symbol") === "300476",
    );
    assert.equal(klineCall?.searchParams.get("end"), "20250331");
    assert.equal(klineCall?.searchParams.get("adjust"), "qfq");
    assert.ok(
      calls.some(
        (url) =>
          url.pathname === "/fundamentals/history" &&
          url.searchParams.get("symbol") === "300476",
      ),
    );
    assert.ok(
      calls.some(
        (url) =>
          url.pathname === "/factors/history" &&
          url.searchParams.get("symbol") === "300476",
      ),
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});
