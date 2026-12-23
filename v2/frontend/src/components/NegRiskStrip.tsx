import { Link } from "react-router-dom";
import type { NegRiskSummary, SiblingMarket } from "../lib/api";
import { fmtCents, fmtUsd } from "../lib/quant";

interface NegRiskStripProps {
  currentSlug: string;
  negrisk: NegRiskSummary;
  siblings: SiblingMarket[];
}

export function NegRiskStrip({ currentSlug, negrisk, siblings }: NegRiskStripProps) {
  if (!negrisk.is_multi_outcome || siblings.length < 2) return null;

  return (
    <div className="panel">
      <div className="panel-header">
        <h2 className="panel-title">Parent Event Siblings ({siblings.length} unfiltered)</h2>
        <div className="toolbar-group">
          {negrisk.sum_yes_ask != null && (
            <span className={`badge ${negrisk.arb_opportunity ? "badge-arb" : negrisk.vig_warning ? "badge-high" : "badge-info"}`}>
              Σ Yes Ask {(negrisk.sum_yes_ask * 100).toFixed(1)}%
              {negrisk.arb_opportunity ? " · ARB" : negrisk.vig_warning ? " · HIGH VIG" : ""}
            </span>
          )}
          {negrisk.sum_yes_mid != null && (
            <span className="status-pill">Σ Mid {(negrisk.sum_yes_mid * 100).toFixed(1)}%</span>
          )}
        </div>
      </div>
      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Outcome / Rung</th>
              <th className="num">Bid</th>
              <th className="num">Ask</th>
              <th className="num">Spread</th>
              <th className="num">Liq</th>
              <th className="num">24h Vol</th>
            </tr>
          </thead>
          <tbody>
            {siblings.map((s) => (
              <tr key={s.slug} style={s.slug === currentSlug ? { background: "var(--accent-soft)" } : undefined}>
                <td>
                  <Link to={`/m/${encodeURIComponent(s.slug)}`} style={{ fontWeight: s.slug === currentSlug ? 700 : 500 }}>
                    {s.group_item_title || s.question}
                  </Link>
                  {s.closed && <span className="badge badge-medium" style={{ marginLeft: 6 }}>Closed</span>}
                </td>
                <td className="num pos">{fmtCents(s.best_bid)}</td>
                <td className="num neg">{fmtCents(s.best_ask)}</td>
                <td className="num dim">{s.spread_bps != null ? `${s.spread_bps.toFixed(0)} bps` : "—"}</td>
                <td className="num dim">{fmtUsd(s.liquidity, true)}</td>
                <td className="num dim">{fmtUsd(s.volume_24h, true)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
