import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Trash2 } from "lucide-react";
import { api, type AlertItem, type JournalEntry } from "../lib/api";
import { fmtCents, fmtUsd } from "../lib/quant";

export function JournalPage() {
  const [entries, setEntries] = useState<JournalEntry[]>([]);
  const [alerts, setAlerts] = useState<AlertItem[]>([]);
  const [alertSlug, setAlertSlug] = useState("");
  const [alertQuestion, setAlertQuestion] = useState("");
  const [alertCondition, setAlertCondition] = useState<"above" | "below">("above");
  const [alertPricePct, setAlertPricePct] = useState("60");
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    try {
      const [j, a] = await Promise.all([api.journalList(), api.alertsList()]);
      setEntries(j.entries);
      setAlerts(a.alerts);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load journal & alerts");
    }
  };

  useEffect(() => {
    load();
  }, []);

  const addAlert = async (e: React.FormEvent) => {
    e.preventDefault();
    const target = Number(alertPricePct) / 100;
    if (!alertSlug.trim() || !(target > 0 && target < 1)) return;
    try {
      await api.alertsCreate({
        market_slug: alertSlug.trim(),
        market_question: alertQuestion.trim() || alertSlug.trim(),
        token_id: "",
        outcome: "Yes",
        condition: alertCondition,
        target_price: target,
        source: "ask",
      });
      setAlertSlug("");
      setAlertQuestion("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create alert");
    }
  };

  const avgBrier = (() => {
    const scored = entries.filter((x) => x.brier_score != null);
    if (!scored.length) return null;
    return scored.reduce((acc, x) => acc + (x.brier_score ?? 0), 0) / scored.length;
  })();

  return (
    <div className="dossier-subgrid">
      {error && <div className="banner banner-error" style={{ gridColumn: "1 / -1" }}>{error}</div>}

      <div className="panel">
        <div className="panel-header">
          <h1 className="panel-title">Structured Thesis Journal ({entries.length})</h1>
          {avgBrier != null && <span className="status-pill">Avg Brier {avgBrier.toFixed(3)}</span>}
        </div>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Market</th>
                <th className="num">Fair → Mkt</th>
                <th className="num">Edge</th>
                <th className="num">Stake</th>
                <th>Invalidation</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {entries.length === 0 && (
                <tr>
                  <td colSpan={6} className="muted" style={{ textAlign: "center", padding: 20 }}>
                    No theses logged yet. Save one straight from any Market Dossier&apos;s Kelly rail.
                  </td>
                </tr>
              )}
              {entries.map((entry) => (
                <tr key={entry.id}>
                  <td>
                    <Link to={`/m/${encodeURIComponent(entry.market_slug)}`} style={{ fontWeight: 500 }}>
                      {entry.market_question}
                    </Link>
                    <div className="muted" style={{ fontSize: 10 }}>{entry.outcome} · {entry.created_at.slice(0, 10)}</div>
                  </td>
                  <td className="num dim">
                    {fmtCents(entry.fair_prob)} → {fmtCents(entry.market_price)}
                  </td>
                  <td className={`num ${entry.edge_pp > 0 ? "pos" : "neg"}`}>
                    {entry.edge_pp > 0 ? "+" : ""}{entry.edge_pp.toFixed(1)}pp
                  </td>
                  <td className="num">{fmtUsd(entry.stake_usdc)}</td>
                  <td className="dim" style={{ fontSize: 11 }}>{entry.invalidation_rule || "—"}</td>
                  <td>
                    <button
                      type="button"
                      className="btn"
                      style={{ padding: "3px 6px" }}
                      onClick={() => api.journalDelete(entry.id).then(load)}
                      aria-label="Delete thesis"
                    >
                      <Trash2 size={12} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="panel">
        <div className="panel-header">
          <h2 className="panel-title">Conditional Alerts ({alerts.length})</h2>
        </div>
        <div className="panel-body">
          <form onSubmit={addAlert} style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8, marginBottom: 12 }}>
            <input className="input" placeholder="market slug" value={alertSlug} onChange={(e) => setAlertSlug(e.target.value)} required />
            <input className="input" placeholder="Label (optional)" value={alertQuestion} onChange={(e) => setAlertQuestion(e.target.value)} />
            <select className="select" value={alertCondition} onChange={(e) => setAlertCondition(e.target.value as "above" | "below")}>
              <option value="above">Executable Ask ≥</option>
              <option value="below">Executable Ask ≤</option>
            </select>
            <div style={{ display: "flex", gap: 6 }}>
              <input className="input mono" style={{ width: 80 }} value={alertPricePct} onChange={(e) => setAlertPricePct(e.target.value)} />
              <button type="submit" className="btn btn-primary" style={{ flex: 1 }}>Add Alert</button>
            </div>
          </form>

          {alerts.length === 0 ? (
            <div className="muted">No active price alerts.</div>
          ) : (
            alerts.map((a) => (
              <div key={a.id} className="kv-row" style={{ borderTop: "1px solid var(--border)", padding: "8px 0" }}>
                <div>
                  <Link to={`/m/${encodeURIComponent(a.market_slug)}`} style={{ fontWeight: 500 }}>{a.market_question}</Link>
                  <div className="mono muted" style={{ fontSize: 11 }}>
                    {a.outcome} {a.source.toUpperCase()} {a.condition} {fmtCents(a.target_price)}
                  </div>
                </div>
                <button
                  type="button"
                  className="btn"
                  style={{ padding: "3px 6px" }}
                  onClick={() => api.alertsDelete(a.id).then(load)}
                  aria-label="Delete alert"
                >
                  <Trash2 size={12} />
                </button>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
