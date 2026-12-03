import React, { useEffect, useState } from 'react';
import { api } from '../api/client';
import { FlaskConical, RefreshCw } from '../components/Icons';
import { CaveatNotice, ErrorBanner, KpiCard, Num } from '../components/TerminalUi';
import { formatNumber } from '../utils/formatters';

export default function CalculatorsPage() {
  const [contracts, setContracts] = useState([]);
  const [selectedCode, setSelectedCode] = useState('');

  // Shared parameters
  const [optionType, setOptionType] = useState('CALL');
  const [spotPrice, setSpotPrice] = useState('10000');
  const [strikePrice, setStrikePrice] = useState('10500');
  const [daysToExpiry, setDaysToExpiry] = useState('30');
  const [volatilityPct, setVolatilityPct] = useState('45');
  const [riskFreePct, setRiskFreePct] = useState('25');
  const [dividendPct, setDividendPct] = useState('0');
  const [marketPrice, setMarketPrice] = useState('720');

  const [bsResult, setBsResult] = useState(null);
  const [ivResult, setIvResult] = useState(null);
  const [loadingBs, setLoadingBs] = useState(false);
  const [loadingIv, setLoadingIv] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    api
      .getWatchlist({ status: 'active', sort_by: 'daily_value', sort_dir: 'desc', limit: 60 })
      .then((res) => setContracts(res.results || []))
      .catch(() => {});
  }, []);

  const calculateBlackScholes = async () => {
    setLoadingBs(true);
    setError('');
    try {
      const res = await api.calcBlackScholes({
        ins_code: selectedCode || '',
        option_type: optionType,
        spot_price: Number(spotPrice),
        strike_price: Number(strikePrice),
        days_to_expiry: Number(daysToExpiry),
        volatility: Math.max(0.001, Number(volatilityPct) / 100),
        risk_free_rate: Number(riskFreePct) / 100,
        dividend_yield: Number(dividendPct) / 100,
      });
      setBsResult(res.result);
    } catch (err) {
      setError(err.message || 'خطا در محاسبه بلک‌شولز');
    } finally {
      setLoadingBs(false);
    }
  };

  const calculateImpliedVol = async () => {
    setLoadingIv(true);
    setError('');
    try {
      const res = await api.calcImpliedVolatility({
        ins_code: selectedCode || '',
        option_type: optionType,
        market_price: Number(marketPrice),
        spot_price: Number(spotPrice),
        strike_price: Number(strikePrice),
        days_to_expiry: Math.max(0.5, Number(daysToExpiry)),
        risk_free_rate: Number(riskFreePct) / 100,
        dividend_yield: Number(dividendPct) / 100,
      });
      setIvResult(res.result);
    } catch (err) {
      setError(err.message || 'خطا در محاسبه نوسان ضمنی');
    } finally {
      setLoadingIv(false);
    }
  };

  useEffect(() => {
    calculateBlackScholes();
    calculateImpliedVol();
  }, []);

  const applyContract = (insCode) => {
    setSelectedCode(insCode);
    const c = contracts.find((item) => item.ins_code === insCode);
    if (!c) return;
    setOptionType(c.option_type);
    if (c.underlying_price > 0) setSpotPrice(String(c.underlying_price));
    setStrikePrice(String(c.strike_price));
    setDaysToExpiry(String(Math.max(1, c.days_to_maturity || 1)));
    const mkt = c.last_price > 0 ? c.last_price : c.close_price;
    if (mkt > 0) setMarketPrice(String(mkt));
  };

  return (
    <div className="max-w-[1440px] mx-auto px-4 py-5 space-y-5">
      <div>
        <h1 className="text-lg font-bold flex items-center gap-2 text-slate-900 dark:text-slate-100">
          <FlaskConical className="w-5 h-5 text-sky-500" />
          محاسبه‌گر قیمت‌گذاری بلک‌شولز، یونانی‌ها (Greeks) و نوسان ضمنی (IV)
        </h1>
        <p className="text-xs text-slate-500 mt-0.5">
          مدل قیمت‌گذاری اروپایی بلک‌شولز-مرتون با نرخ بهره بدون ریسک قابل تنظیم برای بازار سرمایه ایران
        </p>
      </div>

      <CaveatNotice>
        مقادیر این بخش خروجی <strong>نظری مدل بلک‌شولز-مرتون</strong> هستند و فیلد رسمی تابلوی بورس محسوب نمی‌شوند. به دلیل محدودیت فروش استقراضی سهام پایه، دامنه نوسان و حجم مبنا، قیمت بازار در بورس تهران ممکن است با قیمت نظری تفاوت معناداری داشته باشد.
      </CaveatNotice>

      <ErrorBanner error={error} />

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* Left Inputs */}
        <div className="lg:col-span-5 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-4">
          <div>
            <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">
              بارگذاری مشخصات از قرارداد فعال بازار (اختیاری)
            </label>
            <select
              value={selectedCode}
              onChange={(e) => applyContract(e.target.value)}
              className="w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-3 py-2 text-xs"
            >
              <option value="">ورود دستی پارامترها</option>
              {contracts.map((c) => (
                <option key={c.ins_code} value={c.ins_code}>
                  {c.symbol} — {c.underlying_ticker} ({c.option_type} @ {formatNumber(c.strike_price)})
                </option>
              ))}
            </select>
          </div>

          <div className="grid grid-cols-2 gap-3 text-xs">
            <div>
              <label className="block text-slate-500 mb-1">نوع قرارداد</label>
              <div className="grid grid-cols-2 rounded-lg overflow-hidden border border-slate-300 dark:border-slate-700">
                {['CALL', 'PUT'].map((t) => (
                  <button
                    key={t}
                    type="button"
                    onClick={() => setOptionType(t)}
                    className={`py-2 font-bold ${
                      optionType === t
                        ? t === 'CALL'
                          ? 'bg-emerald-600 text-white'
                          : 'bg-rose-600 text-white'
                        : 'bg-transparent text-slate-500'
                    }`}
                  >
                    {t === 'CALL' ? 'خرید (Call)' : 'فروش (Put)'}
                  </button>
                ))}
              </div>
            </div>

            <div>
              <label className="block text-slate-500 mb-1">روز تا سررسید (تقویمی)</label>
              <input
                type="number"
                dir="ltr"
                value={daysToExpiry}
                onChange={(e) => setDaysToExpiry(e.target.value)}
                className="w-full font-mono rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent px-3 py-2"
              />
            </div>

            <div>
              <label className="block text-slate-500 mb-1">قیمت سهم پایه (Spot - ریال)</label>
              <input
                type="number"
                dir="ltr"
                value={spotPrice}
                onChange={(e) => setSpotPrice(e.target.value)}
                className="w-full font-mono rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent px-3 py-2"
              />
            </div>

            <div>
              <label className="block text-slate-500 mb-1">قیمت اعمال (Strike - ریال)</label>
              <input
                type="number"
                dir="ltr"
                value={strikePrice}
                onChange={(e) => setStrikePrice(e.target.value)}
                className="w-full font-mono rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent px-3 py-2"
              />
            </div>

            <div>
              <label className="block text-slate-500 mb-1">نوسان سالانه (% Sigma)</label>
              <input
                type="number"
                step="0.5"
                dir="ltr"
                value={volatilityPct}
                onChange={(e) => setVolatilityPct(e.target.value)}
                className="w-full font-mono rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent px-3 py-2"
              />
            </div>

            <div>
              <label className="block text-slate-500 mb-1">نرخ بدون ریسک سالانه (% r)</label>
              <input
                type="number"
                step="0.5"
                dir="ltr"
                value={riskFreePct}
                onChange={(e) => setRiskFreePct(e.target.value)}
                className="w-full font-mono rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent px-3 py-2"
              />
            </div>

            <div>
              <label className="block text-slate-500 mb-1">بازده نقدی سالانه (% q)</label>
              <input
                type="number"
                step="0.5"
                dir="ltr"
                value={dividendPct}
                onChange={(e) => setDividendPct(e.target.value)}
                className="w-full font-mono rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent px-3 py-2"
              />
            </div>

            <div>
              <label className="block text-slate-500 mb-1">قیمت بازار اختیار (برای حل IV)</label>
              <input
                type="number"
                dir="ltr"
                value={marketPrice}
                onChange={(e) => setMarketPrice(e.target.value)}
                className="w-full font-mono rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent px-3 py-2"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-2.5 pt-2">
            <button
              type="button"
              onClick={calculateBlackScholes}
              disabled={loadingBs}
              className="py-2.5 px-3 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-bold flex items-center justify-center gap-1.5"
            >
              {loadingBs && <RefreshCw className="w-3.5 h-3.5 animate-spin" />}
              محاسبه بلک‌شولز و یونانی‌ها
            </button>
            <button
              type="button"
              onClick={calculateImpliedVol}
              disabled={loadingIv}
              className="py-2.5 px-3 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold flex items-center justify-center gap-1.5"
            >
              {loadingIv && <RefreshCw className="w-3.5 h-3.5 animate-spin" />}
              محاسبه نوسان ضمنی (IV)
            </button>
          </div>
        </div>

        {/* Right Outputs */}
        <div className="lg:col-span-7 space-y-4">
          {bsResult && (
            <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-4">
              <div className="flex items-center justify-between border-b border-slate-200 dark:border-slate-800 pb-2.5">
                <h2 className="text-sm font-bold">نتیجه ارزش‌گذاری نظری بلک‌شولز</h2>
                <span className="text-[11px] px-2 py-0.5 rounded bg-sky-500/15 text-sky-600 dark:text-sky-400 font-semibold">
                  وضعیت: {bsResult.moneyness_label}
                </span>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                <KpiCard title="ارزش نظری (ریال)" value={formatNumber(bsResult.theoretical_price, 2)} tone="accent" />
                <KpiCard title="ارزش ذاتی" value={formatNumber(bsResult.intrinsic_value, 2)} />
                <KpiCard title="ارزش زمانی" value={formatNumber(bsResult.time_value, 2)} />
                <KpiCard title="نقطه سربه‌سر" value={formatNumber(bsResult.break_even_price, 1)} />
              </div>

              <div>
                <div className="text-xs font-semibold text-slate-600 dark:text-slate-300 mb-2">حساسیت‌ها (Greeks)</div>
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5 text-xs">
                  {[
                    { label: 'Delta (Δ)', val: formatNumber(bsResult.delta, 4), desc: 'تغییر قیمت به ازای 1 ریال تغییر سهم' },
                    { label: 'Gamma (Γ)', val: formatNumber(bsResult.gamma, 6), desc: 'نرخ تغییر دلتا' },
                    { label: 'Theta روزانه (Θ)', val: formatNumber(bsResult.theta_daily, 2), desc: 'افت زمانی هر روز تقویمی (ریال)' },
                    { label: 'Vega (1% نوسان)', val: formatNumber(bsResult.vega_per_1pct, 2), desc: 'تغییر به ازای +1% نوسان' },
                    { label: 'Rho (1% نرخ بهره)', val: formatNumber(bsResult.rho_per_1pct, 2), desc: 'تغییر به ازای +1% نرخ بدون ریسک' },
                    {
                      label: 'اهرم / احتمال ITM',
                      val: `${bsResult.leverage !== null ? formatNumber(bsResult.leverage, 2) + 'x' : '-'} | ${formatNumber(bsResult.prob_itm_risk_neutral * 100, 1)}%`,
                      desc: 'اهرم نظری و احتمال خنثی ریسک',
                    },
                  ].map((g) => (
                    <div key={g.label} className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-800/40 p-2.5">
                      <div className="text-[11px] text-slate-500">{g.label}</div>
                      <div className="text-sm font-bold mt-0.5 text-slate-900 dark:text-slate-100">
                        <Num>{g.val}</Num>
                      </div>
                      <div className="text-[10px] text-slate-400 mt-0.5">{g.desc}</div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {ivResult && (
            <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-3">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-bold">حل‌گر نوسان ضمنی (Implied Volatility)</h2>
                <span
                  className={`text-[11px] px-2 py-0.5 rounded font-semibold ${
                    ivResult.converged
                      ? 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400'
                      : 'bg-rose-500/15 text-rose-600 dark:text-rose-400'
                  }`}
                >
                  {ivResult.status}
                </span>
              </div>

              {ivResult.converged ? (
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <KpiCard
                    title="نوسان ضمنی سالانه (IV)"
                    value={`${formatNumber(ivResult.implied_volatility_pct, 2)}%`}
                    tone="positive"
                    subtext={`تکرار همگرایی: ${ivResult.iterations}`}
                  />
                  <KpiCard
                    title="خطای قیمتی باقیمانده"
                    value={formatNumber(ivResult.pricing_error, 6)}
                    subtext="بر حسب ریال"
                  />
                  <KpiCard
                    title="دلتا در IV حل‌شده"
                    value={ivResult.greeks ? formatNumber(ivResult.greeks.delta, 4) : '-'}
                  />
                </div>
              ) : (
                <div className="rounded-lg border border-rose-500/30 bg-rose-500/5 p-3 text-xs text-rose-700 dark:text-rose-300 space-y-1">
                  <div className="font-semibold">نوسان ضمنی قابل استخراج نیست ({ivResult.status})</div>
                  <div>{ivResult.reason}</div>
                  {ivResult.lower_bound !== undefined && (
                    <div>
                      محدوده بدون آربیتراژ نظری: <Num>[{formatNumber(ivResult.lower_bound, 2)} , {formatNumber(ivResult.upper_bound, 2)}]</Num>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
