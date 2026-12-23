import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { Link } from "react-router-dom";
import { useVirtualizer } from "@tanstack/react-virtual";
import { Download, RotateCcw } from "lucide-react";
import { api, type PortfolioResponse } from "../lib/api";
import { fmtCents, fmtSignedUsd, fmtUsd } from "../lib/quant";

interface PortfolioPageProps {
  wallet: string;
}

function marketImpliedYesPct(res: PortfolioResponse): Record<string, number> {
  const defaults: Record<string, number> = {};
  for (const ev of res.event_exposure) {
    const pos = res.open_positions.find((p) => p.event_slug === ev.event_slug && p.current_price != null);
    if (pos && pos.current_price != null) {
      const yesProb = pos.outcome.toLowerCase() === "no" ? 1 - pos.current_price : pos.current_price;
      defaults[ev.event_slug] = Math.round(Math.max(0, Math.min(1, yesProb)) * 100);
    } else {
      defaults[ev.event_slug] = 50;
    }
  }
  return defaults;
}

export function PortfolioPage({ wallet }: PortfolioPageProps) {
  const [data, setData] = useState<PortfolioResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tradeFilter, setTradeFilter] = useState<"ALL" | "BUY" | "SELL" | "REDEEM">("ALL");
  const [eventProbs, setEventProbs] = useState<Record<string, number>>({});
  const [marketProbs, setMarketProbs] = useState<Record<string, number>>({});
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!wallet || !/^0x[0-9a-fA-F]{40}$/.test(wallet)) {
      setData(null);
      return;
    }
    let active = true;
    setLoading(true);
    setError(null);
    api
      .portfolio(wallet)
      .then((res) => {
        if (!active) return;
        setData(res);
        const implied = marketImpliedYesPct(res);
        setMarketProbs(implied);
        setEventProbs(implied);
      })
      .catch((e) => {
        if (active) setError(e instanceof Error ? e.message : "Failed to load portfolio");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [wallet]);

  const filteredTrades = useMemo(() => {
    const all = data?.recent_trades ?? [];
    if (tradeFilter === "ALL") return all;
    if (tradeFilter === "REDEEM") return all.filter((t) => t.type === "REDEEM");
    return all.filter((t) => t.type === "TRADE" && t.side === tradeFilter);
  }, [data, tradeFilter]);

  const virtualizer = useVirtualizer({
    count: filteredTrades.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => 38,
    overscan: 12,
  });

  const scenarioEv = useMemo(() => {
    if (!data) return null;
    let totalCost = 0;
    let expectedPayout = 0;
    for (const p of data.open_positions) {
      if (p.cost_usdc != null) totalCost += p.cost_usdc;
      const prob = (eventProbs[p.event_slug] ?? 50) / 100;
      const winProb = p.outcome.toLowerCase() === "no" ? 1 - prob : prob;
      expectedPayout += p.size * winProb;
    }
    return { totalCost, expectedPayout, expectedPnl: expectedPayout - totalCost };
  }, [data, eventProbs]);

  const exportCsv = () => {
    if (!filteredTrades.length) return;
    const header = ["timestamp", "type", "side", "title", "outcome", "price", "size", "gross_usdc", "fee_usdc"];
    const escape = (v: unknown) => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const body = filteredTrades.map((t) =>
      [t.timestamp, t.type, t.side, t.title, t.outcome, t.price, t.size, t.gross_usdc, t.fee_usdc].map(escape).join(","),
    );
    const blob = new Blob([[header.join(","), ...body].join("\n")], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `polyboard-trades-${wallet.slice(0, 8)}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  if (!wallet) {
    return (
      <div className="panel panel-body">
        <h2 className="panel-title" style={{ marginBottom: 8 }}>Portfolio &amp; Ledger</h2>
        <p className="dim">Enter a public Polymarket proxy wallet (`0x…`) in the top bar to load positions, correlated event exposure, and fee-netted trade history.</p>
      </div>
    );
  }

  return (
    <div>
      {error && <div className="banner banner-error">{error}</div>}
      {loading && <div className="panel panel-body muted">Loading reconciled portfolio…</div>}

      {data && (
        <>
          <section className="kpi-grid">
            <div className="kpi-card">
              <div className="kpi-label">Total Positions Value</div>
              <div className="kpi-value">{fmtUsd(data.kpis.total_positions_value_usdc)}</div>
              <div className="kpi-sub">
                {data.kpis.priced_positions}/{data.kpis.total_open_positions} priced · Claimable {fmtUsd(data.kpis.claimable_usdc)}
              </div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">Unrealized Gross P&amp;L</div>
              <div className={`kpi-value ${data.kpis.unrealized_gross_pnl >= 0 ? "pos" : "neg"}`}>
                {fmtSignedUsd(data.kpis.unrealized_gross_pnl)}
              </div>
              <div className="kpi-sub">Open cost {fmtUsd(data.kpis.open_cost_usdc)}</div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">Realized Gross / Net P&amp;L</div>
              <div className={`kpi-value ${data.kpis.realized_gross_pnl >= 0 ? "pos" : "neg"}`}>
                {fmtSignedUsd(data.kpis.realized_net_pnl ?? data.kpis.realized_gross_pnl)}
              </div>
              <div className="kpi-sub">
                Gross {fmtSignedUsd(data.kpis.realized_gross_pnl)} · Fees {data.kpis.fees_paid_usdc != null ? fmtUsd(data.kpis.fees_paid_usdc) : "unreported"}
              </div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">Win Rate / Profit Factor</div>
              <div className="kpi-value">
                {data.kpis.win_rate_pct != null ? `${data.kpis.win_rate_pct}%` : "—"}
              </div>
              <div className="kpi-sub">
                {data.kpis.wins}W / {data.kpis.losses}L · PF {data.kpis.profit_factor ?? "—"}
              </div>
            </div>
          </section>

          <div className="dossier-subgrid" style={{ marginBottom: 12 }}>
            <div className="panel">
              <div className="panel-header">
                <h2 className="panel-title">Correlated Event Exposure</h2>
                <span className="muted mono" style={{ fontSize: 11 }}>{data.event_exposure.length} events</span>
              </div>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Event</th>
                      <th className="num">Pos</th>
                      <th className="num">Value</th>
                      <th className="num">% Equity</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.event_exposure.slice(0, 10).map((ev) => (
                      <tr key={ev.event_slug}>
                        <td>{ev.title || ev.event_slug}</td>
                        <td className="num dim">{ev.positions}</td>
                        <td className="num">{fmtUsd(ev.value_usdc)}</td>
                        <td className={`num ${ev.pct_of_equity >= 25 ? "warn" : "dim"}`}>{ev.pct_of_equity.toFixed(1)}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="panel">
              <div className="panel-header">
                <h2 className="panel-title">Scenario Stress Simulator</h2>
                <div className="toolbar-group">
                  <button
                    type="button"
                    className="btn"
                    style={{ padding: "2px 7px", fontSize: 10 }}
                    onClick={() => setEventProbs({ ...marketProbs })}
                    title="Reset all sliders to live market implied odds"
                  >
                    <RotateCcw size={10} /> Reset
                  </button>
                  {scenarioEv && (
                    <span className={`badge ${scenarioEv.expectedPnl >= 0 ? "badge-low" : "badge-high"}`}>
                      Est. {fmtSignedUsd(scenarioEv.expectedPnl)}
                    </span>
                  )}
                </div>
              </div>
              <div className="panel-body" style={{ maxHeight: 280, overflowY: "auto" }}>
                {data.event_exposure.slice(0, 8).map((ev) => {
                  const mktVal = marketProbs[ev.event_slug] ?? 50;
                  const val = eventProbs[ev.event_slug] ?? mktVal;
                  const setVal = (next: number) => setEventProbs((prev) => ({ ...prev, [ev.event_slug]: next }));
                  return (
                    <div key={ev.event_slug} className="sim-row">
                      <div className="sim-header">
                        <span className="sim-title" title={ev.title || ev.event_slug}>
                          {ev.title || ev.event_slug}
                        </span>
                        <div className="sim-controls">
                          <button type="button" className={`sim-snap${val === 0 ? " active" : ""}`} onClick={() => setVal(0)}>
                            0%
                          </button>
                          <button type="button" className={`sim-snap${val === mktVal ? " active" : ""}`} onClick={() => setVal(mktVal)}>
                            Mkt
                          </button>
                          <button type="button" className={`sim-snap${val === 100 ? " active" : ""}`} onClick={() => setVal(100)}>
                            100%
                          </button>
                          <span className="mono sim-readout">{val}% YES</span>
                        </div>
                      </div>
                      <input
                        type="range"
                        className="terminal-slider"
                        min={0}
                        max={100}
                        value={val}
                        style={{ "--pct": `${val}%` } as CSSProperties}
                        onChange={(e) => setVal(Number(e.target.value))}
                        aria-label={`${ev.title || ev.event_slug} probability`}
                      />
                    </div>
                  );
                })}
              </div>
            </div>
          </div>

          <div className="panel" style={{ marginBottom: 12 }}>
            <div className="panel-header">
              <h2 className="panel-title">Open &amp; Claimable Positions ({data.open_positions.length})</h2>
            </div>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Market</th>
                    <th>Side</th>
                    <th className="num">Shares</th>
                    <th className="num">Avg → Now</th>
                    <th className="num">Value</th>
                    <th className="num">Gross P&amp;L</th>
                  </tr>
                </thead>
                <tbody>
                  {data.open_positions.map((p) => (
                    <tr key={`${p.token_id}-${p.slug}`}>
                      <td>
                        <Link to={`/m/${encodeURIComponent(p.slug)}`}>{p.title}</Link>
                        {p.redeemable && <span className="badge badge-arb" style={{ marginLeft: 6 }}>Redeemable</span>}
                      </td>
                      <td>{p.outcome}</td>
                      <td className="num">{p.size.toFixed(2)}</td>
                      <td className="num dim">
                        {fmtCents(p.avg_price)} → {fmtCents(p.current_price)}
                      </td>
                      <td className="num">{fmtUsd(p.value_usdc)}</td>
                      <td className={`num ${(p.unrealized_pnl ?? 0) >= 0 ? "pos" : "neg"}`}>{fmtSignedUsd(p.unrealized_pnl)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="panel">
            <div className="panel-header">
              <h2 className="panel-title">
                Virtualized Trade Ledger ({filteredTrades.length})
                {data.kpis.activity_truncated && <span className="badge badge-medium">Truncated</span>}
              </h2>
              <div className="toolbar-group">
                {(["ALL", "BUY", "SELL", "REDEEM"] as const).map((f) => (
                  <button key={f} type="button" className={`chip${tradeFilter === f ? " active" : ""}`} style={{ padding: "2px 8px", fontSize: 11 }} onClick={() => setTradeFilter(f)}>
                    {f}
                  </button>
                ))}
                <button type="button" className="btn" style={{ padding: "3px 8px", fontSize: 11 }} onClick={exportCsv}>
                  <Download size={11} /> CSV
                </button>
              </div>
            </div>
            <div className="virtual-header">
              <span>Date</span>
              <span>Type</span>
              <span>Side</span>
              <span>Market</span>
              <span style={{ textAlign: "right" }}>Price</span>
              <span style={{ textAlign: "right" }}>Shares</span>
              <span style={{ textAlign: "right" }}>Gross</span>
              <span style={{ textAlign: "right" }}>Fee</span>
            </div>
            <div ref={scrollRef} className="virtual-scroll">
              <div style={{ height: `${virtualizer.getTotalSize()}px`, position: "relative" }}>
                {virtualizer.getVirtualItems().map((vRow) => {
                  const t = filteredTrades[vRow.index];
                  return (
                    <div
                      key={`${t.tx_hash}-${vRow.index}`}
                      className="virtual-row"
                      style={{
                        position: "absolute",
                        top: 0,
                        left: 0,
                        width: "100%",
                        height: `${vRow.size}px`,
                        transform: `translateY(${vRow.start}px)`,
                      }}
                    >
                      <span className="mono dim" style={{ fontSize: 11 }}>
                        {t.timestamp ? new Date(t.timestamp * 1000).toLocaleString() : "—"}
                      </span>
                      <span className="mono" style={{ fontSize: 11 }}>{t.type}</span>
                      <span className={`mono ${t.side === "BUY" ? "pos" : t.side === "SELL" ? "neg" : "dim"}`} style={{ fontSize: 11 }}>
                        {t.side || t.outcome}
                      </span>
                      <span style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis", paddingRight: 8 }}>
                        {t.title}
                      </span>
                      <span className="num">{fmtCents(t.price)}</span>
                      <span className="num dim">{t.size != null ? t.size.toFixed(2) : "—"}</span>
                      <span className="num">{fmtUsd(t.gross_usdc)}</span>
                      <span className="num dim">{t.fee_usdc != null ? fmtUsd(t.fee_usdc) : "—"}</span>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
