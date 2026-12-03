import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { api } from '../api/client';
import { Layers, RefreshCw } from '../components/Icons';
import PayoffChart from '../components/PayoffChart';
import { CaveatNotice, ErrorBanner, KpiCard, Num } from '../components/TerminalUi';
import { formatNumber } from '../utils/formatters';

export default function StrategyBuilderPage() {
  const [presets, setPresets] = useState([]);
  const [selectedPreset, setSelectedPreset] = useState('bull_call_spread');
  const [underlyings, setUnderlyings] = useState([]);
  const [selectedUnderlying, setSelectedUnderlying] = useState('');
  const [spotPrice, setSpotPrice] = useState(10000);
  const [volatilityPct, setVolatilityPct] = useState(45);
  const [daysToExpiry, setDaysToExpiry] = useState(30);
  const [riskFreePct, setRiskFreePct] = useState(25);
  const [contractSize, setContractSize] = useState(1000);
  const [includeFees, setIncludeFees] = useState(false);

  const [legs, setLegs] = useState([]);
  const [payoffResult, setPayoffResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  // Load initial presets & underlyings
  useEffect(() => {
    api
      .getUnderlyings()
      .then((res) => {
        const list = (res.results || []).filter((u) => Number(u.last_price) > 0);
        setUnderlyings(list);
      })
      .catch(() => {});

    loadPreset('bull_call_spread', 10000, 45, 30, 1000, 25, false);
  }, []);

  const loadPreset = useCallback(
    async (presetId, sp, volP, dte, cSize, rPct, fees) => {
      setLoading(true);
      setError('');
      try {
        const res = await api.evalStrategyPayoff({
          spot_price: Number(sp) || 10000,
          strategy_preset: presetId,
          volatility: Math.max(0.01, Number(volP) / 100),
          days_to_expiry: Number(dte),
          contract_size: Math.max(1, Number(cSize)),
          risk_free_rate: Number(rPct) / 100,
          include_fees: Boolean(fees),
        });
        if (res.presets) setPresets(res.presets);
        setLegs(res.legs || []);
        setPayoffResult(res);
      } catch (err) {
        setError(err.message || 'خطا در محاسبه استراتژی');
      } finally {
        setLoading(false);
      }
    },
    []
  );

  const evaluateCustomLegs = async (nextLegs = legs) => {
    if (!nextLegs.length) return;
    setLoading(true);
    setError('');
    try {
      const cleaned = nextLegs.map((lg) => ({
        instrument_type: lg.instrument_type,
        side: lg.side,
        quantity: Number(lg.quantity) || 1,
        strike: lg.instrument_type === 'UNDERLYING' ? null : Number(lg.strike) || Number(spotPrice),
        premium: Number(lg.premium) || 0,
        contract_size: lg.instrument_type === 'UNDERLYING' ? 1 : Number(lg.contract_size) || 1000,
        days_to_expiry: lg.instrument_type === 'UNDERLYING' ? null : Number(lg.days_to_expiry ?? daysToExpiry),
        volatility:
          lg.instrument_type === 'UNDERLYING'
            ? null
            : Number(lg.volatility ?? Math.max(0.01, Number(volatilityPct) / 100)),
      }));
      const res = await api.evalStrategyPayoff({
        spot_price: Number(spotPrice) || 10000,
        legs: cleaned,
        risk_free_rate: Number(riskFreePct) / 100,
        include_fees: includeFees,
      });
      setPayoffResult(res);
    } catch (err) {
      setError(err.message || 'خطا در محاسبه استراتژی سفارشی');
    } finally {
      setLoading(false);
    }
  };

  const handleSelectUnderlying = (ticker) => {
    setSelectedUnderlying(ticker);
    const u = underlyings.find((item) => item.ticker === ticker);
    if (u && u.last_price > 0) {
      setSpotPrice(u.last_price);
      loadPreset(selectedPreset, u.last_price, volatilityPct, daysToExpiry, contractSize, riskFreePct, includeFees);
    }
  };

  const handleSelectPreset = (pid) => {
    setSelectedPreset(pid);
    loadPreset(pid, spotPrice, volatilityPct, daysToExpiry, contractSize, riskFreePct, includeFees);
  };

  const updateLeg = (idx, field, val) => {
    setLegs((prev) =>
      prev.map((lg, i) => {
        if (i !== idx) return lg;
        const next = { ...lg, [field]: val };
        if (field === 'instrument_type' && val === 'UNDERLYING') {
          next.strike = null;
          next.contract_size = 1;
          next.premium = spotPrice;
        } else if (field === 'instrument_type' && lg.instrument_type === 'UNDERLYING') {
          next.strike = spotPrice;
          next.contract_size = contractSize;
          next.premium = Math.round(spotPrice * 0.05);
        }
        return next;
      })
    );
  };

  const addLeg = () => {
    setLegs((prev) => [
      ...prev,
      {
        instrument_type: 'CALL',
        side: 'LONG',
        quantity: 1,
        strike: Math.round(spotPrice / 10) * 10,
        premium: Math.round(spotPrice * 0.05),
        contract_size: contractSize,
        days_to_expiry: daysToExpiry,
        volatility: volatilityPct / 100,
      },
    ]);
  };

  const removeLeg = (idx) => {
    setLegs((prev) => prev.filter((_, i) => i !== idx));
  };

  const summary = payoffResult?.summary;
  const strikes = useMemo(
    () => legs.map((l) => Number(l.strike)).filter((k) => k > 0),
    [legs]
  );

  return (
    <div className="max-w-[1550px] mx-auto px-4 py-5 space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-bold flex items-center gap-2 text-slate-900 dark:text-slate-100">
            <Layers className="w-5 h-5 text-emerald-500" />
            استراتژی‌ساز اختیار معامله و نمودار بازدهی (Payoff Diagram)
          </h1>
          <p className="text-xs text-slate-500 mt-0.5">
            پشتیبانی از 16 استراتژی استاندارد + ساخت استراتژی چندپایه سفارشی، محاسبه سربه‌سر، کارمزد و یونانی‌های پرتفوی
          </p>
        </div>

        <label className="inline-flex items-center gap-2 text-xs px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 cursor-pointer">
          <input
            type="checkbox"
            checked={includeFees}
            onChange={(e) => {
              const checked = e.target.checked;
              setIncludeFees(checked);
              evaluateCustomLegs(legs);
            }}
          />
          <span>اعمال کارمزد تخمینی بورس</span>
        </label>
      </div>

      <CaveatNotice>
        نقطه سربه‌سر و حداکثر سود/زیان در سررسید به‌صورت دقیق محاسبه می‌شوند. مقدار سرمایه درگیر برآورد تحلیلی است و جایگزین وجه‌تضمین رسمی بورس کالا/تهران نیست.
      </CaveatNotice>

      <ErrorBanner error={error} />

      {/* Preset Selector Grid (16 Strategies) */}
      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="text-xs font-bold text-slate-700 dark:text-slate-200">
            انتخاب سریع از 16 الگوی استراتژی آماده
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <select
              value={selectedUnderlying}
              onChange={(e) => handleSelectUnderlying(e.target.value)}
              className="rounded-lg border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-2.5 py-1.5"
            >
              <option value="">دارایی پایه (دلخواه)</option>
              {underlyings.map((u) => (
                <option key={u.ins_code} value={u.ticker}>
                  {u.ticker} ({formatNumber(u.last_price)})
                </option>
              ))}
            </select>
            <div className="flex items-center gap-1">
              <span className="text-slate-500">Spot:</span>
              <input
                type="number"
                dir="ltr"
                value={spotPrice}
                onChange={(e) => setSpotPrice(Number(e.target.value) || 0)}
                className="w-24 font-mono rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent px-2 py-1"
              />
            </div>
            <div className="flex items-center gap-1">
              <span className="text-slate-500">IV%:</span>
              <input
                type="number"
                dir="ltr"
                value={volatilityPct}
                onChange={(e) => setVolatilityPct(Number(e.target.value) || 1)}
                className="w-16 font-mono rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent px-2 py-1"
              />
            </div>
            <div className="flex items-center gap-1">
              <span className="text-slate-500">DTE:</span>
              <input
                type="number"
                dir="ltr"
                value={daysToExpiry}
                onChange={(e) => setDaysToExpiry(Number(e.target.value) || 0)}
                className="w-16 font-mono rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent px-2 py-1"
              />
            </div>
            <button
              type="button"
              onClick={() => handleSelectPreset(selectedPreset)}
              className="px-2.5 py-1 rounded-lg bg-slate-200 dark:bg-slate-800 hover:bg-slate-300 dark:hover:bg-slate-700 font-medium"
            >
              بازسازی الگو
            </button>
          </div>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2">
          {presets.map((p) => {
            const active = selectedPreset === p.id;
            return (
              <button
                key={p.id}
                type="button"
                onClick={() => handleSelectPreset(p.id)}
                className={`text-right px-2.5 py-2 rounded-lg border text-[11px] transition-colors ${
                  active
                    ? 'border-emerald-500 bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 font-bold'
                    : 'border-slate-200 dark:border-slate-800 hover:border-slate-400 dark:hover:border-slate-600'
                }`}
              >
                <div className="truncate">{p.name_en}</div>
                <div className="text-[10px] text-slate-500 truncate mt-0.5">{p.outlook}</div>
              </button>
            );
          })}
        </div>
      </div>

      {/* KPIs + Payoff Chart */}
      {summary && (
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
          <KpiCard
            title="حداکثر سود (ریال)"
            value={summary.max_profit_unlimited ? 'نامحدود (∞)' : formatNumber(summary.max_profit, 0)}
            tone="positive"
          />
          <KpiCard
            title="حداکثر زیان (ریال)"
            value={summary.max_loss_unlimited ? 'نامحدود (-∞)' : formatNumber(summary.max_loss, 0)}
            tone="negative"
          />
          <KpiCard
            title={summary.position_cashflow_type === 'CREDIT' ? 'دریافتی خالص (Credit)' : 'پرداختی خالص (Debit)'}
            value={formatNumber(summary.net_initial_cashflow, 0)}
            subtext={`کارمزد: ${formatNumber(summary.total_estimated_fees, 0)}`}
          />
          <KpiCard
            title="نقاط سربه‌سر"
            value={
              summary.break_evens?.length
                ? summary.break_evens.map((b) => formatNumber(b, 0)).join(' / ')
                : '-'
            }
            tone="accent"
          />
          <KpiCard
            title="دلتا / تتا روزانه پرتفوی"
            value={`${formatNumber(summary.portfolio_greeks?.delta_shares_equiv, 1)} | ${formatNumber(summary.portfolio_greeks?.theta_daily, 0)}`}
            subtext="معادل سهم | ریال در روز"
          />
          <KpiCard
            title="سود/زیان در Spot فعلی"
            value={formatNumber(summary.current_spot_expiration_pnl, 0)}
            tone={summary.current_spot_expiration_pnl >= 0 ? 'positive' : 'negative'}
          />
        </div>
      )}

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
        <div className="xl:col-span-7 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4">
          <div className="text-xs font-bold mb-2">نمودار سود و زیان استراتژی</div>
          <PayoffChart
            curve={payoffResult?.curve || []}
            spotPrice={spotPrice}
            breakEvens={summary?.break_evens || []}
            strikes={strikes}
          />
        </div>

        {/* Multi-Leg Editor */}
        <div className="xl:col-span-5 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-3">
          <div className="flex items-center justify-between">
            <div className="text-xs font-bold">پایه‌های استراتژی ({legs.length})</div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={addLeg}
                className="px-2.5 py-1 rounded-lg border border-slate-300 dark:border-slate-700 text-xs hover:bg-slate-100 dark:hover:bg-slate-800"
              >
                + افزودن پایه
              </button>
              <button
                type="button"
                onClick={() => evaluateCustomLegs(legs)}
                disabled={loading || !legs.length}
                className="px-3 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold flex items-center gap-1"
              >
                {loading && <RefreshCw className="w-3 h-3 animate-spin" />}
                محاسبه نمودار
              </button>
            </div>
          </div>

          <div className="space-y-2.5 max-h-[380px] overflow-y-auto pr-0.5">
            {legs.map((lg, idx) => (
              <div
                key={`leg-${idx}`}
                className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-800/40 p-2.5 space-y-2 text-xs"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <select
                      value={lg.side}
                      onChange={(e) => updateLeg(idx, 'side', e.target.value)}
                      className={`rounded px-2 py-1 font-bold border ${
                        lg.side === 'LONG'
                          ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400'
                          : 'border-rose-500/40 bg-rose-500/10 text-rose-600 dark:text-rose-400'
                      }`}
                    >
                      <option value="LONG">خرید (Long)</option>
                      <option value="SHORT">فروش (Short)</option>
                    </select>
                    <select
                      value={lg.instrument_type}
                      onChange={(e) => updateLeg(idx, 'instrument_type', e.target.value)}
                      className="rounded border border-slate-300 dark:border-slate-700 bg-transparent px-2 py-1"
                    >
                      <option value="CALL">Call</option>
                      <option value="PUT">Put</option>
                      <option value="UNDERLYING">سهم پایه</option>
                    </select>
                  </div>
                  <button
                    type="button"
                    onClick={() => removeLeg(idx)}
                    className="text-rose-500 hover:text-rose-400 text-[11px]"
                  >
                    حذف
                  </button>
                </div>

                <div className="grid grid-cols-4 gap-2">
                  <div>
                    <label className="block text-[10px] text-slate-500">تعداد</label>
                    <input
                      type="number"
                      dir="ltr"
                      value={lg.quantity}
                      onChange={(e) => updateLeg(idx, 'quantity', Number(e.target.value))}
                      className="w-full font-mono rounded border border-slate-300 dark:border-slate-700 bg-transparent px-1.5 py-1"
                    />
                  </div>
                  {lg.instrument_type !== 'UNDERLYING' ? (
                    <div>
                      <label className="block text-[10px] text-slate-500">اعمال</label>
                      <input
                        type="number"
                        dir="ltr"
                        value={lg.strike ?? ''}
                        onChange={(e) => updateLeg(idx, 'strike', Number(e.target.value))}
                        className="w-full font-mono rounded border border-slate-300 dark:border-slate-700 bg-transparent px-1.5 py-1"
                      />
                    </div>
                  ) : (
                    <div>
                      <label className="block text-[10px] text-slate-500">نوع</label>
                      <div className="py-1 text-slate-400">سهم</div>
                    </div>
                  )}
                  <div>
                    <label className="block text-[10px] text-slate-500">پریمیوم/قیمت</label>
                    <input
                      type="number"
                      dir="ltr"
                      value={lg.premium}
                      onChange={(e) => updateLeg(idx, 'premium', Number(e.target.value))}
                      className="w-full font-mono rounded border border-slate-300 dark:border-slate-700 bg-transparent px-1.5 py-1"
                    />
                  </div>
                  <div>
                    <label className="block text-[10px] text-slate-500">اندازه</label>
                    <input
                      type="number"
                      dir="ltr"
                      value={lg.contract_size}
                      onChange={(e) => updateLeg(idx, 'contract_size', Number(e.target.value))}
                      className="w-full font-mono rounded border border-slate-300 dark:border-slate-700 bg-transparent px-1.5 py-1"
                    />
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
