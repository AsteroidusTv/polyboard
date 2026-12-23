import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft } from "lucide-react";
import { api, type Capabilities, type MarketDossier, type PricePoint } from "../lib/api";
import { fmtCents, fmtUsd } from "../lib/quant";
import { useMarketBook } from "../lib/ws";
import { DepthLadder } from "../components/DepthLadder";
import { NegRiskStrip } from "../components/NegRiskStrip";
import { OrderAndKellyRail } from "../components/OrderAndKellyRail";
import { PriceChart } from "../components/PriceChart";
import { RiskAndRulesPanel } from "../components/RiskAndRulesPanel";

interface MarketDossierPageProps {
  capabilities: Capabilities | null;
}

export function MarketDossierPage({ capabilities }: MarketDossierPageProps) {
  const { slug } = useParams<{ slug: string }>();
  const [dossier, setDossier] = useState<MarketDossier | null>(null);
  const [interval, setInterval] = useState("1w");
  const [history, setHistory] = useState<PricePoint[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!slug) return;
    let active = true;
    setLoading(true);
    setError(null);
    api
      .dossier(slug, interval)
      .then((res) => {
        if (!active) return;
        setDossier(res);
        setHistory(res.history);
      })
      .catch((e) => {
        if (active) setError(e instanceof Error ? e.message : "Failed to load market dossier");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [slug]);

  const handleIntervalChange = (next: string) => {
    setInterval(next);
    if (!slug) return;
    api
      .history(slug, next, "yes")
      .then((res) => setHistory(res.history))
      .catch(() => undefined);
  };

  const liveYes = useMarketBook(dossier?.market.yes_token_id, dossier?.orderbooks.yes ?? null);

  if (loading) {
    return <div className="panel panel-body muted">Loading unified Market Dossier…</div>;
  }
  if (error || !dossier) {
    return (
      <div>
        <Link to="/" className="btn" style={{ marginBottom: 12 }}>
          <ArrowLeft size={13} /> Back to Screener
        </Link>
        <div className="banner banner-error">{error || "Market not found."}</div>
      </div>
    );
  }

  const m = dossier.market;
  const bid = liveYes.book?.best_bid ?? m.best_bid;
  const ask = liveYes.book?.best_ask ?? m.best_ask;
  const spread = liveYes.book?.spread_bps ?? m.spread_bps;

  return (
    <div>
      <div style={{ marginBottom: 8 }}>
        <Link to="/" className="dim" style={{ fontSize: 12, display: "inline-flex", alignItems: "center", gap: 4 }}>
          <ArrowLeft size={12} /> Back to Screener
        </Link>
      </div>

      <section className="ticker-strip">
        <div style={{ minWidth: 260, flex: 1 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 4 }}>
            <span className="badge badge-info">{m.category || "Market"}</span>
            <span className={`badge badge-${dossier.rules_lint.risk_level}`}>Rules: {dossier.rules_lint.risk_level}</span>
            {dossier.negrisk.arb_opportunity && <span className="badge badge-arb">NegRisk Arb</span>}
            {m.closed && <span className="badge badge-high">Closed</span>}
          </div>
          <h1 className="ticker-title">{m.question}</h1>
        </div>

        <div className="ticker-metrics">
          <div className="metric-block">
            <span className="metric-label">Best Bid</span>
            <span className="metric-val pos">{fmtCents(bid)}</span>
          </div>
          <div className="metric-block">
            <span className="metric-label">Best Ask</span>
            <span className="metric-val neg">{fmtCents(ask)}</span>
          </div>
          <div className="metric-block">
            <span className="metric-label">Spread</span>
            <span className="metric-val">{spread != null ? `${spread.toFixed(0)} bps` : "—"}</span>
          </div>
          <div className="metric-block">
            <span className="metric-label">Liquidity</span>
            <span className="metric-val">{fmtUsd(m.liquidity, true)}</span>
          </div>
          <div className="metric-block">
            <span className="metric-label">Carry APR</span>
            <span className="metric-val">{m.implied_apr_pct != null ? `${m.implied_apr_pct.toFixed(1)}%` : "—"}</span>
          </div>
          <div className="metric-block">
            <span className="metric-label">TTM</span>
            <span className="metric-val">{m.days_to_end != null ? `${m.days_to_end.toFixed(1)}d` : "—"}</span>
          </div>
        </div>
      </section>

      <div className="dossier-grid">
        <div className="dossier-main">
          <PriceChart points={history} interval={interval} onIntervalChange={handleIntervalChange} />

          <div className="dossier-subgrid">
            <DepthLadder
              book={liveYes.book}
              fee={m.fee}
              connected={liveYes.connected}
              ageSeconds={liveYes.ageSeconds}
            />
            <RiskAndRulesPanel
              slug={m.slug}
              description={m.description}
              lint={dossier.rules_lint}
              capabilities={capabilities}
            />
          </div>

          <NegRiskStrip currentSlug={m.slug} negrisk={dossier.negrisk} siblings={dossier.siblings} />
        </div>

        <OrderAndKellyRail dossier={dossier} liveYesBook={liveYes.book} />
      </div>
    </div>
  );
}
