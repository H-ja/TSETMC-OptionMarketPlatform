import React, { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../api/client';
import { Activity, Layers, LineChart, RefreshCw, TrendingUp } from '../components/Icons';
import { OptionTypeBadge } from '../components/Badges';
import { EmptyState, ErrorBanner, KpiCard, Num } from '../components/TerminalUi';
import { useTerminal } from '../context/TerminalContext';
import { formatCompactValue, formatNumber, formatPercent, getChangeColorClass } from '../utils/formatters';

export default function MarketOverviewPage() {
  const navigate = useNavigate();
  const { setSelectedInsCode, refreshVersion } = useTerminal();
  const [data, setData] = useState(null);
  const [includeLive, setIncludeLive] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const loadOverview = useCallback(async (withLive) => {
    setLoading(true);
    setError('');
    try {
      const res = await api.getMarketOverview(withLive ? { include_live: 1 } : {});
      setData(res);
    } catch (err) {
      setError(err.message || 'خطا در دریافت نمای کلی بازار اختیار');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadOverview(includeLive);
  }, [loadOverview, includeLive, refreshVersion]);

  const s = data?.summary || {};

  const openContractChart = (insCode) => {
    setSelectedInsCode(insCode);
    navigate(`/options/chart/${insCode}`);
  };

  return (
    <div className="max-w-[1600px] mx-auto px-4 py-5 space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-bold text-slate-900 dark:text-slate-100 flex items-center gap-2">
            <TrendingUp className="w-5 h-5 text-emerald-500" />
            نمای کلی بازار اختیار معامله
          </h1>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
            پایش تجمیعی معاملات Call / Put، نسبت‌های Put/Call، موقعیت‌های باز، سررسیدها و دارایی‌های پایه فعال
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setIncludeLive((v) => !v)}
            className={`px-3 py-1.5 rounded-lg text-xs font-medium border transition-colors ${
              includeLive
                ? 'border-emerald-500/50 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400'
                : 'border-slate-300 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'
            }`}
          >
            {includeLive ? 'شاخص زنده بورس متصل' : 'دریافت شاخص زنده TSETMC'}
          </button>
          <button
            type="button"
            onClick={() => loadOverview(includeLive)}
            disabled={loading}
            className="px-3 py-1.5 rounded-lg text-xs font-medium border border-slate-300 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 flex items-center gap-1.5"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            بروزرسانی
          </button>
        </div>
      </div>

      <ErrorBanner error={error} onRetry={() => loadOverview(includeLive)} />

      {/* Primary KPIs */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
        <KpiCard
          title="قراردادهای فعال / کل کشف‌شده"
          value={`${formatNumber(s.active_contracts || 0)} / ${formatNumber(s.total_discovered_contracts || 0)}`}
          subtext={`Call: ${formatNumber(s.call_contracts || 0)} | Put: ${formatNumber(s.put_contracts || 0)}`}
          icon={Layers}
        />
        <KpiCard
          title="ارزش معاملات روز اختیار"
          value={formatCompactValue(s.total_daily_value || 0)}
          subtext={`Call: ${formatCompactValue(s.call_daily_value || 0)}`}
          tone="positive"
          icon={Activity}
        />
        <KpiCard
          title="حجم معاملات روز اختیار"
          value={formatCompactValue(s.total_daily_volume || 0)}
          subtext={`Call: ${formatNumber(s.call_daily_volume || 0)} | Put: ${formatNumber(s.put_daily_volume || 0)}`}
          icon={LineChart}
        />
        <KpiCard
          title="نسبت Put/Call (حجم)"
          value={s.put_call_volume_ratio !== null && s.put_call_volume_ratio !== undefined ? s.put_call_volume_ratio : '-'}
          subtext={`نسبت ارزش: ${s.put_call_value_ratio ?? '-'}`}
          tone="accent"
        />
        <KpiCard
          title="نسبت Put/Call (موقعیت باز)"
          value={s.put_call_oi_ratio !== null && s.put_call_oi_ratio !== undefined ? s.put_call_oi_ratio : '-'}
          subtext={`کل OI: ${formatNumber((s.call_open_interest || 0) + (s.put_open_interest || 0))}`}
        />
        <KpiCard
          title="دارایی‌های پایه"
          value={formatNumber(s.total_underlyings || 0)}
          subtext="بورس و فرابورس ایران"
        />
      </div>

      {/* Live TSETMC Market Indices when enabled */}
      {data?.live_overview && (data.live_overview.bourse || data.live_overview.farabourse) && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {[
            { label: 'شاخص کل بورس تهران (TSETMC زنده)', ov: data.live_overview.bourse },
            { label: 'شاخص کل فرابورس (TSETMC زنده)', ov: data.live_overview.farabourse },
          ].map(
            ({ label, ov }) =>
              ov && (
                <div
                  key={label}
                  className="rounded-xl border border-emerald-500/30 bg-emerald-500/5 px-4 py-3 flex flex-wrap items-center justify-between gap-4"
                >
                  <div>
                    <div className="text-xs font-semibold text-emerald-700 dark:text-emerald-300">{label}</div>
                    <div className="mt-1 text-lg font-bold text-slate-900 dark:text-slate-100">
                      <Num>{formatNumber(ov.indexLastValue, 2)}</Num>{' '}
                      <span className={`text-xs ${getChangeColorClass(ov.indexChange)}`}>
                        <Num>({formatNumber(ov.indexChange, 2)})</Num>
                      </span>
                    </div>
                  </div>
                  <div className="text-left text-xs text-slate-500 space-y-0.5">
                    <div>
                      ارزش معاملات: <Num className="font-semibold text-slate-700 dark:text-slate-200">{formatCompactValue(ov.marketActivityQTotCap)}</Num>
                    </div>
                    <div>
                      حجم: <Num>{formatCompactValue(ov.marketActivityQTotTran)}</Num>
                    </div>
                  </div>
                </div>
              )
          )}
        </div>
      )}
      {data?.live_overview_error && (
        <div className="text-[11px] text-amber-600 dark:text-amber-400">
          وضعیت شاخص زنده TSETMC: {data.live_overview_error}
        </div>
      )}

      {/* Top Calls & Top Puts */}
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
        {[
          { title: 'پرارزش‌ترین قراردادهای اختیار خرید (Call)', rows: data?.top_calls || [], badgeType: 'CALL' },
          { title: 'پرارزش‌ترین قراردادهای اختیار فروش (Put)', rows: data?.top_puts || [], badgeType: 'PUT' },
        ].map((panel) => (
          <div
            key={panel.title}
            className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden"
          >
            <div className="px-4 py-3 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
              <div className="flex items-center gap-2 text-xs font-bold text-slate-800 dark:text-slate-100">
                <OptionTypeBadge type={panel.badgeType} />
                <span>{panel.title}</span>
              </div>
              <span className="text-[11px] text-slate-400">کلیک برای نمودار و تیک‌ها</span>
            </div>
            {panel.rows.length === 0 ? (
              <div className="p-6">
                <EmptyState title="داده‌ای موجود نیست" />
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead className="bg-slate-50 dark:bg-slate-800/60 text-slate-500">
                    <tr>
                      <th className="py-2 px-3 text-right">نماد</th>
                      <th className="py-2 px-2 text-right">پایه</th>
                      <th className="py-2 px-2 text-left">اعمال</th>
                      <th className="py-2 px-2 text-left">آخرین</th>
                      <th className="py-2 px-2 text-left">تغییر%</th>
                      <th className="py-2 px-2 text-left">ارزش</th>
                      <th className="py-2 px-3 text-left">OI</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                    {panel.rows.map((r) => (
                      <tr
                        key={r.ins_code}
                        onClick={() => openContractChart(r.ins_code)}
                        className="hover:bg-slate-50 dark:hover:bg-slate-800/50 cursor-pointer transition-colors"
                      >
                        <td className="py-2 px-3 font-semibold text-slate-900 dark:text-slate-100">{r.symbol}</td>
                        <td className="py-2 px-2 text-slate-600 dark:text-slate-300">{r.underlying_ticker}</td>
                        <td className="py-2 px-2 text-left"><Num>{formatNumber(r.strike_price)}</Num></td>
                        <td className="py-2 px-2 text-left font-medium"><Num>{formatNumber(r.last_price)}</Num></td>
                        <td className={`py-2 px-2 text-left font-medium ${getChangeColorClass(r.price_change_pct)}`}>
                          <Num>{formatPercent(r.price_change_pct)}</Num>
                        </td>
                        <td className="py-2 px-2 text-left"><Num>{formatCompactValue(r.daily_value)}</Num></td>
                        <td className="py-2 px-3 text-left text-slate-500"><Num>{formatNumber(r.open_interest)}</Num></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        ))}
      </div>

      {/* Top Underlyings + Maturities + Gainers/Losers */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden">
          <div className="px-4 py-3 border-b border-slate-200 dark:border-slate-800 text-xs font-bold">
            برترین دارایی‌های پایه بر اساس ارزش بازار اختیار
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="bg-slate-50 dark:bg-slate-800/60 text-slate-500">
                <tr>
                  <th className="py-2 px-3 text-right">نماد پایه</th>
                  <th className="py-2 px-2 text-left">قیمت</th>
                  <th className="py-2 px-2 text-left">تغییر%</th>
                  <th className="py-2 px-2 text-left">قرارداد فعال</th>
                  <th className="py-2 px-2 text-left">ارزش اختیار</th>
                  <th className="py-2 px-3 text-left">عملیات</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                {(data?.top_underlyings || []).map((u) => (
                  <tr key={u.ins_code} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                    <td className="py-2 px-3 font-semibold">{u.ticker}</td>
                    <td className="py-2 px-2 text-left"><Num>{formatNumber(u.last_price)}</Num></td>
                    <td className={`py-2 px-2 text-left font-medium ${getChangeColorClass(u.price_change_pct)}`}>
                      <Num>{formatPercent(u.price_change_pct)}</Num>
                    </td>
                    <td className="py-2 px-2 text-left"><Num>{formatNumber(u.active_options_count)}</Num></td>
                    <td className="py-2 px-2 text-left font-semibold"><Num>{formatCompactValue(u.option_daily_value)}</Num></td>
                    <td className="py-2 px-3 text-left space-x-2 space-x-reverse">
                      <button
                        type="button"
                        onClick={() => navigate(`/options/chain?underlying=${encodeURIComponent(u.ticker)}`)}
                        className="text-sky-600 dark:text-sky-400 hover:underline"
                      >
                        زنجیره
                      </button>
                      <button
                        type="button"
                        onClick={() => navigate(`/history/${u.ins_code}`)}
                        className="text-emerald-600 dark:text-emerald-400 hover:underline"
                      >
                        نوسان/تاریخچه
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden">
          <div className="px-4 py-3 border-b border-slate-200 dark:border-slate-800 text-xs font-bold">
            توزیع سررسیدهای فعال
          </div>
          <div className="p-3 space-y-2.5 max-h-[380px] overflow-y-auto">
            {(data?.maturity_breakdown || []).map((m) => (
              <div key={m.maturity_jalali} className="p-2.5 rounded-lg bg-slate-50 dark:bg-slate-800/50 border border-slate-200/70 dark:border-slate-800 text-xs">
                <div className="flex items-center justify-between font-semibold">
                  <Num>{m.maturity_jalali}</Num>
                  <span className="text-slate-500">
                    <Num>{formatNumber(m.contracts)}</Num> قرارداد
                  </span>
                </div>
                <div className="mt-1 flex items-center justify-between text-[11px] text-slate-500">
                  <span>ارزش: <Num>{formatCompactValue(m.total_value)}</Num></span>
                  <span>OI: <Num>{formatNumber(m.total_oi)}</Num></span>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
