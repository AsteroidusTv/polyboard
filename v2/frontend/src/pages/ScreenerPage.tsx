import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  type SortingState,
  useReactTable,
} from "@tanstack/react-table";
import { RefreshCw, Search } from "lucide-react";
import { api, type ScreenerMarket } from "../lib/api";
import { fmtCents, fmtUsd } from "../lib/quant";

const PRESETS = [
  { id: "all", label: "All Liquid" },
  { id: "tight_spread", label: "Tight Spread" },
  { id: "high_turnover", label: "High Turnover" },
  { id: "carry", label: "Carry 85–99¢" },
  { id: "negrisk_arb", label: "NegRisk Σ Yes%" },
];

const col = createColumnHelper<ScreenerMarket>();

export function ScreenerPage() {
  const [preset, setPreset] = useState("all");
  const [query, setQuery] = useState("");
  const [minLiq, setMinLiq] = useState("1000");
  const [rows, setRows] = useState<ScreenerMarket[]>([]);
  const [totalMatched, setTotalMatched] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [sorting, setSorting] = useState<SortingState>([]);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.markets({
        q: query,
        preset,
        limit: 120,
        min_liquidity: Number(minLiq) || 0,
      });
      setRows(res.markets);
      setTotalMatched(res.total_matched);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load markets");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    const t = window.setTimeout(load, query ? 240 : 0);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [preset, query, minLiq]);

  const columns = useMemo(
    () => [
      col.accessor("question", {
        header: "Market",
        cell: (info) => {
          const m = info.row.original;
          return (
            <Link to={`/m/${encodeURIComponent(m.slug)}`}>
              <span className="market-cell-title">{m.question}</span>
              <span className="market-cell-sub">
                <span>{m.category || "Market"}</span>
                {m.neg_risk && m.negrisk_sum_yes_ask != null && (
                  <span className={`badge ${m.negrisk_arb ? "badge-arb" : "badge-info"}`}>
                    Σ {(m.negrisk_sum_yes_ask * 100).toFixed(1)}%
                  </span>
                )}
                {m.rule_risk_level === "high" && <span className="badge badge-high">Rule Risk</span>}
              </span>
            </Link>
          );
        },
      }),
      col.accessor("best_bid", {
        header: "Bid",
        meta: { num: true },
        cell: (i) => <span className="pos">{fmtCents(i.getValue())}</span>,
      }),
      col.accessor("best_ask", {
        header: "Ask",
        meta: { num: true },
        cell: (i) => <span className="neg">{fmtCents(i.getValue())}</span>,
      }),
      col.accessor("spread_bps", {
        header: "Spread",
        meta: { num: true },
        cell: (i) => {
          const v = i.getValue();
          if (v == null) return <span className="muted">—</span>;
          return <span className={v > 300 ? "warn" : "dim"}>{v.toFixed(0)} bps</span>;
        },
      }),
      col.accessor("liquidity", {
        header: "Liquidity",
        meta: { num: true },
        cell: (i) => fmtUsd(i.getValue(), true),
      }),
      col.accessor("volume_24h", {
        header: "24h Vol",
        meta: { num: true },
        cell: (i) => fmtUsd(i.getValue(), true),
      }),
      col.accessor("vol_liq_ratio", {
        header: "Vol/Liq",
        meta: { num: true },
        cell: (i) => (i.getValue() != null ? `${i.getValue()!.toFixed(2)}×` : "—"),
      }),
      col.accessor("implied_apr_pct", {
        header: "Carry APR",
        meta: { num: true },
        cell: (i) => {
          const v = i.getValue();
          return v != null ? <span className={v > 20 ? "pos" : "dim"}>{v.toFixed(1)}%</span> : "—";
        },
      }),
      col.accessor("days_to_end", {
        header: "TTM",
        meta: { num: true },
        cell: (i) => {
          const d = i.getValue();
          if (d == null) return "—";
          return d < 1 ? `${Math.max(1, Math.round(d * 24))}h` : `${d.toFixed(0)}d`;
        },
      }),
    ],
    [],
  );

  const table = useReactTable({
    data: rows,
    columns,
    state: { sorting },
    onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
  });

  return (
    <div>
      <div className="toolbar">
        <div className="toolbar-group">
          {PRESETS.map((p) => (
            <button key={p.id} type="button" className={`chip${preset === p.id ? " active" : ""}`} onClick={() => setPreset(p.id)}>
              {p.label}
            </button>
          ))}
        </div>

        <div className="toolbar-group">
          <div style={{ position: "relative", display: "inline-flex", alignItems: "center" }}>
            <Search size={13} className="muted" style={{ position: "absolute", left: 8, pointerEvents: "none" }} />
            <input
              className="input"
              style={{ paddingLeft: 26, width: 260 }}
              placeholder="Search or paste URL (BTC: 100k OK)…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
          <label className="dim" style={{ fontSize: 11, display: "inline-flex", alignItems: "center", gap: 4 }}>
            Min Liq $
            <input
              className="input mono"
              style={{ width: 82 }}
              value={minLiq}
              onChange={(e) => setMinLiq(e.target.value)}
            />
          </label>
          <button type="button" className="btn" onClick={load} disabled={loading}>
            <RefreshCw size={12} />
            Refresh
          </button>
        </div>
      </div>

      {error && <div className="banner banner-error">{error}</div>}

      <div className="panel">
        <div className="panel-header">
          <h1 className="panel-title">Market Screener</h1>
          <span className="muted mono" style={{ fontSize: 11 }}>
            Showing {rows.length} of {totalMatched} matched markets
          </span>
        </div>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              {table.getHeaderGroups().map((hg) => (
                <tr key={hg.id}>
                  {hg.headers.map((header) => {
                    const isNum = (header.column.columnDef.meta as { num?: boolean } | undefined)?.num;
                    const sorted = header.column.getIsSorted();
                    return (
                      <th key={header.id} className={isNum ? "num" : undefined} onClick={header.column.getToggleSortingHandler()}>
                        {flexRender(header.column.columnDef.header, header.getContext())}
                        {sorted === "asc" ? " ↑" : sorted === "desc" ? " ↓" : ""}
                      </th>
                    );
                  })}
                </tr>
              ))}
            </thead>
            <tbody>
              {loading && (
                <tr>
                  <td colSpan={9} className="muted" style={{ textAlign: "center", padding: 24 }}>
                    Loading live Polymarket books…
                  </td>
                </tr>
              )}
              {!loading && rows.length === 0 && (
                <tr>
                  <td colSpan={9} className="muted" style={{ textAlign: "center", padding: 24 }}>
                    No markets matched your filter.
                  </td>
                </tr>
              )}
              {!loading &&
                table.getRowModel().rows.map((row) => (
                  <tr key={row.id}>
                    {row.getVisibleCells().map((cell) => {
                      const isNum = (cell.column.columnDef.meta as { num?: boolean } | undefined)?.num;
                      return (
                        <td key={cell.id} className={isNum ? "num" : undefined}>
                          {flexRender(cell.column.columnDef.cell, cell.getContext())}
                        </td>
                      );
                    })}
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
