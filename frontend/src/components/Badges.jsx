import React from 'react';

export function OptionTypeBadge({ type, compact = false }) {
  const isCall = String(type).toUpperCase() === 'CALL';
  return (
    <span
      className={`inline-flex items-center px-1.5 py-0.5 rounded text-[11px] font-semibold tracking-tight leading-normal border ${
        isCall
          ? 'bg-emerald-500/12 text-emerald-700 dark:text-[#00D4AA] border-emerald-500/25'
          : 'bg-rose-500/12 text-rose-700 dark:text-[#FF4D6A] border-rose-500/25'
      }`}
    >
      {compact ? (isCall ? 'C' : 'P') : isCall ? 'خرید (Call)' : 'فروش (Put)'}
    </span>
  );
}

export function MoneynessBadge({ status }) {
  const normalized = String(status || 'OTM').toUpperCase();
  const styles = {
    ITM: 'bg-emerald-500/12 text-emerald-700 dark:text-[#00D4AA] border-emerald-500/25',
    ATM: 'bg-amber-500/15 text-amber-800 dark:text-amber-300 border-amber-500/35',
    OTM: 'bg-slate-500/15 text-slate-600 dark:text-[#7D899B] border-slate-500/25',
  };
  const labels = {
    ITM: 'در سود (ITM)',
    ATM: 'بی‌تفاوت (ATM)',
    OTM: 'در زیان (OTM)',
  };
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded text-[11px] font-medium border leading-normal ${
        styles[normalized] || styles.OTM
      }`}
    >
      {labels[normalized] || normalized}
    </span>
  );
}

export function StatusBadge({ isActive }) {
  return (
    <span
      className={`inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] font-medium leading-normal ${
        isActive
          ? 'bg-emerald-500/12 text-emerald-700 dark:text-[#00D4AA]'
          : 'bg-slate-500/15 text-slate-600 dark:text-[#7D899B]'
      }`}
    >
      <span
        className={`w-1.5 h-1.5 rounded-full ${isActive ? 'bg-[#00D4AA] animate-pulse' : 'bg-slate-400'}`}
      />
      {isActive ? 'فعال' : 'سررسید شده'}
    </span>
  );
}
