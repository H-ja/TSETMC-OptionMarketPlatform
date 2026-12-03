import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Activity,
  BrandLogo,
  CandlestickChart as ChartIcon,
  FlaskConical,
  Layers,
  ShieldCheck,
  TrendingUp,
} from './Icons';
import { useTerminal } from '../context/TerminalContext';
import { formatNumber } from '../utils/formatters';
import { Num } from './TerminalUi';

const SAMPLE_CANDLES = [
  { x: 26, open: 108, close: 92, high: 114, low: 86, up: true, delay: '0s' },
  { x: 52, open: 92, close: 99, high: 103, low: 88, up: false, delay: '0.4s' },
  { x: 78, open: 99, close: 79, high: 102, low: 74, up: true, delay: '0.8s' },
  { x: 104, open: 79, close: 66, high: 84, low: 61, up: true, delay: '1.2s' },
  { x: 130, open: 66, close: 75, high: 78, low: 63, up: false, delay: '1.6s' },
  { x: 156, open: 75, close: 55, high: 77, low: 49, up: true, delay: '2.0s' },
  { x: 182, open: 55, close: 44, high: 59, low: 40, up: true, delay: '2.4s' },
  { x: 208, open: 44, close: 52, high: 55, low: 39, up: false, delay: '2.8s' },
  { x: 234, open: 52, close: 33, high: 54, low: 28, up: true, delay: '3.2s' },
  { x: 260, open: 33, close: 26, high: 36, low: 22, up: true, delay: '3.6s' },
];

const GREEK_PILLARS = [
  {
    symbol: 'Δ',
    name: 'Delta',
    title: 'حساسیت به قیمت سهم پایه',
    desc: 'نرخ تغییر تئوریک ارزش قرارداد اختیار به‌ازای یک واحد تغییر در قیمت دارایی پایه.',
    tone: 'text-[#00D4AA] border-[#00D4AA]/30 bg-[#00D4AA]/10',
  },
  {
    symbol: 'Γ',
    name: 'Gamma',
    title: 'شتاب تغییرات دلتا (تحدب)',
    desc: 'میزان حساسیت دلتا نسبت به نوسان سهم پایه؛ ابزاری کلیدی برای کنترل ریسک در نزدیکی سررسید و ATM.',
    tone: 'text-sky-400 border-sky-400/30 bg-sky-500/10',
  },
  {
    symbol: 'Θ',
    name: 'Theta',
    title: 'فرسایش زمانی قرارداد',
    desc: 'مقدار کاهش ارزش زمانی اختیار با گذر هر روز تقویمی تا سررسید؛ شاهرگ استراتژی‌های فروش اختیار.',
    tone: 'text-[#FF4D6A] border-[#FF4D6A]/30 bg-[#FF4D6A]/10',
  },
  {
    symbol: 'ν',
    name: 'Vega',
    title: 'حساسیت به نوسان ضمنی (IV)',
    desc: 'میزان تغییر قیمت اختیار در ازای تغییر نوسان ضمنی مورد انتظار بازار بورس تهران.',
    tone: 'text-amber-400 border-amber-400/30 bg-amber-500/10',
  },
];

const CAPABILITIES = [
  {
    icon: ChartIcon,
    title: 'کندل‌استیک و ریزمعاملات دقیق',
    desc: 'پالایش معاملات باطل‌شده و تکراری و ذخیره‌سازی ستونی Parquet با موتور DuckDB برای رسم آنی کندل‌های ۱ تا ۶۰ دقیقه.',
    badge: 'DuckDB + Parquet',
  },
  {
    icon: FlaskConical,
    title: 'محاسبات بلک‌شولز و نوسان ضمنی',
    desc: 'حل عددی نوسان ضمنی (IV) و محاسبه پارامترهای تحلیلی بر اساس نرخ بدون ریسک، فاصله تا سررسید و قیمت دارایی پایه.',
    badge: 'Quantitative Engine',
  },
  {
    icon: Layers,
    title: 'موتور ۱۶ استراتژی ترکیبی',
    desc: 'طراحی و شبیه‌سازی منحنی بازدهی (Payoff) در سررسید و لحظه‌ای برای اسپردها، استرادل، باترفلای، آیرون‌کندور و ترکیب‌های دلخواه.',
    badge: '16 Strategy Presets',
  },
  {
    icon: ShieldCheck,
    title: 'پایش کیفیت داده و بازپخش تاریخ',
    desc: 'تطبیق مستمر تعداد معاملات پاک‌سازی‌شده با آمار رسمی تابلوی TSETMC و امکان بازپخش اسنپ‌شات تاریخ‌های معاملاتی گذشته.',
    badge: 'Audit & Replay',
  },
];

export default function AboutUsModal({ isOpen, onClose }) {
  const navigate = useNavigate();
  const { healthStats } = useTerminal();
  const [rendered, setRendered] = useState(isOpen);
  const [closing, setClosing] = useState(false);
  const [activeGreek, setActiveGreek] = useState(0);

  useEffect(() => {
    if (isOpen) {
      setRendered(true);
      setClosing(false);
      return undefined;
    }
    if (rendered) {
      setClosing(true);
      const t = setTimeout(() => {
        setRendered(false);
        setClosing(false);
      }, 210);
      return () => clearTimeout(t);
    }
    return undefined;
  }, [isOpen, rendered]);

  useEffect(() => {
    if (!rendered) return undefined;
    const onKeyDown = (e) => {
      if (e.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [rendered, onClose]);

  if (!rendered) return null;

  const contractsCount = Number(healthStats?.contracts_count || 0);
  const underlyingsCount = Number(healthStats?.underlyings_count || 0);
  const replayDaysCount = Array.isArray(healthStats?.available_replay_dates)
    ? healthStats.available_replay_dates.length
    : 0;

  const jumpTo = (path) => {
    onClose();
    navigate(path);
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="about-modal-title"
      className={`fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-6 overflow-y-auto backdrop-blur-md bg-slate-950/60 dark:bg-[#07090D]/75 ${
        closing ? 'animate-obs-backdrop-out' : 'animate-obs-backdrop-in'
      }`}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      {/* Modal Shell */}
      <div
        className={`relative w-full max-w-5xl max-h-[90vh] overflow-y-auto rounded-lg border border-slate-300/60 dark:border-white/15 bg-white/95 dark:bg-[#0D1117]/95 backdrop-blur-xl shadow-2xl text-slate-900 dark:text-[#F1F5F9] ${
          closing ? 'animate-obs-modal-out' : 'animate-obs-modal-in'
        }`}
      >
        {/* Subtle Trading Background Pattern Layer (Grid + Low-Opacity Candles + Volatility Curve) */}
        <svg
          aria-hidden="true"
          viewBox="0 0 960 640"
          preserveAspectRatio="none"
          className="pointer-events-none absolute inset-0 w-full h-full opacity-[0.06] dark:opacity-[0.075]"
        >
          <defs>
            <pattern id="aboutObsGrid" width="36" height="36" patternUnits="userSpaceOnUse">
              <path d="M 36 0 L 0 0 0 36" fill="none" stroke="currentColor" strokeWidth="0.6" />
            </pattern>
          </defs>
          <rect width="960" height="640" fill="url(#aboutObsGrid)" />
          <path
            d="M 40 480 C 200 430, 320 510, 490 360 S 740 240, 920 150"
            fill="none"
            stroke="#00D4AA"
            strokeWidth="2.5"
          />
          <path
            d="M 40 200 Q 480 420 920 180"
            fill="none"
            stroke="#F59E0B"
            strokeWidth="1.8"
            strokeDasharray="6 6"
          />
          <rect x="140" y="390" width="12" height="58" rx="2" fill="#00D4AA" />
          <rect x="210" y="340" width="12" height="72" rx="2" fill="#FF4D6A" />
          <rect x="640" y="210" width="12" height="64" rx="2" fill="#00D4AA" />
          <rect x="710" y="170" width="12" height="82" rx="2" fill="#00D4AA" />
        </svg>

        {/* Sticky Modal Top Chrome */}
        <div className="sticky top-0 z-20 flex items-center justify-between gap-3 px-5 py-3 border-b border-slate-200 dark:border-white/10 bg-white/90 dark:bg-[#0D1117]/90 backdrop-blur-md">
          <div className="flex items-center gap-2.5">
            <BrandLogo className="w-7 h-7 shrink-0" />
            <div className="flex items-center gap-2">
              <span className="text-xs font-extrabold">درباره ترمینال اختیار بورس</span>
              <span className="hidden sm:inline-block px-2 py-0.5 rounded bg-emerald-500/12 text-emerald-700 dark:text-[#00D4AA] border border-emerald-500/25 text-[11px] font-mono leading-normal">
                TSETMC QUANT DESK
              </span>
            </div>
          </div>

          <button
            type="button"
            onClick={onClose}
            aria-label="بستن پنجره درباره ما"
            className="h-8 px-3 rounded-md border border-slate-300 dark:border-white/10 bg-slate-50 dark:bg-[#131820] hover:bg-slate-100 dark:hover:bg-[#1B222D] text-xs font-semibold inline-flex items-center gap-1.5 leading-normal transition-colors"
          >
            <span>بستن</span>
            <span className="font-mono text-[11px] opacity-70" dir="ltr">ESC</span>
          </button>
        </div>

        {/* Main Scrollable Content */}
        <div className="relative z-10 p-5 sm:p-7 space-y-7">
          {/* SECTION 1: HERO SECTION */}
          <section className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-center">
            <div className="lg:col-span-7 space-y-3.5">
              <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded bg-[#00D4AA]/10 border border-[#00D4AA]/25 text-emerald-700 dark:text-[#00D4AA] text-xs font-bold leading-normal">
                <Activity className="w-3.5 h-3.5" />
                <span>تحلیل کمی و داده‌های ریزمعاملات بازار آپشن ایران</span>
              </div>

              <h2 id="about-modal-title" className="text-xl sm:text-2xl font-black text-slate-900 dark:text-white">
                زیرساخت تحلیلی و ترمینال تخصصی معاملات اختیار معامله بورس تهران
              </h2>

              <p className="text-xs sm:text-sm text-slate-600 dark:text-slate-300">
                این پلتفرم با تمرکز بر دقت داده، سرعت پردازش و شفافیت مدل‌های ریاضی طراحی شده است تا تحلیل‌گران و معامله‌گران آپشن بتوانند داده‌های تیک TSETMC، منحنی نوسان ضمنی، حساسیت‌های یونانی (Greeks) و استراتژی‌های ترکیبی را در یک میزکار یکپارچه رصد کنند.
              </p>

              {/* Platform Architecture / Real Database Telemetry Strip */}
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5 pt-1">
                <div className="rounded-md border border-slate-200 dark:border-white/10 bg-slate-50/90 dark:bg-[#131820]/90 px-3 py-2">
                  <div className="text-[11px] text-slate-500 dark:text-[#7D899B]">قراردادهای ثبت‌شده</div>
                  <div className="text-sm font-bold text-[#00D4AA] mt-0.5">
                    {contractsCount > 0 ? <Num>{formatNumber(contractsCount)}</Num> : <Num>TSETMC</Num>}
                  </div>
                </div>
                <div className="rounded-md border border-slate-200 dark:border-white/10 bg-slate-50/90 dark:bg-[#131820]/90 px-3 py-2">
                  <div className="text-[11px] text-slate-500 dark:text-[#7D899B]">دارایی‌های پایه</div>
                  <div className="text-sm font-bold text-slate-900 dark:text-slate-100 mt-0.5">
                    {underlyingsCount > 0 ? <Num>{formatNumber(underlyingsCount)}</Num> : <Num>TSE Core</Num>}
                  </div>
                </div>
                <div className="col-span-2 sm:col-span-1 rounded-md border border-slate-200 dark:border-white/10 bg-slate-50/90 dark:bg-[#131820]/90 px-3 py-2">
                  <div className="text-[11px] text-slate-500 dark:text-[#7D899B]">آرشیو روزهای بازپخش</div>
                  <div className="text-sm font-bold text-amber-400 mt-0.5">
                    {replayDaysCount > 0 ? (
                      <>
                        <Num>{formatNumber(replayDaysCount)}</Num> روز
                      </>
                    ) : (
                      'Parquet Replay'
                    )}
                  </div>
                </div>
              </div>
            </div>

            {/* Sophisticated Animated Illustrative Financial Chart Card */}
            <div className="lg:col-span-5 relative rounded-lg border border-slate-200 dark:border-white/10 bg-slate-100/80 dark:bg-[#080B10]/90 p-3.5 overflow-hidden shadow-lg">
              <div className="flex items-center justify-between gap-2 pb-2 border-b border-slate-200 dark:border-white/10 text-[11px]">
                <span className="font-bold text-slate-700 dark:text-slate-200">الگوی کندل و روند قیمتی</span>
                <span className="px-2 py-0.5 rounded bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-500/30 font-semibold leading-normal">
                  نمودار نمایشی (Sample Model)
                </span>
              </div>

              {/* Floating Conceptual Quantitative Badges */}
              <div className="relative mt-2">
                <div className="animate-obs-float absolute top-2 right-2 z-10 px-2 py-1 rounded bg-[#0D1117]/90 border border-[#00D4AA]/35 text-[11px] font-mono text-[#00D4AA] shadow-sm leading-normal">
                  IV Skew • Model
                </div>
                <div
                  className="animate-obs-float absolute bottom-3 left-2 z-10 px-2 py-1 rounded bg-[#0D1117]/90 border border-white/15 text-[11px] font-mono text-slate-300 shadow-sm leading-normal"
                  style={{ animationDelay: '1.8s' }}
                >
                  Δ / Γ / Θ / ν
                </div>

                <svg viewBox="0 0 288 156" className="w-full h-44 block">
                  {/* Horizontal Gridlines */}
                  {[28, 60, 92, 124].map((y) => (
                    <line
                      key={y}
                      x1="12"
                      y1={y}
                      x2="276"
                      y2={y}
                      stroke="rgba(125,137,155,0.18)"
                      strokeDasharray="3 3"
                    />
                  ))}

                  {/* Illustrative Candlesticks (Green & Red) */}
                  {SAMPLE_CANDLES.map((c) => {
                    const col = c.up ? '#00D4AA' : '#FF4D6A';
                    const top = Math.min(c.open, c.close);
                    const h = Math.max(6, Math.abs(c.close - c.open));
                    return (
                      <g key={c.x} className="animate-obs-candle" style={{ animationDelay: c.delay }}>
                        <line x1={c.x} y1={c.high} x2={c.x} y2={c.low} stroke={col} strokeWidth="1.6" />
                        <rect x={c.x - 5} y={top} width="10" height={h} rx="1.5" fill={col} />
                      </g>
                    );
                  })}

                  {/* Animated Price Trend Curve */}
                  <path
                    d="M 24 114 C 72 108, 108 82, 148 76 S 214 48, 264 24"
                    fill="none"
                    stroke="#F59E0B"
                    strokeWidth="2.2"
                    strokeLinecap="round"
                    className="animate-obs-chart-draw"
                  />
                  <circle cx="264" cy="24" r="3.5" fill="#F59E0B" />
                </svg>
              </div>
            </div>
          </section>

          {/* SECTION 2: OUR MISSION */}
          <section className="rounded-lg border border-slate-200 dark:border-white/10 bg-slate-50/80 dark:bg-[#131820]/65 p-5 grid grid-cols-1 lg:grid-cols-12 gap-5 items-center">
            <div className="lg:col-span-7 space-y-2.5">
              <div className="text-xs font-bold text-emerald-700 dark:text-[#00D4AA]">مأموریت ما</div>
              <h3 className="text-base sm:text-lg font-extrabold text-slate-900 dark:text-white">
                تبدیل داده‌های خام معاملاتی به بینش تصمیم‌سازی قابل اتکا
              </h3>
              <p className="text-xs sm:text-sm text-slate-600 dark:text-slate-300">
                در بازار اختیار معامله، اختلاف چند دقیقه‌ای در کندل‌ها یا نادیده‌گرفتن معاملات ابطال‌شده می‌تواند برآورد ارزش زمانی و نوسان ضمنی را منحرف کند. هدف این پلتفرم، ارائه زیرساختی مهندسی‌شده برای پالایش داده‌های تیک، بازسازی کندل‌ها با DuckDB و نمایش بی‌ابهام ریسک استراتژی‌هاست.
              </p>
            </div>

            {/* Illustrative Payoff Diagram */}
            <div className="lg:col-span-5 rounded-md border border-slate-200 dark:border-white/10 bg-white dark:bg-[#0D1117] p-3.5">
              <div className="flex items-center justify-between text-[11px] mb-1.5">
                <span className="font-semibold text-slate-600 dark:text-[#7D899B]">نمودار شماتیک بازدهی اختیار (Payoff)</span>
                <span className="text-slate-400 font-mono">Illustrative</span>
              </div>
              <svg viewBox="0 0 300 105" className="w-full h-24 block">
                <line x1="16" y1="62" x2="284" y2="62" stroke="rgba(125,137,155,0.3)" strokeDasharray="4 3" />
                <line x1="145" y1="14" x2="145" y2="94" stroke="rgba(125,137,155,0.22)" />
                {/* Long Call Kink */}
                <path
                  d="M 24 78 L 145 78 L 270 18"
                  fill="none"
                  stroke="#00D4AA"
                  strokeWidth="2.4"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  className="animate-obs-chart-draw"
                />
                {/* Protective Put Hedge Illustration */}
                <path
                  d="M 24 28 L 145 74 L 270 74"
                  fill="none"
                  stroke="#FF4D6A"
                  strokeWidth="1.6"
                  strokeDasharray="4 3"
                  opacity="0.75"
                />
                <circle cx="145" cy="78" r="4" fill="#0D1117" stroke="#00D4AA" strokeWidth="2.2" />
                <text x="150" y="96" fontSize="11" fill="#7D899B" fontFamily="JetBrains Mono, monospace">Strike K</text>
              </svg>
            </div>
          </section>

          {/* SECTION 3: PLATFORM CAPABILITIES */}
          <section className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div>
                <div className="text-xs font-bold text-emerald-700 dark:text-[#00D4AA]">توانمندی‌های پلتفرم</div>
                <h3 className="text-base font-extrabold text-slate-900 dark:text-white">
                  ابزارهای تخصصی مهندسی‌شده برای تحلیل آپشن
                </h3>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              {CAPABILITIES.map((cap) => {
                const Icon = cap.icon;
                return (
                  <div
                    key={cap.title}
                    className="group rounded-lg border border-slate-200 dark:border-white/10 bg-slate-50/70 dark:bg-[#131820]/70 hover:bg-white dark:hover:bg-[#131820] hover:border-[#00D4AA]/40 hover:-translate-y-0.5 transition-all duration-200 p-4 space-y-2"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2.5">
                        <div className="w-8 h-8 rounded-md bg-[#00D4AA]/12 border border-[#00D4AA]/25 text-[#00D4AA] flex items-center justify-center shrink-0 group-hover:scale-105 transition-transform">
                          <Icon className="w-4 h-4" />
                        </div>
                        <h4 className="text-xs sm:text-sm font-bold text-slate-900 dark:text-slate-100">
                          {cap.title}
                        </h4>
                      </div>
                      <span className="text-[11px] font-mono text-slate-500 dark:text-[#7D899B] leading-normal">
                        {cap.badge}
                      </span>
                    </div>
                    <p className="text-xs text-slate-600 dark:text-slate-300">{cap.desc}</p>
                  </div>
                );
              })}
            </div>
          </section>

          {/* SECTION 4: MARKET INTELLIGENCE & GREEKS */}
          <section className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="text-xs font-bold text-emerald-700 dark:text-[#00D4AA]">هوش بازار و حساسیت‌های یونانی</div>
                <h3 className="text-base font-extrabold text-slate-900 dark:text-white">
                  درک ساختار نوسان ضمنی و پارامترهای Greeks
                </h3>
              </div>
              <span className="px-2 py-0.5 rounded bg-slate-100 dark:bg-[#131820] border border-slate-200 dark:border-white/10 text-[11px] text-slate-500 dark:text-[#7D899B] leading-normal">
                مدل آموزشی و نمایشی • غیرمعاملاتی
              </span>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-12 gap-3.5 items-stretch">
              {/* Interactive Greek Pillars */}
              <div className="lg:col-span-7 grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                {GREEK_PILLARS.map((g, idx) => {
                  const isActive = activeGreek === idx;
                  return (
                    <button
                      key={g.name}
                      type="button"
                      onMouseEnter={() => setActiveGreek(idx)}
                      onFocus={() => setActiveGreek(idx)}
                      onClick={() => setActiveGreek(idx)}
                      className={`text-right rounded-md border p-3.5 transition-all duration-150 ${
                        isActive
                          ? 'bg-white dark:bg-[#131820] border-[#00D4AA]/45 shadow-md'
                          : 'bg-slate-50/70 dark:bg-[#0A0E14] border-slate-200 dark:border-white/10 hover:border-white/20'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2 mb-1">
                        <span className="text-xs font-bold text-slate-900 dark:text-slate-100">{g.title}</span>
                        <span className={`px-2 py-0.5 rounded border font-mono text-xs font-black leading-normal ${g.tone}`} dir="ltr">
                          {g.symbol} {g.name}
                        </span>
                      </div>
                      <p className="text-xs text-slate-600 dark:text-[#94A3B8]">{g.desc}</p>
                    </button>
                  );
                })}
              </div>

              {/* Volatility Smile Sample Curve */}
              <div className="lg:col-span-5 rounded-md border border-slate-200 dark:border-white/10 bg-slate-50 dark:bg-[#080B10] p-4 flex flex-col justify-between gap-2">
                <div className="flex items-center justify-between text-[11px]">
                  <span className="font-bold text-slate-700 dark:text-slate-200">لبخند نوسان ضمنی (Volatility Smile)</span>
                  <span className="text-amber-500 font-mono">Sample Curve</span>
                </div>

                <svg viewBox="0 0 320 130" className="w-full h-32 block">
                  {[25, 55, 85, 110].map((y) => (
                    <line key={y} x1="16" y1={y} x2="304" y2={y} stroke="rgba(125,137,155,0.16)" strokeDasharray="3 3" />
                  ))}
                  <line x1="160" y1="16" x2="160" y2="112" stroke="rgba(245,158,11,0.35)" strokeDasharray="3 3" />
                  {/* Smooth IV Smile */}
                  <path
                    d="M 24 28 Q 160 124 296 34"
                    fill="none"
                    stroke="#00D4AA"
                    strokeWidth="2.5"
                    strokeLinecap="round"
                    className="animate-obs-chart-draw"
                  />
                  {/* Theoretical Normal Curve Underlay */}
                  <path
                    d="M 24 106 C 95 106, 120 34, 160 34 S 225 106, 296 106"
                    fill="none"
                    stroke="#38BDF8"
                    strokeWidth="1.5"
                    strokeDasharray="4 4"
                    opacity="0.7"
                  />
                  <circle cx="160" cy="79" r="4" fill="#F59E0B" />
                  <text x="148" y="124" fontSize="11" fill="#F59E0B" fontFamily="JetBrains Mono, monospace">ATM</text>
                  <text x="24" y="124" fontSize="11" fill="#7D899B" fontFamily="JetBrains Mono, monospace">ITM / OTM</text>
                  <text x="244" y="124" fontSize="11" fill="#7D899B" fontFamily="JetBrains Mono, monospace">OTM / ITM</text>
                </svg>

                <div className="text-[11px] text-slate-500 dark:text-[#7D899B]">
                  نمایش مفهومی تغییر نوسان ضمنی در سررسیدهای مختلف؛ برای محاسبه اعداد واقعی قراردادها از صفحه تاریخچه و ماشین‌حساب استفاده کنید.
                </div>
              </div>
            </div>
          </section>

          {/* SECTION 5: CLOSING SECTION */}
          <section className="rounded-lg border border-emerald-500/25 bg-gradient-to-l from-[#00D4AA]/10 via-transparent to-sky-500/10 p-5 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
            <div className="space-y-1">
              <div className="flex items-center gap-2">
                <TrendingUp className="w-4 h-4 text-[#00D4AA]" />
                <h3 className="text-sm sm:text-base font-extrabold text-slate-900 dark:text-white">
                  تحلیل دقیق، شفافیت داده و تصمیم‌گیری مبتنی بر مدل
                </h3>
              </div>
              <p className="text-xs text-slate-600 dark:text-slate-300">
                تمام ابزارهای تحلیلی پلتفرم آماده استفاده مستقیم روی داده‌های ثبت‌شده بازار اختیار معامله هستند.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2 shrink-0">
              <button
                type="button"
                onClick={() => jumpTo('/workspace')}
                className="px-4 py-2 rounded-md bg-[#00B38F] hover:bg-[#00D4AA] text-[#04140E] text-xs font-black transition-colors leading-normal"
              >
                ورود به میزکار
              </button>
              <button
                type="button"
                onClick={() => jumpTo('/calculators')}
                className="px-3.5 py-2 rounded-md border border-slate-300 dark:border-white/15 bg-white dark:bg-[#131820] hover:border-[#00D4AA]/40 text-xs font-bold transition-colors leading-normal"
              >
                ماشین‌حساب بلک‌شولز
              </button>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
