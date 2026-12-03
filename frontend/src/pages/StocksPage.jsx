import React, { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../api/client';
import { Building2, Search } from '../components/Icons';
import { EmptyState, ErrorBanner, Num } from '../components/TerminalUi';
import { useTerminal } from '../context/TerminalContext';
import {
  formatCompactValue,
  formatNumber,
  formatPercent,
  formatTradeDateLabel,
  getChangeColorClass,
} from '../utils/formatters';

export default function StocksPage() {
  const navigate = useNavigate();
  const { replayDate, refreshVersion } = useTerminal();
  const [rows, setRows] = useState([]);
  const [search, setSearch] = useState('');
  const [onlyWithOptions, setOnlyWithOptions] = useState(true);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError('');
    api
      .getUnderlyings({ trade_date: replayDate || undefined })
      .then((res) => {
        if (active) setRows(res.results || []);
      })
      .catch((err) => {
        if (active) setError(err.message || 'خطا در دریافت لیست دارایی‌های پایه');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [replayDate, refreshVersion]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return rows.filter((u) => {
      if (onlyWithOptions && (u.total_options_count || 0) === 0) return false;
      if (!q) return true;
      return (
        (u.ticker || '').toLowerCase().includes(q) ||
        (u.name_fa || '').toLowerCase().includes(q) ||
        (u.ins_code || '').includes(q)
      );
    });
  }, [rows, search, onlyWithOptions]);

  return (
    <div className="max-w-[1550px] mx-auto px-4 py-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-bold flex items-center gap-2 text-slate-900 dark:text-slate-100">
            <Building2 className="w-5 h-5 text-emerald-500" />
            دارایی‌های پایه بازار اختیار (<Num>{formatNumber(filtered.length)}</Num> نماد)
          </h1>
          <p className="text-xs text-slate-500 mt-0.5">
            نمای سهام و صندوق‌های پایه بورس و فرابورس همراه با آمار قراردادهای فعال، سررسیدشده و پوشش تاریخچه روزانه
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3 text-xs">
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute right-2.5 top-2.5" />
            <input
              type="text"
              placeholder="جستجوی نماد یا کد..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="pr-8 pl-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900"
            />
          </div>
          <label className="inline-flex items-center gap-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={onlyWithOptions}
              onChange={(e) => setOnlyWithOptions(e.target.checked)}
            />
            <span>فقط دارای قرارداد اختیار</span>
          </label>
        </div>
      </div>

      <ErrorBanner error={error} />

      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden">
        {loading ? (
          <div className="p-8 text-center text-xs text-slate-400">در حال بارگذاری...</div>
        ) : filtered.length === 0 ? (
          <div className="p-6">
            <EmptyState title="نماد پایه‌ای با این فیلتر یافت نشد" />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="bg-slate-50 dark:bg-slate-800/70 text-slate-500">
                <tr>
                  <th className="py-2.5 px-3 text-right">نماد</th>
                  <th className="py-2.5 px-2 text-right">نام شرکت / صندوق</th>
                  <th className="py-2.5 px-2 text-left">آخرین قیمت</th>
                  <th className="py-2.5 px-2 text-left">تغییر%</th>
                  <th className="py-2.5 px-2 text-left">اختیار فعال / کل</th>
                  <th className="py-2.5 px-2 text-left">حجم اختیار</th>
                  <th className="py-2.5 px-2 text-left">ارزش اختیار</th>
                  <th className="py-2.5 px-2 text-center">سابقه روزانه</th>
                  <th className="py-2.5 px-3 text-left">ابزارهای تحلیلی</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                {filtered.map((u) => (
                  <tr key={u.ins_code} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                    <td className="py-2.5 px-3 font-bold text-slate-900 dark:text-slate-100">{u.ticker}</td>
                    <td className="py-2.5 px-2 text-slate-600 dark:text-slate-300">{u.name_fa}</td>
                    <td className="py-2.5 px-2 text-left font-semibold"><Num>{formatNumber(u.last_price)}</Num></td>
                    <td className={`py-2.5 px-2 text-left font-medium ${getChangeColorClass(u.price_change_pct)}`}>
                      <Num>{formatPercent(u.price_change_pct)}</Num>
                    </td>
                    <td className="py-2.5 px-2 text-left">
                      <Num>
                        {formatNumber(u.active_options_count || 0)} / {formatNumber(u.total_options_count || 0)}
                      </Num>
                    </td>
                    <td className="py-2.5 px-2 text-left"><Num>{formatCompactValue(u.total_option_volume || 0)}</Num></td>
                    <td className="py-2.5 px-2 text-left font-medium"><Num>{formatCompactValue(u.total_option_value || 0)}</Num></td>
                    <td className="py-2.5 px-2 text-center">
                      {u.daily_history_synced ? (
                        <span className="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 text-[10px] font-medium">
                          <Num>{formatTradeDateLabel(u.daily_min_date)} تا {formatTradeDateLabel(u.daily_max_date)}</Num>
                        </span>
                      ) : (
                        <span className="text-[11px] text-slate-400">در صف</span>
                      )}
                    </td>
                    <td className="py-2.5 px-3 text-left space-x-2 space-x-reverse whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => navigate(`/options/chain?underlying=${encodeURIComponent(u.ticker)}`)}
                        className="text-sky-600 dark:text-sky-400 hover:underline font-medium"
                      >
                        زنجیره اختیار
                      </button>
                      <button
                        type="button"
                        onClick={() => navigate(`/history/${u.ins_code}`)}
                        className="text-emerald-600 dark:text-emerald-400 hover:underline font-medium"
                      >
                        سابقه و نوسان
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
