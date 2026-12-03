import React, { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { api } from '../../api/client';
import { MoneynessBadge, OptionTypeBadge } from '../../components/Badges';
import CandlestickChart from '../../components/CandlestickChart';
import { EmptyState, ErrorBanner, Num } from '../../components/TerminalUi';
import { useTerminal } from '../../context/TerminalContext';
import {
  formatCompactValue,
  formatNumber,
  formatTimeHms,
  formatTradeDateLabel,
} from '../../utils/formatters';

export default function ChartTicksTab() {
  const { insCode: routeInsCode } = useParams();
  const { replayDate, selectedInsCode, setSelectedInsCode, refreshVersion } = useTerminal();

  const effectiveInsCode = routeInsCode || selectedInsCode;
  const [watchlistOptions, setWatchlistOptions] = useState([]);
  const [timeframe, setTimeframe] = useState('5m');
  const [singleDayMode, setSingleDayMode] = useState(false);

  const [candlesData, setCandlesData] = useState(null);
  const [ticksData, setTicksData] = useState(null);
  const [orderbookData, setOrderbookData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  // Load compact top-60 option selector once per replay/refresh (not per selection!)
  useEffect(() => {
    let active = true;
    api
      .getWatchlist({ status: 'active', sort_by: 'daily_value', sort_dir: 'desc', limit: 60 })
      .then((res) => {
        if (!active) return;
        const rows = res.results || [];
        setWatchlistOptions(rows);
        if (!effectiveInsCode && rows.length > 0) {
          const preferred = rows.find((item) => item.has_chart_data) || rows[0];
          setSelectedInsCode(preferred.ins_code);
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [refreshVersion]);

  useEffect(() => {
    if (!effectiveInsCode) return;
    let active = true;
    setLoading(true);
    setError('');
    const tradeDateParam = singleDayMode && replayDate ? replayDate : undefined;

    Promise.all([
      api.getOptionCandles(effectiveInsCode, { timeframe, trade_date: tradeDateParam }),
      api.getOptionTicks(effectiveInsCode, { trade_date: tradeDateParam, limit: 250 }),
    ])
      .then(([cRes, tRes]) => {
        if (!active) return;
        setCandlesData(cRes);
        setTicksData(tRes);
      })
      .catch((err) => {
        if (active) setError(err.message || 'خطا در دریافت داده‌های قرارداد');
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    api
      .getOptionOrderbook(effectiveInsCode)
      .then((obRes) => {
        if (active) setOrderbookData(obRes);
      })
      .catch(() => {
        if (active) setOrderbookData(null);
      });

    return () => {
      active = false;
    };
  }, [effectiveInsCode, timeframe, singleDayMode, replayDate, refreshVersion]);

  const contract = candlesData?.contract;
  const ticks = ticksData?.ticks || [];
  const bestLimits = orderbookData?.best_limits || [];

  return (
    <div className="space-y-4">
      {/* Toolbar */}
      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3 flex flex-wrap items-center gap-3 text-xs">
        <select
          value={effectiveInsCode || ''}
          onChange={(e) => setSelectedInsCode(e.target.value)}
          className="rounded-lg border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-3 py-1.5 font-semibold"
        >
          {contract && !watchlistOptions.some((w) => w.ins_code === contract.ins_code) && (
            <option value={contract.ins_code}>
              {contract.symbol} ({contract.underlying_ticker})
            </option>
          )}
          {watchlistOptions.map((w) => (
            <option key={w.ins_code} value={w.ins_code}>
              {w.symbol} — {w.underlying_ticker}
            </option>
          ))}
        </select>

        <div className="flex items-center gap-1">
          {['1m', '5m', '15m', '1h'].map((tf) => (
            <button
              key={tf}
              type="button"
              onClick={() => setTimeframe(tf)}
              className={`px-2.5 py-1 rounded-lg font-mono font-bold ${
                timeframe === tf
                  ? 'bg-emerald-600 text-white'
                  : 'border border-slate-300 dark:border-slate-700 text-slate-500'
              }`}
            >
              {tf}
            </button>
          ))}
        </div>

        <label className="inline-flex items-center gap-1.5 cursor-pointer">
          <input
            type="checkbox"
            checked={singleDayMode}
            onChange={(e) => setSingleDayMode(e.target.checked)}
          />
          <span>
            {singleDayMode
              ? `فقط اسنپ‌شات ${replayDate ? formatTradeDateLabel(replayDate) : ''}`
              : 'نمایش کل دوره موجود'}
          </span>
        </label>
      </div>

      <ErrorBanner error={error} />

      {contract && (
        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3.5 flex flex-wrap items-center justify-between gap-3 text-xs">
          <div className="flex items-center gap-2">
            <span className="text-sm font-bold">{contract.symbol}</span>
            <OptionTypeBadge type={contract.option_type} />
            <MoneynessBadge status={contract.moneyness_status} />
            <span className="text-slate-500">{contract.title_fa}</span>
          </div>
          <div className="flex flex-wrap items-center gap-4 text-slate-600 dark:text-slate-300">
            <span>آخرین: <Num className="font-bold">{formatNumber(contract.last_price)}</Num></span>
            <span>اعمال: <Num className="font-bold">{formatNumber(contract.strike_price)}</Num></span>
            <span>سهم پایه: <Num className="font-bold">{formatNumber(contract.underlying_price)}</Num></span>
            <span>OI: <Num className="font-bold">{formatNumber(contract.open_interest)}</Num></span>
          </div>
        </div>
      )}

      {/* Main Chart */}
      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4">
        {loading ? (
          <div className="h-[360px] flex items-center justify-center text-xs text-slate-400">در حال بارگذاری...</div>
        ) : (candlesData?.candles || []).length > 0 ? (
          <CandlestickChart candles={candlesData.candles} showUnderlyingOverlay height={380} />
        ) : (
          <EmptyState
            title="کندل معاملاتی در Parquet برای این قرارداد یافت نشد"
            subtitle="با اجرا کردن sync تیک‌های تاریخی برای این نماد، کندل‌ها به‌صورت خودکار ساخته می‌شوند."
          />
        )}
      </div>

      {/* Orderbook + Trade Ticks */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
        <div className="xl:col-span-5 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden">
          <div className="px-4 py-2.5 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between text-xs">
            <span className="font-bold">تابلوی سفارشات (Best Limits)</span>
            <span className="text-[11px] text-slate-400">
              {orderbookData?.live_source_available ? 'زنده TSETMC' : 'آخرین اسنپ‌شات DB'}
            </span>
          </div>
          {bestLimits.length === 0 ? (
            <div className="p-4 text-xs text-slate-400 text-center">سفارشی ثبت نشده</div>
          ) : (
            <table className="w-full text-[11px]">
              <thead className="bg-slate-50 dark:bg-slate-800/70 text-slate-500">
                <tr>
                  <th className="py-1.5 px-2 text-left">تعداد</th>
                  <th className="py-1.5 px-2 text-left">حجم خرید</th>
                  <th className="py-1.5 px-2 text-left text-emerald-500">قیمت خرید</th>
                  <th className="py-1.5 px-2 text-left text-rose-500">قیمت فروش</th>
                  <th className="py-1.5 px-2 text-left">حجم فروش</th>
                  <th className="py-1.5 px-2 text-left">تعداد</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                {bestLimits.map((row, idx) => (
                  <tr key={row.number || idx}>
                    <td className="py-1.5 px-2 text-left"><Num>{formatNumber(row.zOrdMeDem)}</Num></td>
                    <td className="py-1.5 px-2 text-left"><Num>{formatNumber(row.qTitMeDem)}</Num></td>
                    <td className="py-1.5 px-2 text-left font-bold text-emerald-600 dark:text-emerald-400">
                      <Num>{formatNumber(row.pMeDem)}</Num>
                    </td>
                    <td className="py-1.5 px-2 text-left font-bold text-rose-600 dark:text-rose-400">
                      <Num>{formatNumber(row.pMeOf)}</Num>
                    </td>
                    <td className="py-1.5 px-2 text-left"><Num>{formatNumber(row.qTitMeOf)}</Num></td>
                    <td className="py-1.5 px-2 text-left"><Num>{formatNumber(row.zOrdMeOf)}</Num></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        <div className="xl:col-span-7 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden">
          <div className="px-4 py-2.5 border-b border-slate-200 dark:border-slate-800 text-xs font-bold">
            ریزمعاملات تیک‌به‌تیک ({formatNumber(ticks.length)} رکورد)
          </div>
          {ticks.length === 0 ? (
            <div className="p-6 text-center text-xs text-slate-400">تیک معاملاتی برای این فیلتر یافت نشد</div>
          ) : (
            <div className="overflow-x-auto max-h-[320px]">
              <table className="w-full text-[11px]">
                <thead className="sticky top-0 bg-slate-50 dark:bg-slate-800 text-slate-500">
                  <tr>
                    <th className="py-1.5 px-2 text-right">تاریخ</th>
                    <th className="py-1.5 px-2 text-left">زمان</th>
                    <th className="py-1.5 px-2 text-left">قیمت معامله</th>
                    <th className="py-1.5 px-2 text-left">حجم</th>
                    <th className="py-1.5 px-2 text-left">ارزش</th>
                    <th className="py-1.5 px-2 text-left">قیمت پایه</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                  {ticks.slice(0, 120).map((t, idx) => (
                    <tr key={`${t.trade_date}-${t.n_tran}-${idx}`}>
                      <td className="py-1.5 px-2"><Num>{formatTradeDateLabel(t.trade_date)}</Num></td>
                      <td className="py-1.5 px-2 text-left"><Num>{formatTimeHms(t.h_even)}</Num></td>
                      <td className="py-1.5 px-2 text-left font-bold"><Num>{formatNumber(t.price)}</Num></td>
                      <td className="py-1.5 px-2 text-left"><Num>{formatNumber(t.volume)}</Num></td>
                      <td className="py-1.5 px-2 text-left"><Num>{formatCompactValue(t.value)}</Num></td>
                      <td className="py-1.5 px-2 text-left text-slate-500"><Num>{formatNumber(t.underlying_spot)}</Num></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
