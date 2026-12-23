import { useState } from "react";
import { ShieldAlert, Sparkles } from "lucide-react";
import { api, type AiCaveatResponse, type Capabilities, type RulesLint } from "../lib/api";

interface RiskAndRulesPanelProps {
  slug: string;
  description: string;
  lint: RulesLint;
  capabilities: Capabilities | null;
}

export function RiskAndRulesPanel({ slug, description, lint, capabilities }: RiskAndRulesPanelProps) {
  const [aiResp, setAiResp] = useState<AiCaveatResponse | null>(null);
  const [loadingAi, setLoadingAi] = useState(false);
  const [aiError, setAiError] = useState<string | null>(null);
  const [showFull, setShowFull] = useState(false);

  const runAi = async () => {
    setLoadingAi(true);
    setAiError(null);
    try {
      const res = await api.aiCaveats(slug);
      setAiResp(res);
    } catch (e) {
      setAiError(e instanceof Error ? e.message : "AI caveat request failed");
    } finally {
      setLoadingAi(false);
    }
  };

  return (
    <div className="panel">
      <div className="panel-header">
        <h2 className="panel-title">
          <ShieldAlert size={13} />
          Resolution Rules &amp; Trap Linter
        </h2>
        <div className="toolbar-group">
          <span className={`badge badge-${lint.risk_level}`}>{lint.risk_level} risk · {lint.flag_count} flags</span>
          <button
            type="button"
            className="btn"
            style={{ padding: "3px 8px", fontSize: 11 }}
            onClick={runAi}
            disabled={loadingAi}
            title={
              capabilities?.llm_caveats_enabled
                ? `Run cached ${capabilities.llm_provider} caveat check`
                : "Checks global cache (configure LLM_PROVIDER + LLM_API_KEY to generate new caveats)"
            }
          >
            <Sparkles size={11} />
            {loadingAi ? "Checking…" : "AI Caveats"}
          </button>
        </div>
      </div>

      <div className="panel-body">
        {lint.clarifications.length > 0 && (
          <div className="banner banner-warn">
            <strong>{lint.clarifications.length} appended clarification(s) detected</strong> — full trailing rules preserved ({lint.full_rules_chars.toLocaleString()} chars).
          </div>
        )}

        {lint.flags.length === 0 ? (
          <div className="muted">No automated trap clauses matched. Still verify the source text before sizing up.</div>
        ) : (
          lint.flags.map((flag, i) => (
            <div key={`${flag.code}-${i}`} className={`flag-card ${flag.severity}`}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                <strong style={{ fontSize: 12 }}>{flag.title}</strong>
                <span className={`badge badge-${flag.severity}`}>{flag.severity}</span>
              </div>
              {flag.quote && <div className="flag-quote">{flag.quote}</div>}
              <div className="dim" style={{ fontSize: 11 }}>{flag.explanation}</div>
            </div>
          ))
        )}

        {aiError && <div className="banner banner-error">{aiError}</div>}
        {aiResp && (
          <div style={{ marginTop: 10, paddingTop: 10, borderTop: "1px solid var(--border)" }}>
            <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
              <strong style={{ fontSize: 12 }}>AI Resolution Caveats</strong>
              <span className="badge badge-info">
                {aiResp.status === "unconfigured" ? "unconfigured" : aiResp.cached ? "cached" : aiResp.provider}
              </span>
            </div>
            {aiResp.message && <div className="muted" style={{ fontSize: 11 }}>{aiResp.message}</div>}
            {aiResp.caveats.map((c, idx) => (
              <div key={idx} className="flag-card medium">
                <strong style={{ fontSize: 12 }}>{c.title}</strong>
                {c.quote && <div className="flag-quote">{c.quote}</div>}
                <div className="dim" style={{ fontSize: 11 }}>{c.consequence}</div>
              </div>
            ))}
          </div>
        )}

        <div style={{ marginTop: 10, paddingTop: 8, borderTop: "1px solid var(--border)" }}>
          <button type="button" className="btn" style={{ padding: "3px 8px", fontSize: 11 }} onClick={() => setShowFull((v) => !v)}>
            {showFull ? "Hide" : "Show"} full rules ({lint.full_rules_chars.toLocaleString()} chars)
          </button>
          {lint.resolution_source && (
            <span className="muted" style={{ marginLeft: 10, fontSize: 11 }}>
              Source: {lint.resolution_source}
            </span>
          )}
          {showFull && (
            <pre
              className="mono"
              style={{
                whiteSpace: "pre-wrap",
                fontSize: 11,
                color: "var(--text-dim)",
                background: "var(--bg)",
                border: "1px solid var(--border)",
                borderRadius: 6,
                padding: 10,
                marginTop: 8,
                maxHeight: 360,
                overflowY: "auto",
              }}
            >
              {description || "(empty)"}
            </pre>
          )}
        </div>
      </div>
    </div>
  );
}
