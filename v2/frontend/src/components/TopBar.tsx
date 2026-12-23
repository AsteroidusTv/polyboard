import { useEffect, useState } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { Activity, Search, Wallet } from "lucide-react";
import type { Capabilities } from "../lib/api";

interface TopBarProps {
  capabilities: Capabilities | null;
  wallet: string;
  onWalletChange: (w: string) => void;
  onOpenPalette: () => void;
}

export function TopBar({ capabilities, wallet, onWalletChange, onOpenPalette }: TopBarProps) {
  const [draft, setDraft] = useState(wallet);
  const location = useLocation();
  const navigate = useNavigate();

  useEffect(() => {
    setDraft(wallet);
  }, [wallet]);

  const applyWallet = () => {
    const clean = draft.trim();
    onWalletChange(clean);
    const params = new URLSearchParams(location.search);
    if (clean) params.set("wallet", clean);
    else params.delete("wallet");
    navigate({ pathname: location.pathname, search: params.toString() }, { replace: true });
  };

  return (
    <header className="topbar">
      <div className="topbar-left">
        <NavLink to="/" className="brand">
          <Activity size={16} color="#3b82f6" />
          <span>Polyboard</span>
          <span className="brand-badge">v2</span>
        </NavLink>
        <nav className="nav-links" aria-label="Main navigation">
          <NavLink to="/" end className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}>
            Screener
          </NavLink>
          <NavLink to="/portfolio" className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}>
            Portfolio
          </NavLink>
          <NavLink to="/journal" className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}>
            Journal &amp; Alerts
          </NavLink>
        </nav>
      </div>

      <div className="topbar-right">
        <button type="button" className="cmd-trigger" onClick={onOpenPalette}>
          <Search size={13} />
          <span>Jump to market…</span>
          <span className="kbd">⌘K</span>
        </button>

        <div style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
          <Wallet size={13} className="muted" />
          <input
            className="wallet-input-sm"
            placeholder="0x… wallet"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") applyWallet();
            }}
            onBlur={applyWallet}
            aria-label="Tracked wallet address"
          />
        </div>

        <span className="status-pill" title="Backend storage & streaming status">
          <span className={`status-dot ${capabilities?.ws_streaming ? "live" : "warn"}`} />
          {capabilities ? `${capabilities.storage_backend.toUpperCase()} · ${capabilities.ws_streaming ? "WS" : "REST"}` : "…"}
        </span>
        {capabilities?.llm_caveats_enabled ? (
          <span className="status-pill" title="AI caveats enabled">
            AI: {capabilities.llm_provider}
          </span>
        ) : (
          <span className="status-pill" title="Deterministic rule linter active (no LLM key configured)">
            Lint 0ms
          </span>
        )}
      </div>
    </header>
  );
}
