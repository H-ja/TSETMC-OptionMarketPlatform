import React, { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../api/client';
import CandlestickChart from '../components/CandlestickChart';
import { CandlestickChart as ChartIcon, FlaskConical, Layers, Search } from '../components/Icons';
import { MoneynessBadge, OptionTypeBadge } from '../components/Badges';
import { EmptyState, ErrorBanner, Num } from '../components/TerminalUi';
import { useTerminal } from '../context/TerminalContext';
import {
  formatCompactValue,
  formatNumber,
  formatPercent,
  formatTradeDateLabel,
  getChangeColorClass,
} from '../utils/formatters';

export default function WorkspacePage() {
  const navigate = useNavigate();
  const { replayDate, selectedInsCode, setSelectedInsCode, refreshVersion } = useTerminal();

  const [overview, setOverview] = useState(null);
  const [watchlist, setWatchlist] = useState([]);
  const [searchText, setSearchText] = useState('');
  const [timeframe, setTimeframe] = useState('5m');
  const [chartData, setChartData] = useState(null);
  const [chartFallbackDate, setChartFallbackDate] = useState('');
  const [loadingList, setLoadingList] = useState(true);
  const [loadingChart, setLoadingChart] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    setLoadingList(true);
    setError('');
    Promise.all([
      api.getMarketOverview(),
      api.getWatchlist({
        trade_date: replayDate || undefined,
        status: 'active',
        sort_by: 'daily_value',
        sort_dir: 'desc',
        limit: 40,
      }),
    ])
      .then(([ovRes, wlRes]) => {
        if (!active) return;
        setOverview(ovRes);
        const rows = wlRes?.results || [];
        setWatchlist(rows);
        if (!selectedInsCode && rows.length > 0) {
          const preferred = rows.find((item) => item.has_chart_data) || rows[0];
          setSelectedInsCode(preferred.ins_code);
        }
      })
      .catch((err) => {
        if (!active) return;
        setError(err.message || 'خطا در بارگذاری میزکار معاملاتی');
      })
      .finally(() => {
        if (active) setLoadingList(false);
      });
    return () => {
      active = false;
    };
  }, [replayDate, refreshVersion]);

  useEffect(() => {
    if (!selectedInsCode) return;
    let active = true;
    setLoadingChart(true);
    setChartFallbackDate('');
    api
      .getOptionCandles(selectedInsCode, {
        timeframe,
        trade_date: replayDate || undefined,
      })
      .then(async (res) => {
        if (!active) return;
        const candles = res?.candles || [];
        const avail = res?.available_dates || [];
        if (candles.length === 0 && replayDate && avail.length > 0) {
          const allRes = await api.getOptionCandles(selectedInsCode, { timeframe });
          if (!active) return;
          const latestAvail = avail[avail.length - 1];
          setChartFallbackDate(latestAvail);
          setChartData({
            ...allRes,
            contract: res?.contract || allRes?.contract,
          });
          return;
        }
        setChartData(res);
      })
      .catch((err) => {
        if (active) setError(err.message || 'خطا در دریافت نمودار قرارداد');
      })
      .finally(() => {
        if (active) setLoadingChart(false);
      });
    return () => {
      active = false;
    };
  }, [selectedInsCode, timeframe, replayDate, refreshVersion]);

  const filteredContracts = useMemo(() => {
    const q = searchText.trim().toLowerCase();
    if (!q) return watchlist;
    return watchlist.filter(
      (c) =>
        (c.symbol || '').toLowerCase().includes(q) ||
        (c.underlying_ticker || '').toLowerCase().includes(q) ||
        (c.title_fa || '').toLowerCase().includes(q)
    );
  }, [watchlist, searchText]);

  const maxDailyValue = useMemo(() => {
    const vals = filteredContracts.map((c) => Number(c.daily_value || 0));
    return Math.max(1, ...vals);
  }, [filteredContracts]);

  const ovSummary = overview?.summary || {};
  const selectedWatchlistItem = watchlist.find((w) => w.ins_code === selectedInsCode);
  const contract = chartData?.contract || selectedWatchlistItem;

  return (
    <div className="max-w-[1680px] mx-auto px-3 sm:px-4 py-3 space-y-2.5">
      <ErrorBanner error={error} />

      {/* Slim Institutional Market Ticker Strip */}
      <div className="rounded-md border border-slate-200 dark:border-white/10 bg-white dark:bg-[#0D1117] px-3.5 py-2 flex flex-wrap items-center justify-between gap-3 text-xs">
        <div className="flex flex-wrap items-center gap-x-6 gap-y-1.5">
          <div>
            <span className="text-slate-500 dark:text-[#7D899B] ml-1.5">قراردادهای فعال:</span>
            <strong className="text-slate-900 dark:text-slate-100">
              <Num>{formatNumber(ovSummary.active_contracts || 0)}</Num>
            </strong>
            <span className="text-[11px] text-slate-400 dark:text-[#7D899B] mr-1.5">
              (کل: <Num>{formatNumber(ovSummary.total_discovered_contracts || 0)}</Num>)
            </span>
          </div>

          <div>
            <span className="text-slate-500 dark:text-[#7D899B] ml-1.5">ارزش معاملات اختیار:</span>
            <strong className="text-emerald-600 dark:text-[#00D4AA]">
              <Num>{formatCompactValue(ovSummary.total_daily_value || 0)}</Num>
            </strong>
          </div>

          <div>
            <span className="text-slate-500 dark:text-[#7D899B] ml-1.5">نسبت Put/Call:</span>
            <strong className="text-amber-500 dark:text-amber-400">
              <Num>{ovSummary.put_call_volume_ratio ?? '-'}</Num>
            </strong>
          </div>

          <div>
            <span className="text-slate-500 dark:text-[#7D899B] ml-1.5">اسنپ‌شات:</span>
            <strong className="text-slate-800 dark:text-slate-200">
              <Num>{replayDate ? formatTradeDateLabel(replayDate) : 'زنده'}</Num>
            </strong>
          </div>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <Link
            to="/calculators"
            className="px-2.5 py-1 rounded bg-slate-100 dark:bg-[#131820] border border-slate-200 dark:border-white/10 text-[11px] font-semibold hover:border-sky-500/40 inline-flex items-center gap-1.5 leading-normal"
          >
            <FlaskConical className="w-3.5 h-3.5 text-sky-400" />
            <span>بلک‌شولز و IV</span>
          </Link>
          <Link
            to="/strategies"
            className="px-2.5 py-1 rounded bg-slate-100 dark:bg-[#131820] border border-slate-200 dark:border-white/10 text-[11px] font-semibold hover:border-[#00D4AA]/40 inline-flex items-center gap-1.5 leading-normal"
          >
            <Layers className="w-3.5 h-3.5 text-[#00D4AA]" />
            <span>۱۶ استراتژی Payoff</span>
          </Link>
        </div>
      </div>

      {/* Dense Obsidian Split (4px-8px institutional gutter) */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-2.5">
        {/* Watchlist Dock */}
        <div className="lg:col-span-4 rounded-md border border-slate-200 dark:border-white/10 bg-white dark:bg-[#0D1117] flex flex-col overflow-hidden">
          <div className="p-3 border-b border-slate-200 dark:border-white/10 space-y-2">
            <div className="flex items-center justify-between text-xs font-bold">
              <span>دیدبان برتر معاملات ({formatNumber(filteredContracts.length)})</span>
              <button
                type="button"
                onClick={() => navigate('/options/watchlist')}
                className="text-[11px] text-sky-600 dark:text-[#00D4AA] hover:underline font-semibold leading-normal"
              >
                دیدبان کامل
              </button>
            </div>
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute right-2.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                placeholder="جستجوی نماد اختیار یا پایه..."
                value={searchText}
                onChange={(e) => setSearchText(e.target.value)}
                className="w-full pr-8 pl-3 py-1.5 text-xs rounded border border-slate-300 dark:border-white/10 bg-slate-50 dark:bg-[#131820] focus:outline-none focus:border-[#00D4AA]"
              />
            </div>
          </div>

          <div className="flex-1 overflow-y-auto max-h-[580px] divide-y divide-slate-100 dark:divide-white/5">
            {loadingList ? (
              <div className="p-6 text-center text-xs text-slate-400">در حال بارگذاری...</div>
            ) : filteredContracts.length === 0 ? (
              <div className="p-4">
                <EmptyState title="قراردادی یافت نشد" />
              </div>
            ) : (
              filteredContracts.map((item) => {
                const isSel = item.ins_code === selectedInsCode;
                const depthRatio = Math.min(100, Math.round((Number(item.daily_value || 0) / maxDailyValue) * 100));
                const isUp = Number(item.price_change_pct || 0) >= 0;
                return (
                  <button
                    key={item.ins_code}
                    type="button"
                    onClick={() => setSelectedInsCode(item.ins_code)}
                    className={`relative w-full text-right px-3 py-2 text-xs flex items-center justify-between gap-2 overflow-hidden transition-colors ${
                      isSel
                        ? 'bg-emerald-500/12 border-r-2 border-[#00D4AA]'
                        : 'hover:bg-slate-50 dark:hover:bg-[#131820]/70'
                    }`}
                  >
                    {/* Liquidity depth meter bar */}
                    <span
                      style={{ width: `${depthRatio}%` }}
                      className={`pointer-events-none absolute inset-y-0 left-0 opacity-30 ${
                        isUp ? 'bg-[#00D4AA]/15' : 'bg-[#FF4D6A]/15'
                      }`}
                    />
                    <div className="relative min-w-0">
                      <div className="flex items-center gap-1.5 font-bold text-slate-900 dark:text-slate-100">
                        <span>{item.symbol}</span>
                        <OptionTypeBadge type={item.option_type} compact />
                        {item.has_chart_data && (
                          <span
                            title="دارای تاریخچه کندل معاملاتی"
                            className="w-1.5 h-1.5 rounded-full bg-[#00D4AA] shrink-0"
                          />
                        )}
                      </div>
                      <div className="text-[11px] text-slate-500 dark:text-[#7D899B] truncate">
                        {item.underlying_ticker} · اعمال <Num>{formatNumber(item.strike_price)}</Num>
                      </div>
                    </div>
                    <div className="relative text-left shrink-0">
                      <div className="font-bold text-slate-900 dark:text-slate-100">
                        <Num>{formatNumber(item.last_price)}</Num>
                      </div>
                      <div className={`text-[11px] font-semibold ${getChangeColorClass(item.price_change_pct)}`}>
                        <Num>{formatPercent(item.price_change_pct)}</Num>
                      </div>
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </div>

        {/* Chart & Docked Inspector */}
        <div className="lg:col-span-8">
          <div className="rounded-md border border-slate-200 dark:border-white/10 bg-white dark:bg-[#0D1117] p-3.5 space-y-3 h-full flex flex-col justify-between">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 dark:border-white/10 pb-2.5">
              <div>
                <div className="flex items-center gap-2">
                  <ChartIcon className="w-4 h-4 text-[#00D4AA]" />
                  <span className="text-sm font-bold">{contract?.symbol || 'انتخاب قرارداد'}</span>
                  {contract?.option_type && <OptionTypeBadge type={contract.option_type} />}
                  {contract?.moneyness_status && <MoneynessBadge status={contract.moneyness_status} />}
                </div>
                {contract && (
                  <div className="text-xs text-slate-500 dark:text-[#7D899B] mt-0.5">
                    {contract.title_fa} · سررسید: <Num>{contract.maturity_jalali}</Num> (<Num>{contract.days_to_maturity}</Num> روز)
                  </div>
                )}
              </div>

              <div className="flex items-center gap-1.5">
                {['1m', '5m', '15m', '1h'].map((tf) => (
                  <button
                    key={tf}
                    type="button"
                    onClick={() => setTimeframe(tf)}
                    className={`px-2.5 py-1 rounded text-[11px] font-mono font-bold leading-normal ${
                      timeframe === tf
                        ? 'bg-[#00D4AA] text-[#04140E]'
                        : 'border border-slate-300 dark:border-white/10 bg-slate-50 dark:bg-[#131820] text-slate-500 dark:text-[#7D899B] hover:text-slate-200'
                    }`}
                  >
                    {tf}
                  </button>
                ))}
                {selectedInsCode && (
                  <button
                    type="button"
                    onClick={() => navigate(`/options/chart/${selectedInsCode}`)}
                    className="mr-1 px-2.5 py-1 rounded border border-[#00D4AA]/35 text-emerald-700 dark:text-[#00D4AA] text-[11px] font-semibold hover:bg-[#00D4AA]/10 leading-normal"
                  >
                    نمای ریزمعاملات و سفارش‌ها
                  </button>
                )}
              </div>
            </div>

            {loadingChart ? (
              <div className="h-[370px] flex items-center justify-center text-xs text-slate-400">در حال بارگذاری نمودار...</div>
            ) : (chartData?.candles || []).length > 0 ? (
              <div className="space-y-2">
                {chartFallbackDate && (
                  <div className="text-xs rounded border border-sky-500/25 bg-sky-500/10 text-sky-700 dark:text-sky-300 px-3 py-1 flex items-center justify-between">
                    <span>
                      در تاریخ <Num>{formatTradeDateLabel(replayDate)}</Num> معامله‌ای برای این قرارداد در آرشیو نبود؛ نمایش تاریخچه کندل‌ها تا{' '}
                      <Num className="font-bold">{formatTradeDateLabel(chartFallbackDate)}</Num>
                    </span>
                  </div>
                )}
                <CandlestickChart candles={chartData.candles} showUnderlyingOverlay height={370} />
              </div>
            ) : (
              <div className="space-y-3 py-4">
                <EmptyState
                  title={
                    selectedWatchlistItem?.has_chart_data === false
                      ? 'داده معاملات تیک برای این قرارداد هنوز دریافت نشده است'
                      : 'کندل معاملاتی از آرشیو Parquet برای این قرارداد یافت نشد'
                  }
                  subtitle={
                    selectedWatchlistItem?.has_chart_data === false
                      ? 'این قرارداد از فهرست خلاصه معاملات امروز ثبت شده و هنوز تاریخچه تیک آن توسط کرالر دانلود نشده است.'
                      : 'برای مشاهده جزئیات ریزمعاملات یا همگام‌سازی جدید، روی دکمه ریزمعاملات کلیک کنید یا داده‌های تاریخی را تکمیل کنید.'
                  }
                />
                {watchlist.some((w) => w.has_chart_data && w.ins_code !== selectedInsCode) && (
                  <div className="flex justify-center">
                    <button
                      type="button"
                      onClick={() => {
                        const firstChart = watchlist.find((w) => w.has_chart_data && w.ins_code !== selectedInsCode);
                        if (firstChart) setSelectedInsCode(firstChart.ins_code);
                      }}
                      className="px-3.5 py-1.5 rounded bg-[#00B38F] hover:bg-[#00D4AA] text-[#04140E] text-xs font-bold leading-normal"
                    >
                      انتخاب اولین قرارداد دارای نمودار ({watchlist.find((w) => w.has_chart_data)?.symbol})
                    </button>
                  </div>
                )}
              </div>
            )}

            {contract && (
              <div className="grid grid-cols-2 sm:grid-cols-5 gap-2 pt-2 border-t border-slate-200 dark:border-white/10 text-xs">
                {[
                  { k: 'آخرین معامله', v: formatNumber(contract.last_price) },
                  { k: 'قیمت اعمال', v: formatNumber(contract.strike_price) },
                  { k: 'قیمت سهم پایه', v: formatNumber(contract.underlying_price) },
                  { k: 'ارزش ذاتی / زمانی', v: `${formatNumber(contract.intrinsic_value)} / ${formatNumber(contract.time_value)}` },
                  { k: 'موقعیت باز (OI)', v: formatNumber(contract.open_interest) },
                ].map((m) => (
                  <div key={m.k} className="rounded border border-slate-200 dark:border-white/10 bg-slate-50 dark:bg-[#131820] px-2.5 py-2">
                    <div className="text-[11px] text-slate-500 dark:text-[#7D899B]">{m.k}</div>
                    <div className="font-bold mt-0.5"><Num>{m.v}</Num></div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
