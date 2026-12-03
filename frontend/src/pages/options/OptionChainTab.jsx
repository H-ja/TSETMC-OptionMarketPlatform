import React, { useEffect, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { api } from '../../api/client';
import { CaveatNotice, EmptyState, ErrorBanner, Num } from '../../components/TerminalUi';
import { useTerminal } from '../../context/TerminalContext';
import { formatCompactValue, formatNumber } from '../../utils/formatters';

export default function OptionChainTab() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const initialUnderlying = searchParams.get('underlying') || 'فولاد';
  const { replayDate, setSelectedInsCode, refreshVersion } = useTerminal();

  const [underlying, setUnderlying] = useState(initialUnderlying);
  const [maturity, setMaturity] = useState('');
  const [volatilityPct, setVolatilityPct] = useState(45);
  const [riskFreePct, setRiskFreePct] = useState(25);
  const [chain, setChain] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    const qUnder = searchParams.get('underlying');
    if (qUnder && qUnder !== underlying) {
      setMaturity('');
      setUnderlying(qUnder);
    }
  }, [searchParams]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError('');
    api
      .getOptionChain({
        underlying,
        maturity: maturity || undefined,
        trade_date: replayDate || undefined,
        include_greeks: 1,
        volatility: Math.max(0.01, Number(volatilityPct) / 100),
        risk_free_rate: Number(riskFreePct) / 100,
      })
      .then((res) => {
        if (!active) return;
        setChain(res);
      })
      .catch((err) => {
        if (active) setError(err.message || 'خطا در دریافت زنجیره اختیار');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [underlying, maturity, volatilityPct, riskFreePct, replayDate, refreshVersion]);

  const effectiveMaturity = maturity || chain?.selected_maturity || '';
  const rows = chain?.rows || [];

  const openChart = (c) => {
    if (!c) return;
    setSelectedInsCode(c.ins_code);
    navigate(`/options/chart/${c.ins_code}`);
  };

  return (
    <div className="space-y-4">
      {/* Controls */}
      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3 flex flex-wrap items-center gap-3 text-xs">
        <div className="flex items-center gap-1.5">
          <span className="text-slate-500">دارایی پایه:</span>
          <select
            value={underlying}
            onChange={(e) => {
              setMaturity('');
              setUnderlying(e.target.value);
            }}
            className="rounded-lg border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-2.5 py-1.5 font-semibold"
          >
            {(chain?.available_underlyings || []).map((u) => (
              <option key={u.ins_code} value={u.ticker}>
                {u.ticker} — {u.name_fa}
              </option>
            ))}
          </select>
        </div>

        <div className="flex items-center gap-1.5">
          <span className="text-slate-500">سررسید:</span>
          <select
            value={effectiveMaturity}
            onChange={(e) => setMaturity(e.target.value)}
            className="rounded-lg border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-2.5 py-1.5 font-mono"
          >
            {(chain?.available_maturities || []).map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>
        </div>

        <div className="flex items-center gap-1.5">
          <span className="text-slate-500">نوسان مبنا %:</span>
          <input
            type="number"
            dir="ltr"
            value={volatilityPct}
            onChange={(e) => setVolatilityPct(Number(e.target.value) || 45)}
            className="w-16 font-mono rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent px-2 py-1"
          />
        </div>

        <div className="flex items-center gap-1.5">
          <span className="text-slate-500">نرخ بدون ریسک %:</span>
          <input
            type="number"
            dir="ltr"
            value={riskFreePct}
            onChange={(e) => setRiskFreePct(Number(e.target.value) || 0)}
            className="w-16 font-mono rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent px-2 py-1"
          />
        </div>

        {chain?.underlying && (
          <div className="mr-auto text-xs font-bold text-slate-700 dark:text-slate-200">
            قیمت پایه ({chain.underlying.ticker}):{' '}
            <Num className="text-emerald-600 dark:text-emerald-400">{formatNumber(chain.underlying.spot_price)}</Num> ریال
          </div>
        )}
      </div>

      <CaveatNotice>
        مقادیر Delta و IV% در زنجیره با مدل بلک‌شولز-مرتون (نرخ بدون ریسک قابل تنظیم) محاسبه شده‌اند؛ در صورت ناممکن بودن حل IV در محدوده آربیتراژ، مقدار خالی (<Num>-</Num>) نمایش داده می‌شود.
      </CaveatNotice>

      <ErrorBanner error={error} />

      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden">
        {loading ? (
          <div className="p-8 text-center text-xs text-slate-400">در حال بارگذاری زنجیره اختیار...</div>
        ) : rows.length === 0 ? (
          <div className="p-6">
            <EmptyState title="قراردادی برای این سررسید و دارایی یافت نشد" />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-[11px]">
              <thead className="bg-slate-50 dark:bg-slate-800/80 text-slate-500">
                <tr>
                  <th colSpan={6} className="py-2 px-2 text-center bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 font-bold">
                    اختیار خرید (CALL)
                  </th>
                  <th className="py-2 px-3 text-center bg-slate-200/70 dark:bg-slate-700/70 text-slate-900 dark:text-slate-100 font-extrabold">
                    قیمت اعمال
                  </th>
                  <th colSpan={6} className="py-2 px-2 text-center bg-rose-500/10 text-rose-700 dark:text-rose-400 font-bold">
                    اختیار فروش (PUT)
                  </th>
                </tr>
                <tr className="border-b border-slate-200 dark:border-slate-800">
                  <th className="py-2 px-2 text-right">نماد</th>
                  <th className="py-2 px-1.5 text-left">Δ / IV%</th>
                  <th className="py-2 px-1.5 text-left">حجم</th>
                  <th className="py-2 px-1.5 text-left">OI</th>
                  <th className="py-2 px-1.5 text-left">تقاضا/عرضه</th>
                  <th className="py-2 px-2 text-left">آخرین</th>
                  <th className="py-2 px-3 text-center font-bold bg-slate-100 dark:bg-slate-800">Strike</th>
                  <th className="py-2 px-2 text-left">آخرین</th>
                  <th className="py-2 px-1.5 text-left">تقاضا/عرضه</th>
                  <th className="py-2 px-1.5 text-left">OI</th>
                  <th className="py-2 px-1.5 text-left">حجم</th>
                  <th className="py-2 px-1.5 text-left">Δ / IV%</th>
                  <th className="py-2 px-2 text-left">نماد</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                {rows.map((r) => {
                  const call = r.call;
                  const put = r.put;
                  return (
                    <tr
                      key={r.strike_price}
                      className={
                        r.is_atm
                          ? 'bg-amber-500/10'
                          : 'hover:bg-slate-50 dark:hover:bg-slate-800/30'
                      }
                    >
                      {/* CALL SIDE */}
                      <td
                        onClick={() => openChart(call)}
                        className="py-2 px-2 font-bold text-emerald-700 dark:text-emerald-400 cursor-pointer hover:underline"
                      >
                        {call ? call.symbol : '-'}
                      </td>
                      <td className="py-2 px-1.5 text-left text-sky-600 dark:text-sky-400">
                        {call ? (
                          <Num>
                            {formatNumber(call.delta, 2)} |{' '}
                            {call.implied_volatility_pct !== null && call.implied_volatility_pct !== undefined
                              ? `${formatNumber(call.implied_volatility_pct, 0)}%`
                              : '-'}
                          </Num>
                        ) : (
                          '-'
                        )}
                      </td>
                      <td className="py-2 px-1.5 text-left text-slate-500">
                        {call ? <Num>{formatCompactValue(call.daily_volume)}</Num> : '-'}
                      </td>
                      <td className="py-2 px-1.5 text-left text-slate-500">
                        {call ? <Num>{formatNumber(call.open_interest)}</Num> : '-'}
                      </td>
                      <td className="py-2 px-1.5 text-left">
                        {call ? <Num>{formatNumber(call.bid_price)}/{formatNumber(call.ask_price)}</Num> : '-'}
                      </td>
                      <td className="py-2 px-2 text-left font-bold">
                        {call ? <Num>{formatNumber(call.last_price)}</Num> : '-'}
                      </td>

                      {/* STRIKE */}
                      <td className="py-2 px-3 text-center font-extrabold bg-slate-100/80 dark:bg-slate-800/80">
                        <Num>{formatNumber(r.strike_price)}</Num>
                        {r.is_atm && (
                          <span className="mr-1 text-[9px] px-1 py-0.5 rounded bg-amber-500/20 text-amber-600 dark:text-amber-300">
                            ATM
                          </span>
                        )}
                      </td>

                      {/* PUT SIDE */}
                      <td className="py-2 px-2 text-left font-bold">
                        {put ? <Num>{formatNumber(put.last_price)}</Num> : '-'}
                      </td>
                      <td className="py-2 px-1.5 text-left">
                        {put ? <Num>{formatNumber(put.bid_price)}/{formatNumber(put.ask_price)}</Num> : '-'}
                      </td>
                      <td className="py-2 px-1.5 text-left text-slate-500">
                        {put ? <Num>{formatNumber(put.open_interest)}</Num> : '-'}
                      </td>
                      <td className="py-2 px-1.5 text-left text-slate-500">
                        {put ? <Num>{formatCompactValue(put.daily_volume)}</Num> : '-'}
                      </td>
                      <td className="py-2 px-1.5 text-left text-sky-600 dark:text-sky-400">
                        {put ? (
                          <Num>
                            {formatNumber(put.delta, 2)} |{' '}
                            {put.implied_volatility_pct !== null && put.implied_volatility_pct !== undefined
                              ? `${formatNumber(put.implied_volatility_pct, 0)}%`
                              : '-'}
                          </Num>
                        ) : (
                          '-'
                        )}
                      </td>
                      <td
                        onClick={() => openChart(put)}
                        className="py-2 px-2 font-bold text-rose-700 dark:text-rose-400 text-left cursor-pointer hover:underline"
                      >
                        {put ? put.symbol : '-'}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
