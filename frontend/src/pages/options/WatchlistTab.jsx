import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../../api/client';
import { MoneynessBadge, OptionTypeBadge, StatusBadge } from '../../components/Badges';
import { Search } from '../../components/Icons';
import { EmptyState, ErrorBanner, Num } from '../../components/TerminalUi';
import { useTerminal } from '../../context/TerminalContext';
import { formatCompactValue, formatNumber, formatPercent, getChangeColorClass } from '../../utils/formatters';

export default function WatchlistTab() {
  const navigate = useNavigate();
  const { replayDate, setSelectedInsCode, refreshVersion } = useTerminal();

  const [rows, setRows] = useState([]);
  const [totalCount, setTotalCount] = useState(0);
  const [underlyings, setUnderlyings] = useState([]);
  const [underlying, setUnderlying] = useState('ALL');
  const [optionType, setOptionType] = useState('ALL');
  const [statusFilter, setStatusFilter] = useState('active');
  const [moneyness, setMoneyness] = useState('ALL');
  const [search, setSearch] = useState('');
  const [includeGreeks, setIncludeGreeks] = useState(true);
  const [sortBy, setSortBy] = useState('daily_value');
  const [sortDir, setSortDir] = useState('desc');
  const [limit] = useState(50);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    setOffset(0);
  }, [underlying, optionType, statusFilter, moneyness, search, replayDate]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError('');
    api
      .getWatchlist({
        underlying: underlying !== 'ALL' ? underlying : undefined,
        option_type: optionType !== 'ALL' ? optionType : undefined,
        status: statusFilter,
        moneyness: moneyness !== 'ALL' ? moneyness : undefined,
        search: search.trim() || undefined,
        trade_date: replayDate || undefined,
        sort_by: sortBy,
        sort_dir: sortDir,
        include_greeks: includeGreeks ? 1 : 0,
        limit,
        offset,
      })
      .then((res) => {
        if (!active) return;
        setRows(res.results || []);
        setTotalCount(res.total_count ?? res.count ?? 0);
        if (res.available_underlyings) setUnderlyings(res.available_underlyings);
      })
      .catch((err) => {
        if (active) setError(err.message || 'خطا در دریافت دیدبان اختیار');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [underlying, optionType, statusFilter, moneyness, search, replayDate, sortBy, sortDir, includeGreeks, limit, offset, refreshVersion]);

  const toggleSort = (col) => {
    if (sortBy === col) {
      setSortDir((d) => (d === 'desc' ? 'asc' : 'desc'));
    } else {
      setSortBy(col);
      setSortDir('desc');
    }
  };

  return (
    <div className="space-y-4">
      {/* Filters Bar */}
      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3 flex flex-wrap items-center gap-2.5 text-xs">
        <div className="relative">
          <Search className="w-3.5 h-3.5 text-slate-400 absolute right-2.5 top-2.5" />
          <input
            type="text"
            placeholder="جستجوی نماد..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="pr-8 pl-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 w-44"
          />
        </div>

        <select
          value={underlying}
          onChange={(e) => setUnderlying(e.target.value)}
          className="rounded-lg border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-2.5 py-1.5"
        >
          <option value="ALL">همه دارایی‌های پایه</option>
          {underlyings.map((u) => (
            <option key={u.ins_code} value={u.ticker}>
              {u.ticker}
            </option>
          ))}
        </select>

        <select
          value={optionType}
          onChange={(e) => setOptionType(e.target.value)}
          className="rounded-lg border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-2.5 py-1.5"
        >
          <option value="ALL">Call & Put</option>
          <option value="CALL">فقط Call</option>
          <option value="PUT">فقط Put</option>
        </select>

        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-lg border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-2.5 py-1.5"
        >
          <option value="active">فقط فعال</option>
          <option value="expired">سررسیدشده</option>
          <option value="all">همه قراردادها</option>
        </select>

        <select
          value={moneyness}
          onChange={(e) => setMoneyness(e.target.value)}
          className="rounded-lg border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-2.5 py-1.5"
        >
          <option value="ALL">همه وضعیت‌ها</option>
          <option value="ITM">ITM (در سود)</option>
          <option value="ATM">ATM (سر به سر)</option>
          <option value="OTM">OTM (در زیان)</option>
        </select>

        <label className="inline-flex items-center gap-1.5 cursor-pointer mr-auto">
          <input
            type="checkbox"
            checked={includeGreeks}
            onChange={(e) => setIncludeGreeks(e.target.checked)}
          />
          <span>نمایش دلتا و IV نظری</span>
        </label>
      </div>

      <ErrorBanner error={error} />

      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden">
        {loading ? (
          <div className="p-8 text-center text-xs text-slate-400">در حال بارگذاری دیدبان...</div>
        ) : rows.length === 0 ? (
          <div className="p-6">
            <EmptyState title="قراردادی با این فیلترها یافت نشد" />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="bg-slate-50 dark:bg-slate-800/70 text-slate-500">
                <tr>
                  <th onClick={() => toggleSort('symbol')} className="py-2.5 px-3 text-right cursor-pointer hover:text-slate-200">نماد</th>
                  <th className="py-2.5 px-2 text-right">پایه</th>
                  <th className="py-2.5 px-2 text-center">نوع</th>
                  <th onClick={() => toggleSort('strike_price')} className="py-2.5 px-2 text-left cursor-pointer hover:text-slate-200">اعمال</th>
                  <th onClick={() => toggleSort('days_to_maturity')} className="py-2.5 px-2 text-left cursor-pointer hover:text-slate-200">روز</th>
                  <th onClick={() => toggleSort('last_price')} className="py-2.5 px-2 text-left cursor-pointer hover:text-slate-200">آخرین</th>
                  <th onClick={() => toggleSort('price_change_pct')} className="py-2.5 px-2 text-left cursor-pointer hover:text-slate-200">تغییر%</th>
                  <th className="py-2.5 px-2 text-left">تقاضا / عرضه</th>
                  <th onClick={() => toggleSort('daily_value')} className="py-2.5 px-2 text-left cursor-pointer hover:text-slate-200">ارزش</th>
                  <th onClick={() => toggleSort('open_interest')} className="py-2.5 px-2 text-left cursor-pointer hover:text-slate-200">OI</th>
                  {includeGreeks && <th className="py-2.5 px-2 text-left">Δ / IV%</th>}
                  <th className="py-2.5 px-3 text-center">وضعیت</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                {rows.map((r) => (
                  <tr
                    key={r.ins_code}
                    onClick={() => {
                      setSelectedInsCode(r.ins_code);
                      navigate(`/options/chart/${r.ins_code}`);
                    }}
                    className="hover:bg-slate-50 dark:hover:bg-slate-800/40 cursor-pointer"
                  >
                    <td className="py-2 px-3 font-bold text-slate-900 dark:text-slate-100">{r.symbol}</td>
                    <td className="py-2 px-2 text-slate-500">{r.underlying_ticker}</td>
                    <td className="py-2 px-2 text-center"><OptionTypeBadge type={r.option_type} /></td>
                    <td className="py-2 px-2 text-left"><Num>{formatNumber(r.strike_price)}</Num></td>
                    <td className="py-2 px-2 text-left"><Num>{formatNumber(r.days_to_maturity)}</Num></td>
                    <td className="py-2 px-2 text-left font-bold"><Num>{formatNumber(r.last_price)}</Num></td>
                    <td className={`py-2 px-2 text-left font-medium ${getChangeColorClass(r.price_change_pct)}`}>
                      <Num>{formatPercent(r.price_change_pct)}</Num>
                    </td>
                    <td className="py-2 px-2 text-left text-slate-500">
                      <Num>{formatNumber(r.bid_price)} / {formatNumber(r.ask_price)}</Num>
                    </td>
                    <td className="py-2 px-2 text-left"><Num>{formatCompactValue(r.daily_value)}</Num></td>
                    <td className="py-2 px-2 text-left"><Num>{formatNumber(r.open_interest)}</Num></td>
                    {includeGreeks && (
                      <td className="py-2 px-2 text-left text-sky-600 dark:text-sky-400">
                        <Num>
                          {r.delta !== undefined ? formatNumber(r.delta, 2) : '-'} |{' '}
                          {r.implied_volatility_pct !== null && r.implied_volatility_pct !== undefined
                            ? `${formatNumber(r.implied_volatility_pct, 1)}%`
                            : '-'}
                        </Num>
                      </td>
                    )}
                    <td className="py-2 px-3 text-center space-x-1 space-x-reverse">
                      <MoneynessBadge status={r.moneyness_status} />
                      <StatusBadge isActive={r.is_active} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Pagination Footer */}
        <div className="px-4 py-2.5 border-t border-slate-200 dark:border-slate-800 flex items-center justify-between text-xs text-slate-500">
          <span>
            نمایش <Num>{rows.length ? offset + 1 : 0}</Num> تا <Num>{offset + rows.length}</Num> از <Num>{formatNumber(totalCount)}</Num> قرارداد
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={offset === 0}
              onClick={() => setOffset((o) => Math.max(0, o - limit))}
              className="px-2.5 py-1 rounded border border-slate-300 dark:border-slate-700 disabled:opacity-40"
            >
              قبلی
            </button>
            <button
              type="button"
              disabled={offset + limit >= totalCount}
              onClick={() => setOffset((o) => o + limit)}
              className="px-2.5 py-1 rounded border border-slate-300 dark:border-slate-700 disabled:opacity-40"
            >
              بعدی
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
