import React, { useMemo, useState } from 'react';
import { formatNumber, formatPercent } from '../utils/formatters';
import { Num } from './TerminalUi';

export default function PayoffChart({ curve = [], spotPrice = 0, breakEvens = [], strikes = [] }) {
  const [hoverIdx, setHoverIdx] = useState(null);

  const width = 820;
  const height = 340;
  const pad = { top: 24, right: 24, bottom: 38, left: 78 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  const geometry = useMemo(() => {
    if (!curve || curve.length < 2) return null;
    const xs = curve.map((p) => Number(p.spot));
    const allYs = curve.flatMap((p) =>
      p.theoretical_pnl !== null && p.theoretical_pnl !== undefined
        ? [Number(p.expiration_pnl), Number(p.theoretical_pnl)]
        : [Number(p.expiration_pnl)]
    );
    allYs.push(0);

    const minX = Math.min(...xs);
    const maxX = Math.max(...xs);
    let minY = Math.min(...allYs);
    let maxY = Math.max(...allYs);
    const padY = Math.max((maxY - minY) * 0.12, 100);
    minY -= padY;
    maxY += padY;

    const scaleX = (x) => pad.left + ((x - minX) / Math.max(1e-6, maxX - minX)) * plotW;
    const scaleY = (y) => pad.top + (1 - (y - minY) / Math.max(1e-6, maxY - minY)) * plotH;
    const zeroY = scaleY(0);

    const expPath = curve
      .map((p, idx) => `${idx === 0 ? 'M' : 'L'} ${scaleX(p.spot).toFixed(2)} ${scaleY(p.expiration_pnl).toFixed(2)}`)
      .join(' ');

    const hasTheo = curve.every((p) => p.theoretical_pnl !== null && p.theoretical_pnl !== undefined);
    const theoPath = hasTheo
      ? curve
          .map((p, idx) => `${idx === 0 ? 'M' : 'L'} ${scaleX(p.spot).toFixed(2)} ${scaleY(p.theoretical_pnl).toFixed(2)}`)
          .join(' ')
      : '';

    const areaPos = `${expPath} L ${scaleX(xs[xs.length - 1]).toFixed(2)} ${zeroY.toFixed(2)} L ${scaleX(xs[0]).toFixed(2)} ${zeroY.toFixed(2)} Z`;

    const yTicks = [minY, minY + (maxY - minY) * 0.25, 0, minY + (maxY - minY) * 0.75, maxY].filter(
      (v, i, arr) => arr.findIndex((o) => Math.abs(o - v) < (maxY - minY) * 0.04) === i
    );
    const xTicks = [0, 0.25, 0.5, 0.75, 1].map((t) => minX + t * (maxX - minX));

    return { minX, maxX, minY, maxY, scaleX, scaleY, zeroY, expPath, theoPath, areaPos, yTicks, xTicks, hasTheo };
  }, [curve]);

  if (!geometry) {
    return (
      <div className="h-[320px] flex items-center justify-center text-xs text-slate-500">
        داده‌ای برای ترسیم نمودار بازدهی وجود ندارد
      </div>
    );
  }

  const activePoint = hoverIdx !== null && curve[hoverIdx] ? curve[hoverIdx] : null;

  const handleMouseMove = (e) => {
    const svg = e.currentTarget;
    const rect = svg.getBoundingClientRect();
    const relX = ((e.clientX - rect.left) / rect.width) * width;
    const targetSpot =
      geometry.minX + ((relX - pad.left) / plotW) * (geometry.maxX - geometry.minX);
    let best = 0;
    let bestDist = Infinity;
    for (let i = 0; i < curve.length; i += 1) {
      const d = Math.abs(curve[i].spot - targetSpot);
      if (d < bestDist) {
        bestDist = d;
        best = i;
      }
    }
    setHoverIdx(best);
  };

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] px-1">
        <div className="flex items-center gap-4">
          <span className="inline-flex items-center gap-1.5 text-slate-600 dark:text-slate-300">
            <span className="w-3 h-0.5 bg-emerald-500 inline-block" /> سود/زیان در سررسید
          </span>
          {geometry.hasTheo && (
            <span className="inline-flex items-center gap-1.5 text-sky-500">
              <span className="w-3 h-0.5 border-t border-dashed border-sky-400 inline-block" /> منحنی نظری فعلی (BSM)
            </span>
          )}
          <span className="inline-flex items-center gap-1.5 text-amber-500">
            <span className="w-2 h-2 rounded-full bg-amber-400 inline-block" /> نقطه سربه‌سر
          </span>
        </div>
        {activePoint ? (
          <div className="flex flex-wrap items-center gap-3 bg-slate-100 dark:bg-slate-800/80 px-2.5 py-1 rounded-lg">
            <span>
              قیمت سهم: <Num className="font-semibold">{formatNumber(activePoint.spot, 0)}</Num>
            </span>
            <span className={activePoint.expiration_pnl >= 0 ? 'text-emerald-500' : 'text-rose-500'}>
              سررسید: <Num className="font-bold">{formatNumber(activePoint.expiration_pnl, 0)}</Num>
            </span>
            {activePoint.theoretical_pnl !== null && (
              <span className="text-sky-500">
                نظری: <Num className="font-semibold">{formatNumber(activePoint.theoretical_pnl, 0)}</Num>
              </span>
            )}
            {activePoint.roi_pct !== null && (
              <span className="text-slate-500">
                بازده: <Num>{formatPercent(activePoint.roi_pct, 1)}</Num>
              </span>
            )}
          </div>
        ) : (
          <span className="text-slate-400">نشانگر ماوس را روی نمودار حرکت دهید</span>
        )}
      </div>

      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="w-full h-auto select-none overflow-visible rounded-xl bg-slate-50 dark:bg-slate-950/60 border border-slate-200 dark:border-slate-800"
        onMouseMove={handleMouseMove}
        onMouseLeave={() => setHoverIdx(null)}
      >
        <defs>
          <clipPath id="payoff-clip-pos">
            <rect x={pad.left} y={pad.top} width={plotW} height={Math.max(0, geometry.zeroY - pad.top)} />
          </clipPath>
          <clipPath id="payoff-clip-neg">
            <rect
              x={pad.left}
              y={geometry.zeroY}
              width={plotW}
              height={Math.max(0, pad.top + plotH - geometry.zeroY)}
            />
          </clipPath>
        </defs>

        {/* Horizontal grid lines */}
        {geometry.yTicks.map((yVal, i) => {
          const py = geometry.scaleY(yVal);
          const isZero = Math.abs(yVal) < 1e-3;
          return (
            <g key={`y-${i}`}>
              <line
                x1={pad.left}
                x2={pad.left + plotW}
                y1={py}
                y2={py}
                stroke={isZero ? '#64748b' : '#334155'}
                strokeOpacity={isZero ? 0.75 : 0.25}
                strokeWidth={isZero ? 1.3 : 1}
                strokeDasharray={isZero ? '4 4' : undefined}
              />
              <text
                x={pad.left - 8}
                y={py + 3}
                textAnchor="end"
                fontSize="10"
                fill="#94a3b8"
                fontFamily="JetBrains Mono, monospace"
              >
                {formatNumber(yVal, 0)}
              </text>
            </g>
          );
        })}

        {/* Vertical strike guides */}
        {strikes.map((k, idx) => {
          if (k < geometry.minX || k > geometry.maxX) return null;
          const kx = geometry.scaleX(k);
          return (
            <line
              key={`k-${idx}`}
              x1={kx}
              x2={kx}
              y1={pad.top}
              y2={pad.top + plotH}
              stroke="#475569"
              strokeOpacity={0.25}
              strokeDasharray="2 4"
            />
          );
        })}

        {/* Current Spot vertical line */}
        {spotPrice >= geometry.minX && spotPrice <= geometry.maxX && (
          <g>
            <line
              x1={geometry.scaleX(spotPrice)}
              x2={geometry.scaleX(spotPrice)}
              y1={pad.top}
              y2={pad.top + plotH}
              stroke="#38bdf8"
              strokeOpacity={0.85}
              strokeDasharray="5 4"
              strokeWidth={1.4}
            />
            <text
              x={geometry.scaleX(spotPrice)}
              y={pad.top - 7}
              textAnchor="middle"
              fontSize="10"
              fill="#38bdf8"
              fontFamily="JetBrains Mono, monospace"
            >
              Spot: {formatNumber(spotPrice, 0)}
            </text>
          </g>
        )}

        {/* Green/Red Payoff Areas */}
        <path d={geometry.areaPos} fill="rgba(16, 185, 129, 0.16)" clipPath="url(#payoff-clip-pos)" />
        <path d={geometry.areaPos} fill="rgba(244, 63, 94, 0.18)" clipPath="url(#payoff-clip-neg)" />

        {/* Colored Expiration Curve */}
        <path
          d={geometry.expPath}
          fill="none"
          stroke="#10b981"
          strokeWidth={2.4}
          clipPath="url(#payoff-clip-pos)"
        />
        <path
          d={geometry.expPath}
          fill="none"
          stroke="#f43f5e"
          strokeWidth={2.4}
          clipPath="url(#payoff-clip-neg)"
        />

        {/* Pre-expiration Theoretical Curve */}
        {geometry.hasTheo && (
          <path
            d={geometry.theoPath}
            fill="none"
            stroke="#38bdf8"
            strokeWidth={1.8}
            strokeDasharray="5 3"
          />
        )}

        {/* Break-even Markers */}
        {breakEvens.map((be, idx) => {
          if (be < geometry.minX || be > geometry.maxX) return null;
          const bx = geometry.scaleX(be);
          return (
            <g key={`be-${idx}`}>
              <circle cx={bx} cy={geometry.zeroY} r={4.5} fill="#f59e0b" stroke="#0f172a" strokeWidth={1.5} />
              <text
                x={bx}
                y={geometry.zeroY - 9}
                textAnchor="middle"
                fontSize="10"
                fill="#f59e0b"
                fontFamily="JetBrains Mono, monospace"
              >
                BE {formatNumber(be, 0)}
              </text>
            </g>
          );
        })}

        {/* X Axis labels */}
        {geometry.xTicks.map((xVal, i) => (
          <text
            key={`x-${i}`}
            x={geometry.scaleX(xVal)}
            y={height - 12}
            textAnchor="middle"
            fontSize="10"
            fill="#94a3b8"
            fontFamily="JetBrains Mono, monospace"
          >
            {formatNumber(xVal, 0)}
          </text>
        ))}

        {/* Interactive Hover Crosshair */}
        {activePoint && (
          <g>
            <line
              x1={geometry.scaleX(activePoint.spot)}
              x2={geometry.scaleX(activePoint.spot)}
              y1={pad.top}
              y2={pad.top + plotH}
              stroke="#94a3b8"
              strokeWidth={1}
              strokeDasharray="3 3"
            />
            <circle
              cx={geometry.scaleX(activePoint.spot)}
              cy={geometry.scaleY(activePoint.expiration_pnl)}
              r={5}
              fill={activePoint.expiration_pnl >= 0 ? '#10b981' : '#f43f5e'}
              stroke="#ffffff"
              strokeWidth={1.5}
            />
            {activePoint.theoretical_pnl !== null && (
              <circle
                cx={geometry.scaleX(activePoint.spot)}
                cy={geometry.scaleY(activePoint.theoretical_pnl)}
                r={4}
                fill="#38bdf8"
                stroke="#ffffff"
                strokeWidth={1.2}
              />
            )}
          </g>
        )}
      </svg>
    </div>
  );
}
