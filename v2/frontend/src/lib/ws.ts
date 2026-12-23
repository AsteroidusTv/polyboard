import { useEffect, useState } from "react";
import type { OrderbookSnapshot } from "./api";

export interface LiveBookState {
  book: OrderbookSnapshot | null;
  connected: boolean;
  ageSeconds: number | null;
}

export function useMarketBook(tokenId: string | undefined, initial: OrderbookSnapshot | null): LiveBookState {
  const [book, setBook] = useState<OrderbookSnapshot | null>(initial);
  const [connected, setConnected] = useState(false);
  const [lastUpdatedMs, setLastUpdatedMs] = useState<number | null>(initial ? Date.now() : null);
  const [nowMs, setNowMs] = useState<number>(() => Date.now());

  useEffect(() => {
    setBook(initial);
    setLastUpdatedMs(initial ? Date.now() : null);
  }, [tokenId, initial]);

  useEffect(() => {
    if (!tokenId) return;
    let closed = false;
    let retryTimer: number | undefined;
    let socket: WebSocket | null = null;
    let attempt = 0;

    const connect = () => {
      if (closed) return;
      const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
      const url = `${proto}//${window.location.host}/ws/market/${encodeURIComponent(tokenId)}`;
      socket = new WebSocket(url);

      socket.onopen = () => {
        if (!closed) {
          attempt = 0;
          setConnected(true);
        }
      };

      socket.onmessage = (ev) => {
        if (closed) return;
        try {
          const msg = JSON.parse(ev.data);
          if (msg?.type === "heartbeat") return;
          if (msg && Array.isArray(msg.bids) && Array.isArray(msg.asks)) {
            setBook(msg as OrderbookSnapshot);
            setLastUpdatedMs(Date.now());
          }
        } catch {
          /* ignore malformed WS frame */
        }
      };

      socket.onclose = () => {
        if (closed) return;
        setConnected(false);
        const delay = Math.min(10_000, 500 * 2 ** Math.min(attempt, 4));
        attempt += 1;
        retryTimer = window.setTimeout(connect, delay);
      };

      socket.onerror = () => {
        socket?.close();
      };
    };

    connect();
    return () => {
      closed = true;
      setConnected(false);
      if (retryTimer) window.clearTimeout(retryTimer);
      socket?.close();
    };
  }, [tokenId]);

  useEffect(() => {
    const id = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, []);

  const ageSeconds = lastUpdatedMs ? Math.max(0, (nowMs - lastUpdatedMs) / 1000) : null;
  return { book, connected, ageSeconds };
}
