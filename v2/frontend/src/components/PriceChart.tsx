import { useEffect, useRef } from "react";
import { AreaSeries, ColorType, createChart, type UTCTimestamp } from "lightweight-charts";
import type { PricePoint } from "../lib/api";

interface PriceChartProps {
  points: PricePoint[];
  interval: string;
  onIntervalChange: (next: string) => void;
}

const INTERVALS = ["1h", "6h", "1d", "1w", "1m", "max"];

export function PriceChart({ points, interval, onIntervalChange }: PriceChartProps) {
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const chart = createChart(el, {
      layout: {
        background: { type: ColorType.Solid, color: "#0f141c" },
        textColor: "#93a4bc",
        fontFamily: '"JetBrains Mono", ui-monospace, monospace',
        fontSize: 11,
      },
      grid: {
        vertLines: { color: "rgba(35, 47, 66, 0.45)" },
        horzLines: { color: "rgba(35, 47, 66, 0.45)" },
      },
      rightPriceScale: {
        borderColor: "#232f42",
        scaleMargins: { top: 0.1, bottom: 0.1 },
      },
      timeScale: {
        borderColor: "#232f42",
        timeVisible: interval === "1h" || interval === "6h" || interval === "1d",
      },
      crosshair: {
        vertLine: { color: "#3b82f6", labelBackgroundColor: "#1b2432" },
        horzLine: { color: "#3b82f6", labelBackgroundColor: "#1b2432" },
      },
      height: 290,
      width: el.clientWidth || 640,
    });

    const series = chart.addSeries(AreaSeries, {
      lineColor: "#3b82f6",
      topColor: "rgba(59, 130, 246, 0.28)",
      bottomColor: "rgba(59, 130, 246, 0.01)",
      lineWidth: 2,
      priceFormat: {
        type: "custom",
        formatter: (price: number) => `${(price * 100).toFixed(1)}¢`,
      },
    });

    if (points.length > 0) {
      series.setData(points.map((pt) => ({ time: pt.t as UTCTimestamp, value: pt.p })));
      chart.timeScale().fitContent();
    }

    const observer = new ResizeObserver((entries) => {
      for (const entry of entries) {
        if (entry.contentRect.width > 0) {
          chart.applyOptions({ width: entry.contentRect.width });
        }
      }
    });
    observer.observe(el);

    return () => {
      observer.disconnect();
      chart.remove();
    };
  }, [points, interval]);

  return (
    <div className="panel">
      <div className="panel-header">
        <h2 className="panel-title">YES Price History</h2>
        <div className="toolbar-group">
          {INTERVALS.map((iv) => (
            <button
              key={iv}
              type="button"
              className={`chip${interval === iv ? " active" : ""}`}
              style={{ padding: "2px 8px", fontSize: 11 }}
              onClick={() => onIntervalChange(iv)}
            >
              {iv.toUpperCase()}
            </button>
          ))}
        </div>
      </div>
      <div className="panel-body" style={{ padding: 6 }}>
        {points.length < 2 ? (
          <div style={{ height: 290, display: "flex", alignItems: "center", justifyContent: "center" }} className="muted">
            Insufficient historical points for this range.
          </div>
        ) : (
          <div ref={containerRef} style={{ width: "100%", height: 290 }} />
        )}
      </div>
    </div>
  );
}
