import { describe, expect, it } from "vitest";
import {
  classifyOrderRole,
  computeEvKelly,
  defaultLimitPrice,
  parseFeeSchedule,
  recheckOrderDepth,
  simulateBookFill,
  verifyEip712Order,
} from "./quant";

describe("Polyboard v2 quant & order-ticket safety guards", () => {
  it("never coerces null/empty feeSchedule fields to 0 (PB-019)", () => {
    expect(parseFeeSchedule(null).fee_known).toBe(false);
    expect(parseFeeSchedule({ feesEnabled: true, feeSchedule: null }).fee_known).toBe(false);
    expect(parseFeeSchedule({ feesEnabled: true, feeSchedule: { rate: null, exponent: 1 } }).fee_known).toBe(false);
    expect(parseFeeSchedule({ feesEnabled: true, feeSchedule: { rate: "", exponent: 1 } }).fee_known).toBe(false);
    expect(parseFeeSchedule({ feesEnabled: false, feeSchedule: null }).fee_known).toBe(true);
    expect(parseFeeSchedule({ feesEnabled: true, feeSchedule: { rate: 0.02, exponent: 1 } }).rate).toBe(0.02);
  });

  it("defaults Limit orders to passive MAKER side (PB-023)", () => {
    expect(defaultLimitPrice("BUY", 0.48, 0.52)).toEqual({ price: 0.48, role: "MAKER" });
    expect(defaultLimitPrice("SELL", 0.48, 0.52)).toEqual({ price: 0.52, role: "MAKER" });
    expect(classifyOrderRole("BUY", 0.52, 0.48, 0.52)).toBe("TAKER");
    expect(classifyOrderRole("BUY", 0.49, 0.48, 0.52)).toBe("MAKER");
    expect(classifyOrderRole("SELL", 0.48, 0.48, 0.52)).toBe("TAKER");
    expect(classifyOrderRole("SELL", 0.51, 0.48, 0.52)).toBe("MAKER");
  });

  it("simulates L2 VWAP fill and rejects insufficient depth (PB-022)", () => {
    const asks = [
      { price: 0.5, size: 100 },
      { price: 0.58, size: 100 },
    ];
    const fee = { fee_known: true, fees_enabled: false, rate: 0, exponent: 0 };
    const sim = simulateBookFill(asks, "BUY", 79, fee);
    expect(sim.levelsConsumed).toBe(2);
    expect(sim.shares).toBeCloseTo(150, 1);
    expect(sim.slippageBps).toBeGreaterThan(400);

    const tooBig = recheckOrderDepth(asks, "BUY", 500, 1000, fee);
    expect(tooBig.ok).toBe(false);
    expect(tooBig.reason).toContain("Insufficient book depth");

    const tooMuchSlip = recheckOrderDepth(asks, "BUY", 79, 200, fee);
    expect(tooMuchSlip.ok).toBe(false);
    expect(tooMuchSlip.reason).toContain("Slippage");
  });

  it("checks taker, expiration, feeRateBps, and nonce in EIP-712 guard (PB-020)", () => {
    const base = {
      tokenId: "123",
      makerAmount: 100n,
      takerAmount: 200n,
      side: "BUY" as const,
      taker: "0x0000000000000000000000000000000000000000",
      expiration: 1800000000,
      feeRateBps: 200,
      nonce: 7n,
    };
    const expected = {
      tokenId: "123",
      side: "BUY" as const,
      expectedTaker: "0x0000000000000000000000000000000000000000",
      minExpiration: 1799999000,
      maxExpiration: 1800001000,
      expectedFeeRateBps: 200,
      expectedNonce: 7n,
    };
    expect(verifyEip712Order(base, expected).ok).toBe(true);

    const bad = verifyEip712Order(
      { ...base, taker: "0xdead000000000000000000000000000000000000", feeRateBps: 999, nonce: 8n, expiration: 999 },
      expected,
    );
    expect(bad.ok).toBe(false);
    expect(bad.errors.length).toBe(4);
  });

  it("computes fee-adjusted EV and capped fractional Kelly", () => {
    const k = computeEvKelly(0.65, 0.5, 0.01, "BUY", 1000, 0.06, 10);
    expect(k).not.toBeNull();
    expect(k!.edgePp).toBeCloseTo(14, 1);
    expect(k!.maxEventRemainingUsdc).toBeCloseTo(50, 2);
    expect(k!.cappedRecommendedUsdc).toBeCloseTo(50, 2);
  });
});
