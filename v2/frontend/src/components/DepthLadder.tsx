import { useMemo, useState } from "react";
import type { FeeInfo, OrderbookSnapshot } from "../lib/api";
import { fmtCents, fmtUsd, simulateBookFill } from "../lib/quant";

interface DepthLadderProps {
  book: OrderbookSnapshot | null;
  fee: FeeInfo;
  connected: boolean;
  ageSeconds: number | null;
}

const PRESETS = [100, 500, 2500];

export function DepthLadder({ book, fee, connected, ageSeconds }: DepthLadderProps) {
  const [simSide, setSimSide] = useState<"BUY" | "SELL">("BUY");
  const [simAmount, setSimAmount] = useState("500");

  const asks = useMemo(() => (book?.asks ?? []).slice(0, 8).reverse(), [book]);
  const bids = useMemo(() => (book?.bids ?? []).slice(0, 8), [book]);
  const maxDepth = useMemo(() => {
    const all = [...asks, ...bids].map((l) => l.size);
    return Math.max(1, ...all);
  }, [asks, bids]);

  const parsedAmount = Number(simAmount);
  const sim = useMemo(() => {
    if (!book || !(parsedAmount > 0)) return null;
    const levels = simSide === "BUY" ? book.asks : book.bids;
    return simulateBookFill(levels, simSide, parsedAmount, fee);
  }, [book, simSide, parsedAmount, fee]);

  return (
    <div className="panel">
      <div className="panel-header">
        <h2 className="panel-title">L2 Order Book &amp; Slippage</h2>
        <span className="status-pill">
          <span className={`status-dot ${connected ? "live" : "warn"}`} />
          {connected ? "LIVE" : "REST"}
          {ageSeconds != null ? ` · ${ageSeconds.toFixed(0)}s` : ""}
        </span>
      </div>
      <div>
        <div className="ladder-row muted" style={{ fontSize: 10, paddingTop: 6, paddingBottom: 4 }}>
          <span>Price</span>
          <span style={{ textAlign: "right" }}>Shares</span>
          <span style={{ textAlign: "right" }}>Notional</span>
        </div>
        {asks.length === 0 ? (
          <div className="panel-body muted" style={{ padding: "8px 10px" }}>No resting asks</div>
        ) : (
          asks.map((lvl) => (
            <div key={`a-${lvl.price}`} className="ladder-row">
              <div className="ladder-bar ask" style={{ width: `${(lvl.size / maxDepth) * 100}%` }} />
              <span className="neg">{fmtCents(lvl.price)}</span>
              <span style={{ textAlign: "right" }}>{lvl.size.toFixed(0)}</span>
              <span className="dim" style={{ textAlign: "right" }}>{fmtUsd(lvl.size * lvl.price)}</span>
            </div>
          ))
        )}

        <div className="ladder-mid">
          <span>Mid {fmtCents(book?.mid_price)}</span>
          <span>Spread {book?.spread_bps != null ? `${book.spread_bps.toFixed(0)} bps` : "—"}</span>
        </div>

        {bids.length === 0 ? (
          <div className="panel-body muted" style={{ padding: "8px 10px" }}>No resting bids</div>
        ) : (
          bids.map((lvl) => (
            <div key={`b-${lvl.price}`} className="ladder-row">
              <div className="ladder-bar bid" style={{ width: `${(lvl.size / maxDepth) * 100}%` }} />
              <span className="pos">{fmtCents(lvl.price)}</span>
              <span style={{ textAlign: "right" }}>{lvl.size.toFixed(0)}</span>
              <span className="dim" style={{ textAlign: "right" }}>{fmtUsd(lvl.size * lvl.price)}</span>
            </div>
          ))
        )}
      </div>

      <div className="panel-body" style={{ borderTop: "1px solid var(--border)" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8, gap: 6 }}>
          <div className="toolbar-group">
            <button
              type="button"
              className={`chip${simSide === "BUY" ? " active" : ""}`}
              style={{ padding: "2px 8px", fontSize: 11 }}
              onClick={() => setSimSide("BUY")}
            >
              Buy $
            </button>
            <button
              type="button"
              className={`chip${simSide === "SELL" ? " active" : ""}`}
              style={{ padding: "2px 8px", fontSize: 11 }}
              onClick={() => setSimSide("SELL")}
            >
              Sell sh
            </button>
          </div>
          <div className="toolbar-group">
            {PRESETS.map((amt) => (
              <button
                key={amt}
                type="button"
                className="chip"
                style={{ padding: "2px 6px", fontSize: 10 }}
                onClick={() => setSimAmount(String(amt))}
              >
                {simSide === "BUY" ? `$${amt}` : amt}
              </button>
            ))}
            <input
              className="input mono"
              style={{ width: 74, padding: "2px 6px", fontSize: 11 }}
              value={simAmount}
              onChange={(e) => setSimAmount(e.target.value)}
              aria-label="Simulation notional"
            />
          </div>
        </div>

        {!fee.fee_known && (
          <div className="banner banner-warn" style={{ padding: "4px 8px", fontSize: 11 }}>
            Fee schedule unknown — fee estimate omitted until verified.
          </div>
        )}

        {sim && sim.shares > 0 ? (
          <div className="mono" style={{ fontSize: 11 }}>
            <div className="kv-row">
              <span className="dim">Est. VWAP / Worst</span>
              <span>
                {fmtCents(sim.vwapPrice)} / {fmtCents(sim.worstPrice)}
              </span>
            </div>
            <div className="kv-row">
              <span className="dim">Slippage ({sim.levelsConsumed} lvls)</span>
              <span className={(sim.slippageBps ?? 0) > 100 ? "warn" : ""}>
                {sim.slippageBps != null ? `${sim.slippageBps.toFixed(1)} bps` : "—"}
              </span>
            </div>
            <div className="kv-row">
              <span className="dim">Shares · Est. Fee</span>
              <span>
                {sim.shares.toFixed(2)} · {sim.feeKnown ? fmtUsd(sim.feesUsdc) : "unknown"}
              </span>
            </div>
            {sim.unfilled > 0.01 && (
              <div className="kv-row neg">
                <span>Unfilled remainder</span>
                <span>{simSide === "BUY" ? fmtUsd(sim.unfilled) : `${sim.unfilled.toFixed(2)} sh`}</span>
              </div>
            )}
          </div>
        ) : (
          <div className="muted" style={{ fontSize: 11 }}>No executable liquidity for this size.</div>
        )}
      </div>
    </div>
  );
}
