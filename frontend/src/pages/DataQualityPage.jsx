import React, { useCallback, useEffect, useState } from 'react';
import { api } from '../api/client';
import { Database, RefreshCw, ShieldCheck } from '../components/Icons';
import { EmptyState, ErrorBanner, KpiCard, Num } from '../components/TerminalUi';
import { useTerminal } from '../context/TerminalContext';
import { formatIsoDateTime, formatNumber, formatPercent, formatTradeDateLabel } from '../utils/formatters';

export default function DataQualityPage() {
  const { refreshVersion } = useTerminal();
  const [data, setData] = useState(null);
  const [statusFilter, setStatusFilter] = useState('');
  const [onlyGaps, setOnlyGaps] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const loadData = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await api.getDataQuality({
        status: statusFilter || undefined,
        only_gaps: onlyGaps ? 1 : undefined,
      });
      setData(res);
    } catch (err) {
      setError(err.message || 'خطا در دریافت گزارش کیفیت داده');
    } finally {
      setLoading(false);
    }
  }, [statusFilter, onlyGaps]);

  useEffect(() => {
    loadData();
  }, [loadData, refreshVersion]);

  const reg = data?.registry || {};
  const crw = data?.crawler || {};
  const qual = data?.quality || {};
  const byKind = crw.by_kind || {};
  const disc = crw.discovery || {};
  const dailyCov = crw.daily_coverage || {};

  return (
    <div className="max-w-[1550px] mx-auto px-4 py-5 space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-bold flex items-center gap-2 text-slate-900 dark:text-slate-100">
            <ShieldCheck className="w-5 h-5 text-emerald-500" />
            پایش جمع‌آوری تاریخی (1402 تا امروز) و کیفیت داده ETL
          </h1>
          <p className="text-xs text-slate-500 mt-0.5">
            گزارش زنده پوشش قراردادها، وضعیت کراولر از {formatTradeDateLabel(data?.historical_start_date || '20230321')} و تطابق تیک‌های پاک‌سازی‌شده در Parquet
          </p>
        </div>

        <button
          type="button"
          onClick={loadData}
          disabled={loading}
          className="px-3 py-1.5 rounded-lg text-xs border border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 flex items-center gap-1.5"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          بروزرسانی گزارش
        </button>
      </div>

      <ErrorBanner error={error} onRetry={loadData} />

      {/* Top 1402+ Coverage Summary */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
        <KpiCard
          title="دارایی‌های پایه"
          value={formatNumber(reg.total_underlyings || 0)}
          subtext={`تاریخچه روزانه: ${formatNumber(reg.underlyings_daily_synced || 0)} نماد`}
        />
        <KpiCard
          title="قراردادهای کشف‌شده"
          value={formatNumber(reg.total_discovered_contracts || 0)}
          subtext={`فعال: ${formatNumber(reg.active_contracts || 0)} | سررسیدشده: ${formatNumber(reg.expired_contracts || 0)}`}
        />
        <KpiCard
          title="تکمیل صف تیک 1402+"
          value={`${formatNumber(crw.completion_pct || 0, 2)}%`}
          subtext={`تکمیل: ${formatNumber(crw.completed_tasks || 0)} / در انتظار: ${formatNumber(crw.pending_tasks || 0)}`}
          tone="accent"
        />
        <KpiCard
          title="تطابق تیک ETL"
          value={`${formatNumber(qual.overall_match_pct || 0, 2)}%`}
          subtext={`هدف: ${formatNumber(data?.acceptance_target_pct || 98, 0)}% | روزهای بررسی‌شده: ${formatNumber(qual.total_instrument_days || 0)}`}
          tone={data?.meets_acceptance_criteria ? 'positive' : 'default'}
        />
        <KpiCard
          title="تیک‌های پاک‌سازی‌شده / مفقود"
          value={formatNumber(qual.total_cleaned_ticks || 0)}
          subtext={`مفقود: ${formatNumber(qual.total_missing_ticks || 0)} | تکراری: ${formatNumber(qual.total_duplicate_ticks || 0)}`}
        />
        <KpiCard
          title="تسک‌های خارج از بازه (<1402)"
          value={formatNumber(crw.pre_1402_excluded_tasks || 0)}
          subtext={`بدون معامله: ${formatNumber(crw.skipped_no_trade_days || 0)} | خطا: ${formatNumber(crw.failed_tasks || 0)}`}
        />
      </div>

      {/* OPTION vs UNDERLYING Separate Breakdown */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {[
          { key: 'OPTION', label: 'پیشرفت تیک و تاریخچه قراردادهای اختیار (Option)' },
          { key: 'UNDERLYING', label: 'پیشرفت تیک و تاریخچه دارایی‌های پایه (Underlying)' },
        ].map(({ key, label }) => {
          const b = byKind[key] || {};
          return (
            <div key={key} className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-2.5 text-xs">
              <div className="flex items-center justify-between font-bold">
                <span>{label}</span>
                <Num className="text-sky-500">{formatNumber(b.completion_pct || 0, 2)}%</Num>
              </div>
              <div className="w-full h-2 rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
                <div
                  className="h-full bg-emerald-500 transition-all"
                  style={{ width: `${Math.min(100, Math.max(0, b.completion_pct || 0))}%` }}
                />
              </div>
              <div className="grid grid-cols-3 gap-2 text-[11px] text-slate-500 pt-1">
                <div>تکمیل: <Num className="font-bold text-slate-700 dark:text-slate-200">{formatNumber(b.completed_tasks || 0)}</Num></div>
                <div>در انتظار: <Num className="font-bold text-slate-700 dark:text-slate-200">{formatNumber(b.pending_tasks || 0)}</Num></div>
                <div>ناموجود/خطا: <Num className="font-bold text-rose-500">{formatNumber((b.failed_tasks || 0) + (b.unavailable_tasks || 0))}</Num></div>
              </div>
              <div className="text-[11px] text-slate-400">
                بازه تیک جمع‌آوری‌شده: <Num>{formatTradeDateLabel(b.earliest_collected_date)}</Num> تا <Num>{formatTradeDateLabel(b.latest_collected_date)}</Num>
              </div>
            </div>
          );
        })}
      </div>

      {/* Discovery & Daily History Metadata */}
      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 grid grid-cols-1 md:grid-cols-4 gap-3 text-xs">
        <div>
          <div className="text-slate-500">تاریخچه روزانه دارایی پایه</div>
          <div className="font-bold mt-1">
            <Num>{formatTradeDateLabel(dailyCov.underlyings_min_date)}</Num> → <Num>{formatTradeDateLabel(dailyCov.underlyings_max_date)}</Num>
          </div>
        </div>
        <div>
          <div className="text-slate-500">تاریخچه روزانه قرارداد اختیار</div>
          <div className="font-bold mt-1">
            <Num>{formatTradeDateLabel(dailyCov.options_min_date)}</Num> → <Num>{formatTradeDateLabel(dailyCov.options_max_date)}</Num>
          </div>
        </div>
        <div>
          <div className="text-slate-500">وضعیت کشف تاریخی (1402+)</div>
          <div className="font-bold mt-1">
            مکان‌نما: <Num>{formatTradeDateLabel(disc.historical_discovery_cursor)}</Num> ({disc.is_syncing ? 'در حال اجرا' : disc.last_sync_status || 'آماده'})
          </div>
        </div>
        <div>
          <div className="text-slate-500">آخرین اجرای ETL</div>
          <div className="font-bold mt-1"><Num>{formatIsoDateTime(disc.last_etl_run_at)}</Num></div>
        </div>
      </div>

      {/* Quality Reports Table */}
      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-200 dark:border-slate-800 flex flex-wrap items-center justify-between gap-2 text-xs">
          <div className="font-bold flex items-center gap-2">
            <Database className="w-4 h-4 text-sky-500" />
            گزارش تطابق تیک‌های روزانه Parquet
          </div>
          <div className="flex items-center gap-2">
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="rounded border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-2 py-1"
            >
              <option value="">همه وضعیت‌ها</option>
              <option value="PASS">PASS</option>
              <option value="WARN">WARN</option>
              <option value="GAP">GAP</option>
            </select>
            <label className="inline-flex items-center gap-1 cursor-pointer">
              <input type="checkbox" checked={onlyGaps} onChange={(e) => setOnlyGaps(e.target.checked)} />
              <span>فقط موارد دارای کسری تیک</span>
            </label>
          </div>
        </div>

        {(qual.records || []).length === 0 ? (
          <div className="p-6">
            <EmptyState title="رکوردی مطابق فیلتر انتخابی یافت نشد" />
          </div>
        ) : (
          <div className="overflow-x-auto max-h-[420px]">
            <table className="w-full text-xs">
              <thead className="sticky top-0 bg-slate-50 dark:bg-slate-800 text-slate-500">
                <tr>
                  <th className="py-2 px-3 text-right">نماد</th>
                  <th className="py-2 px-2 text-right">نوع</th>
                  <th className="py-2 px-2 text-right">تاریخ</th>
                  <th className="py-2 px-2 text-left">تیک مورد انتظار</th>
                  <th className="py-2 px-2 text-left">پاک‌سازی‌شده</th>
                  <th className="py-2 px-2 text-left">ابطالی</th>
                  <th className="py-2 px-2 text-left">مفقود</th>
                  <th className="py-2 px-2 text-left">تطابق%</th>
                  <th className="py-2 px-3 text-center">وضعیت</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                {(qual.records || []).map((r) => (
                  <tr key={r.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                    <td className="py-2 px-3 font-semibold">{r.symbol}</td>
                    <td className="py-2 px-2 text-slate-500">{r.instrument_kind}</td>
                    <td className="py-2 px-2"><Num>{formatTradeDateLabel(r.trade_date)}</Num></td>
                    <td className="py-2 px-2 text-left"><Num>{formatNumber(r.expected_trades)}</Num></td>
                    <td className="py-2 px-2 text-left"><Num>{formatNumber(r.cleaned_ticks)}</Num></td>
                    <td className="py-2 px-2 text-left text-slate-500"><Num>{formatNumber(r.canceled_ticks)}</Num></td>
                    <td className="py-2 px-2 text-left text-rose-500"><Num>{formatNumber(r.missing_ticks)}</Num></td>
                    <td className="py-2 px-2 text-left font-bold"><Num>{formatPercent(r.match_pct, 2).replace('+', '')}</Num></td>
                    <td className="py-2 px-3 text-center">
                      <span
                        className={`px-2 py-0.5 rounded text-[10px] font-bold ${
                          r.status === 'PASS'
                            ? 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400'
                            : r.status === 'WARN'
                              ? 'bg-amber-500/15 text-amber-600 dark:text-amber-400'
                              : 'bg-rose-500/15 text-rose-600 dark:text-rose-400'
                        }`}
                      >
                        {r.status}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Recent Crawler Errors if any */}
      {(crw.recent_errors || []).length > 0 && (
        <div className="rounded-xl border border-rose-500/30 bg-white dark:bg-slate-900 overflow-hidden">
          <div className="px-4 py-2.5 border-b border-rose-500/20 text-xs font-bold text-rose-600 dark:text-rose-400">
            خطاها یا روزهای ناموجود اخیر کراولر ({formatNumber(crw.recent_errors.length)})
          </div>
          <div className="overflow-x-auto max-h-[260px]">
            <table className="w-full text-xs">
              <thead className="bg-slate-50 dark:bg-slate-800 text-slate-500">
                <tr>
                  <th className="py-2 px-3 text-right">نماد</th>
                  <th className="py-2 px-2 text-right">تاریخ</th>
                  <th className="py-2 px-2 text-right">وضعیت</th>
                  <th className="py-2 px-3 text-right">پیام</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                {crw.recent_errors.map((t) => (
                  <tr key={t.id}>
                    <td className="py-1.5 px-3 font-medium">{t.symbol}</td>
                    <td className="py-1.5 px-2"><Num>{formatTradeDateLabel(t.trade_date)}</Num></td>
                    <td className="py-1.5 px-2 font-mono">{t.status}</td>
                    <td className="py-1.5 px-3 text-slate-500 truncate max-w-md">{t.error_message}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
