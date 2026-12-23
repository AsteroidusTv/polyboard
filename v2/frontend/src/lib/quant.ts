import type { BookLevel, FeeInfo } from "./api";

export interface SimFillResult {
  side: "BUY" | "SELL";
  shares: number;
  grossUsdc: number;
  feesUsdc: number;
  netUsdc: number;
  bestPrice: number | null;
  vwapPrice: number | null;
  worstPrice: number | null;
  slippageBps: number | null;
  unfilled: number;
  levelsConsumed: number;
  feeKnown: boolean;
}

export interface EvKellyResult {
  impliedProb: number;
  effectiveCost: number;
  breakEvenProb: number;
  edgePp: number;
  evPerDollar: number;
  evRoiPct: number;
  fullKellyFrac: number;
  fullKellyUsdc: number;
  halfKellyUsdc: number;
  quarterKellyUsdc: number;
  maxEventRemainingUsdc: number;
  cappedRecommendedUsdc: number;
}

export interface Eip712OrderPayload {
  tokenId: string;
  makerAmount: bigint;
  takerAmount: bigint;
  side: "BUY" | "SELL";
  taker: string;
  expiration: number;
  feeRateBps: number;
  nonce: bigint;
}

export interface OrderIntentExpectation {
  tokenId: string;
  side: "BUY" | "SELL";
  expectedTaker: string;
  minExpiration: number;
  maxExpiration: number;
  expectedFeeRateBps: number;
  expectedNonce: bigint;
  maxPrice?: number;
}

const ZERO_ADDRESS = "0x0000000000000000000000000000000000000000";
const UNCERTAIN_STORAGE_KEY = "polyboard_v2_uncertain_orders";

/**
 * Strictly validate Polymarket feeSchedule.
 * Fixes v1 PB-019: null/empty/boolean/invalid values return fee_known=false (never coerce to 0).
 */
export function parseFeeSchedule(trading: {
  feesEnabled?: boolean | null;
  feeSchedule?: { rate?: unknown; exponent?: unknown } | null;
} | null | undefined): FeeInfo {
  if (!trading || typeof trading !== "object") {
    return { fee_known: false, fees_enabled: null, rate: null, exponent: null };
  }
  if (trading.feesEnabled === false) {
    return { fee_known: true, fees_enabled: false, rate: 0, exponent: 0 };
  }
  const s = trading.feeSchedule;
  if (!s || typeof s !== "object") {
    return { fee_known: false, fees_enabled: trading.feesEnabled ?? null, rate: null, exponent: null };
  }
  const invalidRaw = (v: unknown) => v === null || v === undefined || v === "" || typeof v === "boolean";
  if (invalidRaw(s.rate) || invalidRaw(s.exponent)) {
    return { fee_known: false, fees_enabled: trading.feesEnabled ?? null, rate: null, exponent: null };
  }
  const rate = Number(s.rate);
  const exponent = Number(s.exponent);
  if (!Number.isFinite(rate) || rate < 0 || rate > 1 || !Number.isFinite(exponent) || exponent < 0) {
    return { fee_known: false, fees_enabled: trading.feesEnabled ?? null, rate: null, exponent: null };
  }
  return {
    fee_known: true,
    fees_enabled: trading.feesEnabled ?? true,
    rate,
    exponent,
  };
}

export function feePerShare(price: number, fee: FeeInfo): number {
  if (!fee.fee_known || fee.fees_enabled === false || fee.rate == null || fee.exponent == null) return 0;
  const p = Math.max(0, Math.min(1, price));
  return fee.rate * (p * (1 - p)) ** fee.exponent;
}

/**
 * Default Limit order price to the PASSIVE resting maker side.
 * Fixes v1 PB-023: never silently pre-fill Limit Buy at the crossing Ask (taker).
 */
export function defaultLimitPrice(
  side: "BUY" | "SELL",
  bestBid: number | null,
  bestAsk: number | null,
): { price: number | null; role: "MAKER" | "UNKNOWN" } {
  if (side === "BUY") {
    if (bestBid != null && bestBid > 0 && bestBid < 1) return { price: bestBid, role: "MAKER" };
    return { price: null, role: "UNKNOWN" };
  }
  if (bestAsk != null && bestAsk > 0 && bestAsk < 1) return { price: bestAsk, role: "MAKER" };
  return { price: null, role: "UNKNOWN" };
}

export function classifyOrderRole(
  side: "BUY" | "SELL",
  limitPrice: number,
  bestBid: number | null,
  bestAsk: number | null,
): "MAKER" | "TAKER" {
  if (side === "BUY" && bestAsk != null && limitPrice >= bestAsk) return "TAKER";
  if (side === "SELL" && bestBid != null && limitPrice <= bestBid) return "TAKER";
  return "MAKER";
}

export function simulateBookFill(
  levels: BookLevel[],
  side: "BUY" | "SELL",
  amount: number,
  fee: FeeInfo,
): SimFillResult {
  const ordered = [...levels].sort((a, b) => (side === "SELL" ? b.price - a.price : a.price - b.price));
  const bestPrice = ordered.length > 0 ? ordered[0].price : null;
  let remaining = Math.max(0, amount);
  let shares = 0;
  let gross = 0;
  let fees = 0;
  let worstPrice: number | null = null;
  let levelsConsumed = 0;

  for (const lvl of ordered) {
    if (remaining <= 1e-9) break;
    if (lvl.price <= 0 || lvl.price > 1 || lvl.size <= 0) continue;
    const fps = fee.fee_known ? feePerShare(lvl.price, fee) : 0;
    let filled = 0;
    let cost = 0;
    let feeUsdc = 0;
    if (side === "BUY") {
      const eff = lvl.price + fps;
      filled = Math.min(lvl.size, remaining / eff);
      cost = filled * lvl.price;
      feeUsdc = filled * fps;
      remaining -= cost + feeUsdc;
    } else {
      filled = Math.min(lvl.size, remaining);
      cost = filled * lvl.price;
      feeUsdc = filled * fps;
      remaining -= filled;
    }
    if (filled <= 0) continue;
    shares += filled;
    gross += cost;
    fees += feeUsdc;
    worstPrice = lvl.price;
    levelsConsumed += 1;
  }

  const vwapPrice = shares > 0 ? gross / shares : null;
  let slippageBps: number | null = null;
  if (vwapPrice != null && bestPrice != null && bestPrice > 0) {
    slippageBps =
      side === "BUY"
        ? ((vwapPrice - bestPrice) / bestPrice) * 10_000
        : ((bestPrice - vwapPrice) / bestPrice) * 10_000;
  }

  return {
    side,
    shares,
    grossUsdc: gross,
    feesUsdc: fees,
    netUsdc: side === "BUY" ? gross + fees : Math.max(0, gross - fees),
    bestPrice,
    vwapPrice,
    worstPrice,
    slippageBps: slippageBps != null ? Math.round(slippageBps * 10) / 10 : null,
    unfilled: Math.max(0, remaining),
    levelsConsumed,
    feeKnown: fee.fee_known,
  };
}

/**
 * Full-depth order recheck before signing.
 * Fixes v1 PB-022: refuses orders when total depth within bound cannot satisfy requested amount.
 */
export function recheckOrderDepth(
  levels: BookLevel[],
  side: "BUY" | "SELL",
  amount: number,
  maxSlippageBps: number,
  fee: FeeInfo,
): { ok: boolean; reason: string | null; sim: SimFillResult } {
  const sim = simulateBookFill(levels, side, amount, fee);
  if (sim.shares <= 0) {
    return { ok: false, reason: "No executable liquidity available on this side.", sim };
  }
  const tolerance = side === "BUY" ? Math.max(0.01, amount * 0.005) : Math.max(0.01, amount * 0.005);
  if (sim.unfilled > tolerance) {
    return { ok: false, reason: `Insufficient book depth (${sim.unfilled.toFixed(2)} unfilled).`, sim };
  }
  if (sim.slippageBps != null && sim.slippageBps > maxSlippageBps) {
    return { ok: false, reason: `Slippage ${sim.slippageBps.toFixed(0)} bps exceeds limit ${maxSlippageBps} bps.`, sim };
  }
  return { ok: true, reason: null, sim };
}

/**
 * Pre-sign EIP-712 safety check.
 * Fixes v1 PB-020: verifies tokenId, side, taker, expiration, feeRateBps, and nonce.
 */
export function verifyEip712Order(
  order: Eip712OrderPayload,
  expected: OrderIntentExpectation,
): { ok: boolean; errors: string[] } {
  const errors: string[] = [];
  if (order.tokenId !== expected.tokenId) errors.push("tokenId mismatch");
  if (order.side !== expected.side) errors.push("side mismatch");
  if (order.taker.toLowerCase() !== (expected.expectedTaker || ZERO_ADDRESS).toLowerCase()) {
    errors.push("taker mismatch");
  }
  if (order.expiration < expected.minExpiration || order.expiration > expected.maxExpiration) {
    errors.push("expiration outside allowed window");
  }
  if (order.feeRateBps !== expected.expectedFeeRateBps) {
    errors.push(`feeRateBps mismatch (got ${order.feeRateBps}, expected ${expected.expectedFeeRateBps})`);
  }
  if (order.nonce !== expected.expectedNonce) {
    errors.push("nonce mismatch");
  }
  if (order.makerAmount <= 0n || order.takerAmount <= 0n) {
    errors.push("amounts must be positive");
  }
  return { ok: errors.length === 0, errors };
}

export function computeEvKelly(
  fairProb: number,
  execPrice: number,
  feePerShareUsdc: number,
  side: "BUY" | "SELL",
  bankroll: number,
  maxEventPct: number,
  existingEventExposure: number,
): EvKellyResult | null {
  if (!(fairProb > 0 && fairProb < 1 && execPrice > 0 && execPrice < 1)) return null;
  const pWin = side === "SELL" ? 1 - fairProb : fairProb;
  const effCost = Math.min(0.999999, (side === "SELL" ? 1 - execPrice : execPrice) + Math.max(0, feePerShareUsdc));
  const edgePp = (pWin - effCost) * 100;
  const evPerShare = pWin - effCost;
  const evRoiPct = (evPerShare / effCost) * 100;
  const b = (1 - effCost) / effCost;
  const q = 1 - pWin;
  const rawKelly = b > 0 ? (b * pWin - q) / b : 0;
  const fullKellyFrac = Math.max(0, Math.min(1, rawKelly));
  const fullUsdc = Math.max(0, bankroll) * fullKellyFrac;
  const halfUsdc = fullUsdc * 0.5;
  const quarterUsdc = fullUsdc * 0.25;
  const maxRem = Math.max(0, Math.max(0, bankroll) * Math.max(0, Math.min(1, maxEventPct)) - Math.max(0, existingEventExposure));
  return {
    impliedProb: execPrice,
    effectiveCost: effCost,
    breakEvenProb: effCost,
    edgePp,
    evPerDollar: evPerShare / effCost,
    evRoiPct,
    fullKellyFrac,
    fullKellyUsdc: fullUsdc,
    halfKellyUsdc: halfUsdc,
    quarterKellyUsdc: quarterUsdc,
    maxEventRemainingUsdc: maxRem,
    cappedRecommendedUsdc: Math.min(quarterUsdc, maxRem),
  };
}

/**
 * Persist uncertain/in-flight orders in sessionStorage so reload/disconnect never wipes the safety lock.
 * Fixes v1 PB-024.
 */
export function loadUncertainOrders(): string[] {
  try {
    const raw = sessionStorage.getItem(UNCERTAIN_STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.filter((x) => typeof x === "string") : [];
  } catch {
    return [];
  }
}

export function addUncertainOrder(id: string): string[] {
  const next = Array.from(new Set([...loadUncertainOrders(), id]));
  try {
    sessionStorage.setItem(UNCERTAIN_STORAGE_KEY, JSON.stringify(next));
  } catch {
    /* ignore storage quota failure */
  }
  return next;
}

export function clearUncertainOrder(id: string): string[] {
  const next = loadUncertainOrders().filter((x) => x !== id);
  try {
    sessionStorage.setItem(UNCERTAIN_STORAGE_KEY, JSON.stringify(next));
  } catch {
    /* ignore storage quota failure */
  }
  return next;
}

export function fmtCents(p: number | null | undefined): string {
  if (p == null || !Number.isFinite(p)) return "—";
  return `${(p * 100).toFixed(1)}¢`;
}

export function fmtUsd(v: number | null | undefined, compact = false): string {
  if (v == null || !Number.isFinite(v)) return "—";
  if (compact && Math.abs(v) >= 1_000_000) return `$${(v / 1_000_000).toFixed(2)}M`;
  if (compact && Math.abs(v) >= 1_000) return `$${(v / 1_000).toFixed(1)}k`;
  return new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 2 }).format(v);
}

export function fmtSignedUsd(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  const sign = v > 0 ? "+" : "";
  return `${sign}${fmtUsd(v)}`;
}
