import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, type ScreenerMarket } from "../lib/api";
import { fmtCents, fmtUsd } from "../lib/quant";

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
}

export function CommandPalette({ open, onClose }: CommandPaletteProps) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<ScreenerMarket[]>([]);
  const [loading, setLoading] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const navigate = useNavigate();

  useEffect(() => {
    if (!open) return;
    setQuery("");
    const t = window.setTimeout(() => inputRef.current?.focus(), 20);
    return () => window.clearTimeout(t);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    let active = true;
    setLoading(true);
    const timer = window.setTimeout(() => {
      api
        .markets({ q: query, limit: 12 })
        .then((res) => {
          if (active) setResults(res.markets);
        })
        .catch(() => {
          if (active) setResults([]);
        })
        .finally(() => {
          if (active) setLoading(false);
        });
    }, 180);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [open, query]);

  if (!open) return null;

  const go = (slug: string) => {
    onClose();
    navigate(`/m/${encodeURIComponent(slug)}`);
  };

  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="cmd-dialog" role="dialog" aria-modal="true" aria-label="Jump to market">
        <input
          ref={inputRef}
          className="cmd-input"
          placeholder="Search markets or paste a polymarket.com URL (e.g. BTC: 100k)…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Escape") onClose();
            if (e.key === "Enter" && results[0]) go(results[0].slug);
          }}
        />
        <div className="cmd-list">
          {loading && <div className="panel-body muted">Searching live markets…</div>}
          {!loading && results.length === 0 && <div className="panel-body muted">No matching active markets found.</div>}
          {!loading &&
            results.map((m) => (
              <button key={m.slug} type="button" className="cmd-item" onClick={() => go(m.slug)}>
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontWeight: 500, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                    {m.question}
                  </div>
                  <div className="muted" style={{ fontSize: 11 }}>
                    {m.event_title} · Liq {fmtUsd(m.liquidity, true)}
                    {m.spread_bps != null ? ` · Spread ${m.spread_bps} bps` : ""}
                  </div>
                </div>
                <div className="mono" style={{ fontWeight: 600 }}>
                  {fmtCents(m.best_ask ?? m.mid_price)}
                </div>
              </button>
            ))}
        </div>
      </div>
    </div>
  );
}
