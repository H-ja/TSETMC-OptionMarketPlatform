import React from 'react';
import { AlertTriangle } from './Icons';

export function Num({ children, className = '' }) {
  return (
    <span dir="ltr" className={`font-mono tabular-nums inline-block ${className}`}>
      {children}
    </span>
  );
}

export function KpiCard({ title, value, subtext, tone = 'default', icon: Icon }) {
  const toneRing =
    tone === 'positive'
      ? 'border-emerald-500/30 bg-emerald-500/5'
      : tone === 'negative'
        ? 'border-rose-500/30 bg-rose-500/5'
        : tone === 'accent'
          ? 'border-sky-500/30 bg-sky-500/5'
          : 'border-slate-200 dark:border-white/10 bg-white dark:bg-[#0D1117]';

  const valueTone =
    tone === 'positive'
      ? 'text-emerald-600 dark:text-[#00D4AA]'
      : tone === 'negative'
        ? 'text-rose-600 dark:text-[#FF4D6A]'
        : tone === 'accent'
          ? 'text-sky-600 dark:text-sky-400'
          : 'text-slate-900 dark:text-slate-100';

  return (
    <div className={`rounded-md border px-3.5 py-2.5 shadow-sm ${toneRing}`}>
      <div className="flex items-center justify-between gap-2 text-xs font-medium text-slate-500 dark:text-[#7D899B]">
        <span>{title}</span>
        {Icon && <Icon className="w-4 h-4 opacity-70" />}
      </div>
      <div className={`mt-1 text-lg font-bold tracking-tight ${valueTone}`}>
        <Num>{value}</Num>
      </div>
      {subtext && <div className="mt-0.5 text-[11px] text-slate-500 dark:text-[#7D899B]">{subtext}</div>}
    </div>
  );
}

export function ErrorBanner({ error, onRetry }) {
  if (!error) return null;
  return (
    <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-xs text-rose-700 dark:text-rose-300 flex items-center justify-between gap-3">
      <div className="flex items-center gap-2">
        <AlertTriangle className="w-4 h-4 shrink-0" />
        <span>{error}</span>
      </div>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="px-2.5 py-1 rounded-lg bg-rose-500/20 hover:bg-rose-500/30 font-semibold transition-colors"
        >
          تلاش مجدد
        </button>
      )}
    </div>
  );
}

export function EmptyState({ title = 'داده‌ای برای نمایش یافت نشد', subtitle }) {
  return (
    <div className="rounded-xl border border-dashed border-slate-300 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-900/40 px-4 py-10 text-center">
      <div className="text-sm font-semibold text-slate-700 dark:text-slate-200">{title}</div>
      {subtitle && <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">{subtitle}</div>}
    </div>
  );
}

export function CaveatNotice({ children }) {
  return (
    <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-3.5 py-2.5 text-[11px] leading-relaxed text-amber-800 dark:text-amber-200 flex items-start gap-2">
      <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5 text-amber-600 dark:text-amber-400" />
      <div>{children}</div>
    </div>
  );
}
