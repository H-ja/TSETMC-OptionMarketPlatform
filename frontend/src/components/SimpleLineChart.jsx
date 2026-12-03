import React, { useMemo, useState } from 'react';
import { formatNumber } from '../utils/formatters';
import { Num } from './TerminalUi';

export default function SimpleLineChart({
  data = [],
  xKey = 'x',
  xFormatter = (v) => String(v),
  series = [],
  height = 240,
  yFormatter = (v) => formatNumber(v, 1),
}) {
  const [hoverIdx, setHoverIdx] = useState(null);
  const width = 720;
  const pad = { top: 18, right: 20, bottom: 32, left: 60 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  const geom = useMemo(() => {
    if (!data || data.length < 2 || !series.length) return null;
    const ys = [];
    data.forEach((row) => {
      series.forEach((s) => {
        const val = row[s.key];
        if (val !== null && val !== undefined && !Number.isNaN(Number(val))) {
          ys.push(Number(val));
        }
      });
    });
    if (ys.length < 2) return null;
    let minY = Math.min(...ys);
    let maxY = Math.max(...ys);
    if (Math.abs(maxY - minY) < 1e-6) {
      minY -= 1;
      maxY += 1;
    } else {
      const margin = (maxY - minY) * 0.12;
      minY -= margin;
      maxY += margin;
    }

    const scaleX = (idx) => pad.left + (idx / Math.max(1, data.length - 1)) * plotW;
    const scaleY = (y) => pad.top + (1 - (y - minY) / Math.max(1e-6, maxY - minY)) * plotH;

    const paths = series.map((s) => {
      let d = '';
      data.forEach((row, idx) => {
        const val = row[s.key];
        if (val === null || val === undefined || Number.isNaN(Number(val))) return;
        const cmd = d === '' ? 'M' : 'L';
        d += `${cmd} ${scaleX(idx).toFixed(2)} ${scaleY(Number(val)).toFixed(2)} `;
      });
      return { ...s, d: d.trim() };
    });

    const yTicks = [0, 0.5, 1].map((t) => minY + t * (maxY - minY));
    const xIdxTicks = Array.from(
      new Set([0, Math.floor((data.length - 1) * 0.33), Math.floor((data.length - 1) * 0.66), data.length - 1])
    );

    return { scaleX, scaleY, paths, yTicks, xIdxTicks };
  }, [data, series, height]);

  if (!geom) {
    return (
      <div className="h-[220px] flex items-center justify-center text-xs text-slate-500">
        داده کافی برای رسم نمودار وجود ندارد
      </div>
    );
  }

  const active = hoverIdx !== null && data[hoverIdx] ? data[hoverIdx] : null;

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
        <div className="flex flex-wrap items-center gap-3">
          {series.map((s) => (
            <span key={s.key} className="inline-flex items-center gap-1.5 text-slate-600 dark:text-slate-300">
              <span className="w-3 h-0.5 inline-block" style={{ backgroundColor: s.color || '#10b981' }} />
              {s.label}
            </span>
          ))}
        </div>
        {active && (
          <div className="flex flex-wrap items-center gap-3 bg-slate-100 dark:bg-slate-800/80 px-2.5 py-1 rounded-lg">
            <span>
              <Num>{xFormatter(active[xKey])}</Num>
            </span>
            {series.map((s) =>
              active[s.key] !== null && active[s.key] !== undefined ? (
                <span key={s.key} style={{ color: s.color || '#10b981' }}>
                  {s.label}: <Num className="font-bold">{yFormatter(active[s.key])}</Num>
                </span>
              ) : null
            )}
          </div>
        )}
      </div>

      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="w-full h-auto select-none rounded-xl bg-slate-50 dark:bg-slate-950/60 border border-slate-200 dark:border-slate-800"
        onMouseMove={(e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          const relX = ((e.clientX - rect.left) / rect.width) * width;
          const idx = Math.round(((relX - pad.left) / plotW) * (data.length - 1));
          setHoverIdx(Math.max(0, Math.min(data.length - 1, idx)));
        }}
        onMouseLeave={() => setHoverIdx(null)}
      >
        {geom.yTicks.map((yv, i) => (
          <g key={`gy-${i}`}>
            <line
              x1={pad.left}
              x2={pad.left + plotW}
              y1={geom.scaleY(yv)}
              y2={geom.scaleY(yv)}
              stroke="#334155"
              strokeOpacity={0.25}
            />
            <text
              x={pad.left - 8}
              y={geom.scaleY(yv) + 3}
              textAnchor="end"
              fontSize="10"
              fill="#94a3b8"
              fontFamily="JetBrains Mono, monospace"
            >
              {yFormatter(yv)}
            </text>
          </g>
        ))}

        {geom.paths.map((p) => (
          <path key={p.key} d={p.d} fill="none" stroke={p.color || '#10b981'} strokeWidth={2} />
        ))}

        {geom.xIdxTicks.map((idx) => (
          <text
            key={`gx-${idx}`}
            x={geom.scaleX(idx)}
            y={height - 10}
            textAnchor="middle"
            fontSize="10"
            fill="#94a3b8"
            fontFamily="JetBrains Mono, monospace"
          >
            {xFormatter(data[idx][xKey])}
          </text>
        ))}

        {active && hoverIdx !== null && (
          <line
            x1={geom.scaleX(hoverIdx)}
            x2={geom.scaleX(hoverIdx)}
            y1={pad.top}
            y2={pad.top + plotH}
            stroke="#94a3b8"
            strokeWidth={1}
            strokeDasharray="3 3"
          />
        )}
      </svg>
    </div>
  );
}
