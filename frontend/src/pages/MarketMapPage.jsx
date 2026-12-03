import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../api/client';
import { Grid2x2 } from '../components/Icons';
import { EmptyState, ErrorBanner, Num } from '../components/TerminalUi';
import { useTerminal } from '../context/TerminalContext';
import { formatCompactValue, formatNumber, formatPercent } from '../utils/formatters';

export default function MarketMapPage() {
  const navigate = useNavigate();
  const { replayDate, setSelectedInsCode, refreshVersion } = useTerminal();
  const [sizeBy, setSizeBy] = useState('value');
  const [groups, setGroups] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError('');
    api
      .getMarketMap({ size_by: sizeBy, trade_date: replayDate || undefined })
      .then((res) => {
        if (active) setGroups(res.groups || []);
      })
      .catch((err) => {
        if (active) setError(err.message || 'خطا در دریافت نقشه بازار');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [sizeBy, replayDate, refreshVersion]);

  const tileColor = (pct) => {
    const val = Number(pct || 0);
    if (val >= 3) return 'bg-emerald-600 text-white border-emerald-500';
    if (val > 0) return 'bg-emerald-500/20 text-emerald-700 dark:text-emerald-300 border-emerald-500/40';
    if (val <= -3) return 'bg-rose-600 text-white border-rose-500';
    if (val < 0) return 'bg-rose-500/20 text-rose-700 dark:text-rose-300 border-rose-500/40';
    return 'bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-200 border-slate-300 dark:border-slate-700';
  };

  return (
    <div className="max-w-[1600px] mx-auto px-4 py-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-bold flex items-center gap-2">
            <Grid2x2 className="w-5 h-5 text-emerald-500" />
            نقشه حرارتی بازار اختیار معامله
          </h1>
          <p className="text-xs text-slate-500 mt-0.5">
            نمایش سهم ارزش، حجم و موقعیت باز هر دارایی پایه و قراردادهای زیرمجموعه
          </p>
        </div>

        <div className="flex items-center gap-1.5 text-xs">
          {[
            { id: 'value', label: 'بر اساس ارزش' },
            { id: 'volume', label: 'بر اساس حجم' },
            { id: 'oi', label: 'بر اساس OI' },
          ].map((opt) => (
            <button
              key={opt.id}
              type="button"
              onClick={() => setSizeBy(opt.id)}
              className={`px-3 py-1.5 rounded-lg font-medium border ${
                sizeBy === opt.id
                  ? 'bg-emerald-600 text-white border-emerald-600'
                  : 'border-slate-300 dark:border-slate-700 text-slate-600 dark:text-slate-300'
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>
      </div>

      <ErrorBanner error={error} />

      {loading ? (
        <div className="p-8 text-center text-xs text-slate-400">در حال بارگذاری نقشه بازار...</div>
      ) : groups.length === 0 ? (
        <EmptyState title="داده‌ای برای نقشه بازار یافت نشد" />
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          {groups.map((grp) => (
            <div
              key={grp.ins_code || grp.ticker}
              className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 space-y-2.5"
            >
              <div className="flex items-center justify-between text-xs border-b border-slate-200 dark:border-slate-800 pb-2">
                <div>
                  <span className="font-bold text-sm">{grp.ticker}</span>
                  <span className="text-slate-500 mr-2">Spot: <Num>{formatNumber(grp.spot_price)}</Num></span>
                </div>
                <div className="text-left text-[11px] text-slate-500">
                  C/P Ratio: <Num className="font-bold text-slate-700 dark:text-slate-200">{grp.call_put_ratio ?? '-'}</Num>
                </div>
              </div>

              {(grp.contracts || []).length === 0 ? (
                <div className="py-4 text-center text-[11px] text-slate-400">قرارداد فعالی ثبت نشده</div>
              ) : (
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                  {grp.contracts.slice(0, 9).map((c) => (
                    <button
                      key={c.ins_code}
                      type="button"
                      onClick={() => {
                        setSelectedInsCode(c.ins_code);
                        navigate(`/options/chart/${c.ins_code}`);
                      }}
                      className={`p-2 rounded-lg border text-right transition-transform hover:scale-[1.02] ${tileColor(c.price_change_pct)}`}
                    >
                      <div className="text-[11px] font-bold truncate">{c.symbol}</div>
                      <div className="text-[10px] opacity-90 flex items-center justify-between mt-1">
                        <Num>{formatNumber(c.last_price)}</Num>
                        <Num>{formatPercent(c.price_change_pct, 1)}</Num>
                      </div>
                      <div className="text-[10px] opacity-80 mt-0.5 truncate">
                        <Num>{formatCompactValue(c.size_metric)}</Num>
                      </div>
                    </button>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
