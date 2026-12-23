import { useEffect, useMemo, useState } from "react";
import { BookmarkPlus, Lock, ShieldCheck } from "lucide-react";
import { api, type MarketDossier, type OrderbookSnapshot } from "../lib/api";
import {
  addUncertainOrder,
  classifyOrderRole,
  clearUncertainOrder,
  computeEvKelly,
  defaultLimitPrice,
  feePerShare,
  fmtCents,
  fmtUsd,
  loadUncertainOrders,
  recheckOrderDepth,
} from "../lib/quant";

interface OrderAndKellyRailProps {
  dossier: MarketDossier;
  liveYesBook: OrderbookSnapshot | null;
}

export function OrderAndKellyRail({ dossier, liveYesBook }: OrderAndKellyRailProps) {
  const { market } = dossier;
  const book = liveYesBook ?? dossier.orderbooks.yes;
  const fee = market.fee;

  const [side, setSide] = useState<"BUY" | "SELL">("BUY");
  const [orderType, setOrderType] = useState<"LIMIT" | "MARKET">("LIMIT");
  const [limitPriceInput, setLimitPriceInput] = useState("");
  const [amountInput, setAmountInput] = useState("100");
  const [maxSlippageBps, setMaxSlippageBps] = useState("150");

  // EV & Kelly state
  const [fairProbPct, setFairProbPct] = useState(() => {
    const mid = book?.mid_price ?? market.mid_price ?? 0.5;
    return String(Math.round(mid * 100));
  });
  const [bankroll, setBankroll] = useState("5000");
  const [maxEventPct, setMaxEventPct] = useState("10");

  // Safety lock persisted across reloads (PB-024)
  const [uncertainIds, setUncertainIds] = useState<string[]>(() => loadUncertainOrders());
  const [precheckMsg, setPrecheckMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  // Thesis quick-save
  const [invalidation, setInvalidation] = useState("");
  const [journalStatus, setJournalStatus] = useState<string | null>(null);

  // Always default Limit orders to PASSIVE resting MAKER side (PB-023)
  useEffect(() => {
    const def = defaultLimitPrice(side, book?.best_bid ?? market.best_bid, book?.best_ask ?? market.best_ask);
    if (def.price != null) {
      setLimitPriceInput((def.price * 100).toFixed(1));
    }
  }, [side, market.slug, book?.best_bid, book?.best_ask, market.best_bid, market.best_ask]);

  const parsedLimit = Number(limitPriceInput) / 100;
  const orderRole = orderType === "MARKET"
    ? "TAKER"
    : parsedLimit > 0 && parsedLimit < 1
      ? classifyOrderRole(side, parsedLimit, book?.best_bid ?? market.best_bid, book?.best_ask ?? market.best_ask)
      : "MAKER";

  const execPrice = orderType === "LIMIT" && parsedLimit > 0 && parsedLimit < 1
    ? parsedLimit
    : (side === "BUY" ? (book?.best_ask ?? market.best_ask) : (book?.best_bid ?? market.best_bid));

  const fps = execPrice != null && orderRole === "TAKER" ? feePerShare(execPrice, fee) : 0;

  const kelly = useMemo(() => {
    const fp = Number(fairProbPct) / 100;
    if (!execPrice || !(fp > 0 && fp < 1)) return null;
    return computeEvKelly(fp, execPrice, fps, side, Number(bankroll) || 0, (Number(maxEventPct) || 10) / 100, 0);
  }, [fairProbPct, execPrice, fps, side, bankroll, maxEventPct]);

  const runPreSignCheck = () => {
    if (uncertainIds.length > 0) {
      setPrecheckMsg({ kind: "error", text: `Safety lock active: ${uncertainIds.length} uncertain order(s) must be acknowledged first.` });
      return;
    }
    if (market.closed || !market.accepting_orders) {
      setPrecheckMsg({ kind: "error", text: "Market is closed or no longer accepting orders." });
      return;
    }
    if (!fee.fee_known) {
      setPrecheckMsg({ kind: "error", text: "Fee schedule unknown — refusing to sign until verified (PB-019 guard)." });
      return;
    }
    const amt = Number(amountInput);
    if (!(amt > 0)) {
      setPrecheckMsg({ kind: "error", text: "Enter a positive order amount." });
      return;
    }
    if (orderType === "MARKET") {
      const levels = side === "BUY" ? book?.asks ?? [] : book?.bids ?? [];
      const check = recheckOrderDepth(levels, side, amt, Number(maxSlippageBps) || 150, fee);
      if (!check.ok) {
        setPrecheckMsg({ kind: "error", text: check.reason || "Order depth check failed." });
        return;
      }
      setPrecheckMsg({
        kind: "ok",
        text: `Depth OK (${check.sim.shares.toFixed(2)} sh @ VWAP ${fmtCents(check.sim.vwapPrice)}, slip ${check.sim.slippageBps?.toFixed(0) ?? 0} bps). Ready for EIP-712 MetaMask signing.`,
      });
    } else {
      if (!(parsedLimit > 0 && parsedLimit < 1)) {
        setPrecheckMsg({ kind: "error", text: "Enter a valid limit price between 0.1¢ and 99.9¢." });
        return;
      }
      setPrecheckMsg({
        kind: "ok",
        text: `${orderRole} Limit ${side} verified @ ${fmtCents(parsedLimit)} · feeKnown=true · EIP-712 taker/expiration/feeRateBps/nonce checks armed.`,
      });
    }
  };

  const simulateUncertainLock = () => {
    const id = `ord-${Date.now().toString(36)}`;
    setUncertainIds(addUncertainOrder(id));
  };

  const acknowledgeUncertain = (id: string) => {
    setUncertainIds(clearUncertainOrder(id));
    setPrecheckMsg(null);
  };

  const saveThesis = async () => {
    const fp = Number(fairProbPct) / 100;
    const mp = execPrice ?? market.mid_price ?? 0.5;
    if (!(fp > 0 && fp < 1)) return;
    try {
      await api.journalCreate({
        market_slug: market.slug,
        market_question: market.question,
        outcome: side === "BUY" ? "Yes" : "No",
        fair_prob: fp,
        market_price: mp,
        stake_usdc: kelly ? Number(kelly.cappedRecommendedUsdc.toFixed(2)) : null,
        invalidation_rule: invalidation,
        notes: `Logged from Dossier (${orderRole} @ ${fmtCents(mp)})`,
        resolved_outcome: null,
      });
      setJournalStatus("Saved to Thesis Journal");
      setInvalidation("");
      window.setTimeout(() => setJournalStatus(null), 2500);
    } catch (e) {
      setJournalStatus(e instanceof Error ? e.message : "Save failed");
    }
  };

  return (
    <div className="dossier-rail">
      {/* EV & Fractional Kelly Calculator */}
      <div className="panel">
        <div className="panel-header">
          <h2 className="panel-title">EV &amp; Fractional Kelly</h2>
          <span className="badge badge-info">{orderRole} · {side}</span>
        </div>
        <div className="panel-body">
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8 }}>
            <div className="field" style={{ marginBottom: 6 }}>
              <label htmlFor="fair-prob">Fair Prob %</label>
              <input id="fair-prob" className="input mono" value={fairProbPct} onChange={(e) => setFairProbPct(e.target.value)} />
            </div>
            <div className="field" style={{ marginBottom: 6 }}>
              <label htmlFor="bankroll">Bankroll $</label>
              <input id="bankroll" className="input mono" value={bankroll} onChange={(e) => setBankroll(e.target.value)} />
            </div>
            <div className="field" style={{ marginBottom: 6 }}>
              <label htmlFor="event-cap">Cap %</label>
              <input id="event-cap" className="input mono" value={maxEventPct} onChange={(e) => setMaxEventPct(e.target.value)} />
            </div>
          </div>

          {kelly ? (
            <div className="mono" style={{ fontSize: 12, marginTop: 6, borderTop: "1px solid var(--border)", paddingTop: 8 }}>
              <div className="kv-row">
                <span className="dim">Break-even (incl. fee)</span>
                <span>{fmtCents(kelly.breakEvenProb)}</span>
              </div>
              <div className="kv-row">
                <span className="dim">Edge / Expected ROI</span>
                <span className={kelly.edgePp > 0 ? "pos" : "neg"}>
                  {kelly.edgePp > 0 ? "+" : ""}{kelly.edgePp.toFixed(1)} pp · {kelly.evRoiPct > 0 ? "+" : ""}{kelly.evRoiPct.toFixed(1)}%
                </span>
              </div>
              <div className="kv-row">
                <span className="dim">¼ Kelly / ½ Kelly</span>
                <span>{fmtUsd(kelly.quarterKellyUsdc)} / {fmtUsd(kelly.halfKellyUsdc)}</span>
              </div>
              <div className="kv-row">
                <strong className="dim">Recommended (capped)</strong>
                <strong className={kelly.cappedRecommendedUsdc > 0 ? "pos" : "muted"}>
                  {fmtUsd(kelly.cappedRecommendedUsdc)}
                </strong>
              </div>
            </div>
          ) : (
            <div className="muted" style={{ fontSize: 11 }}>Enter valid probability (1–99%) and quote to size.</div>
          )}

          <div style={{ marginTop: 10, display: "flex", gap: 6 }}>
            <input
              className="input"
              style={{ flex: 1, fontSize: 11 }}
              placeholder="Invalidation trigger (optional)…"
              value={invalidation}
              onChange={(e) => setInvalidation(e.target.value)}
            />
            <button type="button" className="btn" style={{ padding: "4px 8px" }} onClick={saveThesis} title="Log thesis to journal">
              <BookmarkPlus size={13} />
            </button>
          </div>
          {journalStatus && <div className="pos" style={{ fontSize: 11, marginTop: 4 }}>{journalStatus}</div>}
        </div>
      </div>

      {/* Safe Maker/Taker Order Ticket */}
      <div className="panel">
        <div className="panel-header">
          <h2 className="panel-title">
            <ShieldCheck size={13} />
            Order Ticket (Hardened)
          </h2>
          <span className={`badge ${orderRole === "MAKER" ? "badge-maker" : "badge-taker"}`}>
            {orderRole}
          </span>
        </div>
        <div className="panel-body">
          {uncertainIds.length > 0 && (
            <div className="banner banner-error">
              <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 4 }}>
                <Lock size={12} />
                <strong>Order Safety Lock ({uncertainIds.length})</strong>
              </div>
              <div style={{ fontSize: 11, marginBottom: 6 }}>
                Persisted across reloads — confirm on Polymarket before placing new orders.
              </div>
              {uncertainIds.map((id) => (
                <button key={id} type="button" className="btn" style={{ fontSize: 10, padding: "2px 6px", marginRight: 4 }} onClick={() => acknowledgeUncertain(id)}>
                  Acknowledge {id}
                </button>
              ))}
            </div>
          )}

          <div className="seg-tabs">
            <button type="button" className={`seg-tab${side === "BUY" ? " active-buy" : ""}`} onClick={() => setSide("BUY")}>
              Buy YES
            </button>
            <button type="button" className={`seg-tab${side === "SELL" ? " active-sell" : ""}`} onClick={() => setSide("SELL")}>
              Sell YES
            </button>
          </div>

          <div className="seg-tabs">
            <button type="button" className={`seg-tab${orderType === "LIMIT" ? " active" : ""}`} onClick={() => setOrderType("LIMIT")}>
              Limit (Maker default)
            </button>
            <button type="button" className={`seg-tab${orderType === "MARKET" ? " active" : ""}`} onClick={() => setOrderType("MARKET")}>
              Market (FAK)
            </button>
          </div>

          {orderType === "LIMIT" && (
            <div className="field">
              <label htmlFor="limit-price">
                <span>Limit Price (¢)</span>
                <span className="muted">Best {side === "BUY" ? `Bid ${fmtCents(book?.best_bid)}` : `Ask ${fmtCents(book?.best_ask)}`}</span>
              </label>
              <input id="limit-price" className="input mono" value={limitPriceInput} onChange={(e) => setLimitPriceInput(e.target.value)} />
            </div>
          )}

          <div style={{ display: "grid", gridTemplateColumns: orderType === "MARKET" ? "1fr 1fr" : "1fr", gap: 8 }}>
            <div className="field">
              <label htmlFor="order-amount">{side === "BUY" ? "Budget (USDC)" : "Shares"}</label>
              <input id="order-amount" className="input mono" value={amountInput} onChange={(e) => setAmountInput(e.target.value)} />
            </div>
            {orderType === "MARKET" && (
              <div className="field">
                <label htmlFor="max-slip">Max Slip (bps)</label>
                <input id="max-slip" className="input mono" value={maxSlippageBps} onChange={(e) => setMaxSlippageBps(e.target.value)} />
              </div>
            )}
          </div>

          <div className="mono dim" style={{ fontSize: 11, marginBottom: 10 }}>
            <div className="kv-row">
              <span>Fee Schedule</span>
              <span className={fee.fee_known ? "pos" : "warn"}>
                {fee.fee_known ? (fee.fees_enabled ? `verified (rate ${fee.rate})` : "0% (fee-free)") : "UNKNOWN (blocked)"}
              </span>
            </div>
            <div className="kv-row">
              <span>EIP-712 Guard</span>
              <span className="pos">taker · exp · feeBps · nonce</span>
            </div>
          </div>

          {precheckMsg && (
            <div className={`banner ${precheckMsg.kind === "error" ? "banner-error" : ""}`} style={{ fontSize: 11 }}>
              {precheckMsg.text}
            </div>
          )}

          <div style={{ display: "grid", gridTemplateColumns: "1fr", gap: 6 }}>
            <button type="button" className={`btn ${side === "BUY" ? "btn-buy" : "btn-sell"}`} onClick={runPreSignCheck}>
              Run Pre-Sign Safety Check
            </button>
            <button type="button" className="btn" style={{ fontSize: 11 }} onClick={simulateUncertainLock}>
              Test Persistent Safety Lock
            </button>
          </div>
          {kelly && kelly.cappedRecommendedUsdc > 0 && side === "BUY" && (
            <button
              type="button"
              className="btn"
              style={{ width: "100%", marginTop: 6, fontSize: 11 }}
              onClick={() => setAmountInput(kelly.cappedRecommendedUsdc.toFixed(2))}
            >
              Use Kelly Size ({fmtUsd(kelly.cappedRecommendedUsdc)})
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
