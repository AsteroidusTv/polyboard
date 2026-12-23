export interface Capabilities {
  version: string;
  storage_backend: string;
  redis_enabled: boolean;
  ws_streaming: boolean;
  rules_linter: boolean;
  deterministic_risk_cards: boolean;
  llm_caveats_enabled: boolean;
  llm_provider: string | null;
  llm_model: string | null;
}

export interface ScreenerMarket {
  slug: string;
  event_slug: string;
  event_title: string;
  category: string;
  question: string;
  group_item_title: string;
  yes_token_id: string;
  no_token_id: string;
  best_bid: number | null;
  best_ask: number | null;
  mid_price: number | null;
  spread_bps: number | null;
  liquidity: number;
  volume_24h: number;
  vol_liq_ratio: number | null;
  end_date: string;
  days_to_end: number | null;
  implied_apr_pct: number | null;
  neg_risk: boolean;
  negrisk_sum_yes_ask: number | null;
  negrisk_arb: boolean;
  negrisk_overround_bps: number | null;
  fee_known: boolean;
  fees_enabled: boolean | null;
  rule_risk_level: "low" | "medium" | "high";
  rule_flag_count: number;
  image: string;
}

export interface BookLevel {
  price: number;
  size: number;
}

export interface OrderbookSnapshot {
  token_id: string;
  bids: BookLevel[];
  asks: BookLevel[];
  best_bid: number | null;
  best_ask: number | null;
  mid_price: number | null;
  spread_bps: number | null;
  min_order_size?: number;
  tick_size?: number;
  timestamp?: string | null;
  received_at?: number;
  source?: string;
}

export interface RuleFlag {
  code: string;
  severity: "low" | "medium" | "high";
  title: string;
  quote: string;
  explanation: string;
}

export interface RulesLint {
  risk_level: "low" | "medium" | "high";
  flag_count: number;
  flags: RuleFlag[];
  clarifications: string[];
  full_rules_chars: number;
  resolution_source: string;
  end_date: string;
  updated_at: string;
}

export interface NegRiskSummary {
  outcome_count: number;
  is_multi_outcome: boolean;
  sum_yes_mid: number | null;
  sum_yes_ask: number | null;
  sum_yes_bid: number | null;
  overround_bps: number | null;
  arb_opportunity: boolean;
  vig_warning: boolean;
}

export interface SiblingMarket {
  slug: string;
  question: string;
  group_item_title: string;
  best_bid: number | null;
  best_ask: number | null;
  mid_price: number | null;
  spread_bps: number | null;
  liquidity: number;
  volume_24h: number;
  closed: boolean;
  yes_token_id: string;
}

export interface PricePoint {
  t: number;
  p: number;
}

export interface FeeInfo {
  fee_known: boolean;
  fees_enabled: boolean | null;
  rate: number | null;
  exponent: number | null;
}

export interface MarketDossier {
  market: {
    slug: string;
    event_slug: string;
    event_title: string;
    category: string;
    condition_id: string;
    question: string;
    description: string;
    resolution_source: string;
    uma_resolution_status: string;
    end_date: string;
    updated_at: string;
    outcomes: string[];
    yes_token_id: string;
    no_token_id: string;
    best_bid: number | null;
    best_ask: number | null;
    mid_price: number | null;
    spread_bps: number | null;
    liquidity: number;
    volume_24h: number;
    neg_risk: boolean;
    closed: boolean;
    accepting_orders: boolean;
    trading: {
      feesEnabled?: boolean | null;
      feeSchedule?: { rate?: number | string | null; exponent?: number | string | null } | null;
      orderMinSize?: number | null;
      orderPriceMinTickSize?: number | null;
    };
    fee: FeeInfo;
    days_to_end: number | null;
    net_return_pct: number | null;
    implied_apr_pct: number | null;
  };
  orderbooks: {
    yes: OrderbookSnapshot | null;
    no: OrderbookSnapshot | null;
  };
  history: PricePoint[];
  rules_lint: RulesLint;
  negrisk: NegRiskSummary;
  siblings: SiblingMarket[];
}

export interface AiCaveatResponse {
  status: string;
  cached: boolean;
  rules_hash: string;
  provider: string | null;
  model: string | null;
  caveats: { title: string; quote: string; consequence: string }[];
  message?: string;
}

export interface OpenPosition {
  token_id: string;
  slug: string;
  event_slug: string;
  title: string;
  outcome: string;
  size: number;
  avg_price: number | null;
  current_price: number | null;
  cost_usdc: number | null;
  value_usdc: number | null;
  unrealized_pnl: number | null;
  redeemable: boolean;
  redeemed_usdc: number;
}

export interface TradeRow {
  timestamp: number;
  type: string;
  side: string;
  title: string;
  outcome: string;
  slug: string;
  event_slug: string;
  token_id: string;
  size: number | null;
  price: number | null;
  gross_usdc: number | null;
  fee_usdc: number | null;
  tx_hash: string;
}

export interface PortfolioResponse {
  wallet: string;
  kpis: {
    open_value_usdc: number;
    claimable_usdc: number;
    total_positions_value_usdc: number;
    open_cost_usdc: number;
    unrealized_gross_pnl: number;
    realized_gross_pnl: number;
    fees_paid_usdc: number | null;
    realized_net_pnl: number | null;
    priced_positions: number;
    total_open_positions: number;
    win_rate_pct: number | null;
    profit_factor: number | null;
    wins: number;
    losses: number;
    activity_truncated: boolean;
  };
  open_positions: OpenPosition[];
  event_exposure: { event_slug: string; title: string; value_usdc: number; positions: number; pct_of_equity: number }[];
  recent_trades: TradeRow[];
}

export interface JournalEntry {
  id: string;
  market_slug: string;
  market_question: string;
  outcome: string;
  fair_prob: number;
  market_price: number;
  edge_pp: number;
  stake_usdc: number | null;
  invalidation_rule: string;
  notes: string;
  resolved_outcome: number | null;
  brier_score: number | null;
  created_at: string;
}

export interface AlertItem {
  id: string;
  market_slug: string;
  market_question: string;
  token_id: string;
  outcome: string;
  condition: "above" | "below";
  target_price: number;
  source: "ask" | "bid" | "mid";
  enabled: boolean;
  created_at: string;
}

export interface SavedWallet {
  address: string;
  label: string;
  created_at: string;
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const err = await resp.json();
      if (err?.detail) detail = String(err.detail);
    } catch {
      /* ignore non-JSON error body */
    }
    throw new Error(detail);
  }
  return resp.json() as Promise<T>;
}

export const api = {
  capabilities: () => req<Capabilities>("/api/capabilities"),
  markets: (params: { q?: string; preset?: string; limit?: number; min_liquidity?: number; max_spread_bps?: number }) => {
    const qs = new URLSearchParams();
    if (params.q) qs.set("q", params.q);
    if (params.preset) qs.set("preset", params.preset);
    if (params.limit) qs.set("limit", String(params.limit));
    if (params.min_liquidity) qs.set("min_liquidity", String(params.min_liquidity));
    if (params.max_spread_bps != null) qs.set("max_spread_bps", String(params.max_spread_bps));
    return req<{ count: number; total_matched: number; preset: string; markets: ScreenerMarket[] }>(`/api/markets?${qs}`);
  },
  dossier: (slug: string, interval = "1w") => req<MarketDossier>(`/api/markets/${encodeURIComponent(slug)}/dossier?interval=${encodeURIComponent(interval)}`),
  history: (slug: string, interval: string, outcome: "yes" | "no" = "yes") =>
    req<{ history: PricePoint[] }>(`/api/markets/${encodeURIComponent(slug)}/history?interval=${encodeURIComponent(interval)}&outcome=${outcome}`),
  aiCaveats: (slug: string) => req<AiCaveatResponse>(`/api/markets/${encodeURIComponent(slug)}/ai-caveats`, { method: "POST" }),
  portfolio: (wallet: string) => req<PortfolioResponse>(`/api/portfolio?wallet=${encodeURIComponent(wallet)}`),
  journalList: () => req<{ entries: JournalEntry[] }>("/api/journal"),
  journalCreate: (body: Omit<JournalEntry, "id" | "edge_pp" | "brier_score" | "created_at">) =>
    req<JournalEntry>("/api/journal", { method: "POST", body: JSON.stringify(body) }),
  journalDelete: (id: string) => req<{ deleted: string }>(`/api/journal/${encodeURIComponent(id)}`, { method: "DELETE" }),
  alertsList: () => req<{ alerts: AlertItem[] }>("/api/alerts"),
  alertsCreate: (body: Omit<AlertItem, "id" | "enabled" | "created_at">) =>
    req<AlertItem>("/api/alerts", { method: "POST", body: JSON.stringify(body) }),
  alertsDelete: (id: string) => req<{ deleted: string }>(`/api/alerts/${encodeURIComponent(id)}`, { method: "DELETE" }),
  walletsList: () => req<{ wallets: SavedWallet[] }>("/api/wallets"),
  walletsSave: (address: string, label: string) => req<SavedWallet>("/api/wallets", { method: "POST", body: JSON.stringify({ address, label }) }),
  walletsDelete: (address: string) => req<{ deleted: string }>(`/api/wallets/${encodeURIComponent(address)}`, { method: "DELETE" }),
};
