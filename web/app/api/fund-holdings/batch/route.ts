import { NextRequest, NextResponse } from "next/server";
import { fetchFundHoldings } from "@/lib/pyserver";

export const runtime = "nodejs";

export async function POST(req: NextRequest) {
  const body = (await req.json().catch(() => ({}))) as {
    symbols?: unknown;
    limit?: unknown;
  };
  const symbols = Array.isArray(body.symbols)
    ? [...new Set(body.symbols.filter((s): s is string => typeof s === "string" && s.trim().length > 0).map((s) => s.trim()))]
    : [];
  if (symbols.length === 0) return NextResponse.json({ error: "symbols required" }, { status: 400 });

  const rawLimit = typeof body.limit === "number" ? body.limit : 5;
  const limit = Math.max(0, Math.min(20, Math.floor(rawLimit)));

  try {
    return NextResponse.json(await fetchFundHoldings(symbols, limit));
  } catch {
    return NextResponse.json([]);
  }
}
