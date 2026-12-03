import React, { useCallback, useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { api } from '../api/client';
import { History, LineChart, RefreshCw } from '../components/Icons';
import SimpleLineChart from '../components/SimpleLineChart';
import { EmptyState, ErrorBanner, KpiCard, Num } from '../components/TerminalUi';
import { formatCompactValue, formatNumber, formatTradeDateLabel } from '../utils/formatters';

export default function HistoryVolatilityPage() {
  const { insCode: routeInsCode } = useParams();
  const [underlyings, setUnderlyings] = useState([]);
  const [selectedCode, setSelectedCode] = useState(routeInsCode || '');
  const [startDate, setStartDate] = useState('20230321');
  const [daysLimit, setDaysLimit] = useState(365);

  const [historyData, setHistoryData] = useState(null);
  const [volData, setVolData] = useState(null);
  const [selectedMaturity, setSelectedMaturity] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    api
      .getUnderlyings()
      .then((res) => {
        const list = res.results || [];
        setUnderlyings(list);
        if (!routeInsCode && !selectedCode && list.length > 0) {
          const syncedFirst = list.find((u) => u.daily_history_synced) || list[0];
          setSelectedCode(syncedFirst.ins_code);
        }
      })
      .catch((err) => setError(err.message || 'خطا در دریافت لیست دارایی‌های پایه'));
  }, [routeInsCode]);

  useEffect(() => {
    if (routeInsCode) setSelectedCode(routeInsCode);
  }, [routeInsCode]);

  const loadAnalysis = useCallback(async (code, sDate, dLimit, mat) => {
    if (!code) return;
    setLoading(true);
    setError('');
    try {
      const [hRes, vRes] = await Promise.all([
        api.getDailyHistory(code, { start_date: sDate, days: dLimit }),
        api.getVolatilityAnalysis(code, mat ? { maturity: mat } : {}).catch(() => null),
      ]);
      setHistoryData(hRes);
      setVolData(vRes);
      if (vRes?.selected_maturity && !mat) {
        setSelectedMaturity(vRes.selected_maturity);
      }
    } catch (err) {
      setError(err.message || 'خطا در دریافت سابقه تاریخی و نوسان');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (selectedCode) {
      loadAnalysis(selectedCode, startDate, daysLimit, selectedMaturity);
    }
  }, [selectedCode, startDate, daysLimit, selectedMaturity, loadAnalysis]);

  const hvLatest = historyData?.historical_volatility?.latest || {};
  const pkLatest = historyData?.historical_volatility?.parkinson || {};
  const hvSeries = (historyData?.historical_volatility?.series || []).map((r) => ({
    ...r,
    hv_20_pct: r.hv_20 !== null ? Number((r.hv_20 * 100).toFixed(2)) : null,
    hv_60_pct: r.hv_60 !== null ? Number((r.hv_60 * 100).toFixed(2)) : null,
  }));

  const ivSmile = (volData?.iv_smile || []).filter((p) => p.implied_volatility_pct !== null);
  const rows = historyData?.rows || [];

  return (
    <div className="max-w-[1550px] mx-auto px-4 py-5 space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-bold flex items-center gap-2 text-slate-900 dark:text-slate-100">
            <History className="w-5 h-5 text-sky-500" />
            کاوشگر داده‌های تاریخی (1402 تا امروز) و تحلیل نوسان (HV / IV Smile)
          </h1>
          <p className="text-xs text-slate-500 mt-0.5">
            مشاهده سابقه روزانه آرشیوشده از TSETMC، خروجی CSV، نوسان تاریخی (HV20/60/90/120 و پارکینسون) و لبخند نوسان ضمنی
          </p>
        </div>

        {selectedCode && (
          <a
            href={api.getDailyHistoryCsvUrl(selectedCode, { start_date: startDate, days: daysLimit })}
            className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold"
          >
            دانلود CSV سابقه روزانه
          </a>
        )}
      </div>

      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3 flex flex-wrap items-center gap-3 text-xs">
        <div className="flex items-center gap-2">
          <span className="text-slate-500">نماد / دارایی:</span>
          <select
            value={selectedCode}
            onChange={(e) => {
              setSelectedMaturity('');
              setSelectedCode(e.target.value);
            }}
            className="rounded-lg border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-3 py-1.5"
          >
            {underlyings.map((u) => (
              <option key={u.ins_code} value={u.ins_code}>
                {u.ticker} — {u.name_fa} {u.daily_history_synced ? '(آرشیو کامل)' : ''}
              </option>
            ))}
          </select>
        </div>

        <div className="flex items-center gap-2">
          <span className="text-slate-500">شروع:</span>
          <select
            value={startDate}
            onChange={(e) => setStartDate(e.target.value)}
            className="rounded-lg border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-2.5 py-1.5"
          >
            <option value="20230321">ابتدای 1402 (1402/01/01)</option>
            <option value="20240320">ابتدای 1403 (1403/01/01)</option>
            <option value="20250321">ابتدای 1404 (1404/01/01)</option>
            <option value="20260321">ابتدای 1405 (1405/01/01)</option>
          </select>
        </div>

        <div className="flex items-center gap-2">
          <span className="text-slate-500">تعداد روز:</span>
          <select
            value={daysLimit}
            onChange={(e) => setDaysLimit(Number(e.target.value))}
            className="rounded-lg border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-2.5 py-1.5"
          >
            <option value={90}>90 روز</option>
            <option value={180}>180 روز</option>
            <option value={365}>365 روز</option>
            <option value={1500}>حداکثر (1500 روز)</option>
          </select>
        </div>

        <button
          type="button"
          onClick={() => loadAnalysis(selectedCode, startDate, daysLimit, selectedMaturity)}
          disabled={loading}
          className="mr-auto px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 flex items-center gap-1.5"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          بروزرسانی
        </button>
      </div>

      <ErrorBanner error={error} />

      {/* HV KPIs */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
        <KpiCard
          title="تعداد روزهای معاملاتی آرشیوشده"
          value={formatNumber(historyData?.total_available_days || 0)}
          subtext={`نمایش: ${formatNumber(historyData?.returned_days || 0)} روز`}
        />
        <KpiCard
          title="HV 20 روزه (سالانه)"
          value={hvLatest.hv_20 ? `${formatNumber(hvLatest.hv_20 * 100, 1)}%` : '-'}
          subtext={pkLatest.hv_20 ? `Parkinson: ${formatNumber(pkLatest.hv_20 * 100, 1)}%` : undefined}
          tone="accent"
        />
        <KpiCard
          title="HV 60 روزه (سالانه)"
          value={hvLatest.hv_60 ? `${formatNumber(hvLatest.hv_60 * 100, 1)}%` : '-'}
          subtext={pkLatest.hv_60 ? `Parkinson: ${formatNumber(pkLatest.hv_60 * 100, 1)}%` : undefined}
        />
        <KpiCard
          title="HV 90 روزه (سالانه)"
          value={hvLatest.hv_90 ? `${formatNumber(hvLatest.hv_90 * 100, 1)}%` : '-'}
        />
        <KpiCard
          title="HV 120 روزه (سالانه)"
          value={hvLatest.hv_120 ? `${formatNumber(hvLatest.hv_120 * 100, 1)}%` : '-'}
        />
        <KpiCard
          title="نوسان کل دوره"
          value={hvLatest.hv_all ? `${formatNumber(hvLatest.hv_all * 100, 1)}%` : '-'}
          subtext="سالانه‌سازی 245 روز کاری"
        />
      </div>

      {rows.length === 0 ? (
        <EmptyState
          title="سابقه روزانه برای این نماد هنوز در آرشیو محلی ذخیره نشده است"
          subtitle="برای جمع‌آوری کامل تاریخچه از 1402، سرویس worker را در حالت bootstrap اجرا کنید."
        />
      ) : (
        <>
          <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
            {/* Close price + Rolling HV chart */}
            <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-3">
              <div className="text-xs font-bold flex items-center gap-1.5">
                <LineChart className="w-4 h-4 text-sky-500" />
                روند قیمت پایانی و نوسان تاریخی (HV20 / HV60)
              </div>
              <SimpleLineChart
                data={hvSeries}
                xKey="trade_date"
                xFormatter={(d) => formatTradeDateLabel(d)}
                yFormatter={(v) => `${formatNumber(v, 1)}%`}
                series={[
                  { key: 'hv_20_pct', label: 'HV 20d (%)', color: '#38bdf8' },
                  { key: 'hv_60_pct', label: 'HV 60d (%)', color: '#10b981' },
                ]}
              />
            </div>

            {/* IV Smile Chart */}
            <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-3">
              <div className="flex items-center justify-between gap-2">
                <div className="text-xs font-bold">لبخند نوسان ضمنی (IV Smile) در سررسید</div>
                {volData?.available_maturities?.length > 0 && (
                  <select
                    value={selectedMaturity}
                    onChange={(e) => setSelectedMaturity(e.target.value)}
                    className="text-xs rounded border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-2 py-1"
                  >
                    {volData.available_maturities.map((m) => (
                      <option key={m} value={m}>
                        {m}
                      </option>
                    ))}
                  </select>
                )}
              </div>
              <SimpleLineChart
                data={ivSmile}
                xKey="strike_price"
                xFormatter={(k) => formatNumber(k, 0)}
                yFormatter={(v) => `${formatNumber(v, 1)}%`}
                series={[{ key: 'implied_volatility_pct', label: 'IV (%)', color: '#f59e0b' }]}
              />
            </div>
          </div>

          {/* OHLCV Historical Table */}
          <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden">
            <div className="px-4 py-3 border-b border-slate-200 dark:border-slate-800 text-xs font-bold">
              جدول داده‌های روزانه OHLCV ({formatNumber(rows.length)} روز اخیر)
            </div>
            <div className="overflow-x-auto max-h-[420px]">
              <table className="w-full text-xs">
                <thead className="sticky top-0 bg-slate-50 dark:bg-slate-800 text-slate-500">
                  <tr>
                    <th className="py-2 px-3 text-right">تاریخ شمسی</th>
                    <th className="py-2 px-2 text-left">اولین</th>
                    <th className="py-2 px-2 text-left">بیشترین</th>
                    <th className="py-2 px-2 text-left">کمترین</th>
                    <th className="py-2 px-2 text-left">پایانی</th>
                    <th className="py-2 px-2 text-left">آخرین</th>
                    <th className="py-2 px-2 text-left">حجم</th>
                    <th className="py-2 px-2 text-left">ارزش</th>
                    <th className="py-2 px-3 text-left">تعداد معاملات</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                  {[...rows].reverse().slice(0, 120).map((r) => (
                    <tr key={r.trade_date} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                      <td className="py-2 px-3 font-semibold"><Num>{formatTradeDateLabel(r.trade_date)}</Num></td>
                      <td className="py-2 px-2 text-left"><Num>{formatNumber(r.open)}</Num></td>
                      <td className="py-2 px-2 text-left text-emerald-500"><Num>{formatNumber(r.high)}</Num></td>
                      <td className="py-2 px-2 text-left text-rose-500"><Num>{formatNumber(r.low)}</Num></td>
                      <td className="py-2 px-2 text-left font-bold"><Num>{formatNumber(r.close)}</Num></td>
                      <td className="py-2 px-2 text-left"><Num>{formatNumber(r.last)}</Num></td>
                      <td className="py-2 px-2 text-left"><Num>{formatCompactValue(r.volume)}</Num></td>
                      <td className="py-2 px-2 text-left"><Num>{formatCompactValue(r.value)}</Num></td>
                      <td className="py-2 px-3 text-left text-slate-500"><Num>{formatNumber(r.trades_count)}</Num></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
