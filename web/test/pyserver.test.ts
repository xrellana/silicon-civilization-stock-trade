import { test } from "node:test";
import assert from "node:assert/strict";

test("fetchAnalysts sends one deduped batch request", async () => {
  const calls: string[] = [];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async (input: string | URL | Request) => {
    calls.push(String(input));
    return new Response(JSON.stringify([{ symbol: "300476", current_price: 1 }]), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  }) as typeof fetch;

  try {
    const { fetchAnalysts } = await import("../lib/pyserver");
    const out = await fetchAnalysts(["300476", "300476", "", "601138"]);
    assert.deepEqual(out, [{ symbol: "300476", current_price: 1 }]);
    assert.equal(calls.length, 1);
    const url = new URL(calls[0]);
    assert.equal(url.pathname, "/analysts");
    assert.equal(url.searchParams.get("symbols"), "300476,601138");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("fetchHistoricalFundamentals calls history endpoint with date range", async () => {
  const calls: string[] = [];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async (input: string | URL | Request) => {
    calls.push(String(input));
    return new Response(JSON.stringify([
      {
        symbol: "300476",
        effective_date: "2024-04-26",
        report_date: "2023-12-31",
        pe_ttm: 35.2,
      },
    ]), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  }) as typeof fetch;

  try {
    const { fetchHistoricalFundamentals } = await import("../lib/pyserver");
    const out = await fetchHistoricalFundamentals("300476", "20240101", "20260616");
    assert.equal(out[0].effective_date, "2024-04-26");
    assert.equal(calls.length, 1);
    const url = new URL(calls[0]);
    assert.equal(url.pathname, "/fundamentals/history");
    assert.equal(url.searchParams.get("symbol"), "300476");
    assert.equal(url.searchParams.get("start"), "20240101");
    assert.equal(url.searchParams.get("end"), "20260616");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("fetchHistoricalSignalFactors calls factor history endpoint with date range", async () => {
  const calls: string[] = [];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (async (input: string | URL | Request) => {
    calls.push(String(input));
    return new Response(JSON.stringify([
      {
        symbol: "300476",
        effective_date: "2024-04-26",
        moneyflow_main_pct_5d: 1.2,
        research_revision_pct: 8.5,
      },
    ]), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  }) as typeof fetch;

  try {
    const { fetchHistoricalSignalFactors } = await import("../lib/pyserver");
    const out = await fetchHistoricalSignalFactors("300476", "20240101", "20260616");
    assert.equal(out[0].moneyflow_main_pct_5d, 1.2);
    assert.equal(calls.length, 1);
    const url = new URL(calls[0]);
    assert.equal(url.pathname, "/factors/history");
    assert.equal(url.searchParams.get("symbol"), "300476");
    assert.equal(url.searchParams.get("start"), "20240101");
    assert.equal(url.searchParams.get("end"), "20260616");
  } finally {
    globalThis.fetch = originalFetch;
  }
});
