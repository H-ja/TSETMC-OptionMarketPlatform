import React, { useState } from 'react';
import { Link, NavLink, useLocation } from 'react-router-dom';
import {
  Activity,
  BrandLogo,
  Building2,
  CandlestickChart as ChartIcon,
  ExternalLink,
  FlaskConical,
  Grid2x2,
  History,
  Info,
  KeyRound,
  Layers,
  LayoutGrid,
  Moon,
  RefreshCw,
  ShieldCheck,
  Sun,
  TrendingUp,
  User,
} from './Icons';
import { useTerminal } from '../context/TerminalContext';
import { formatIsoDateTime, formatNumber, formatTradeDateLabel } from '../utils/formatters';
import { Num } from './TerminalUi';

const NAV_ITEMS = [
  { to: '/workspace', label: 'میزکار', icon: LayoutGrid },
  { to: '/overview', label: 'نمای بازار', icon: TrendingUp },
  { to: '/options/watchlist', matchPrefix: '/options', label: 'بازار اختیار', icon: ChartIcon },
  { to: '/calculators', label: 'ماشین‌حساب', icon: FlaskConical },
  { to: '/strategies', label: 'استراتژی‌ساز', icon: Layers },
  { to: '/history', label: 'تاریخچه و نوسان', icon: History },
  { to: '/stocks', label: 'سهام پایه', icon: Building2 },
  { to: '/market-map', label: 'نقشه بازار', icon: Grid2x2 },
  { to: '/data-quality', label: 'پایش داده', icon: ShieldCheck },
];

export default function Navbar() {
  const location = useLocation();
  const {
    darkMode,
    setDarkMode,
    replayDate,
    setReplayDate,
    availableDates,
    healthStats,
    syncState,
    isSyncing,
    syncToast,
    dismissSyncToast,
    refreshLiveData,
    user,
    aboutOpen,
    setAboutOpen,
  } = useTerminal();

  const lastSyncedLabel = syncState?.last_synced_at ? formatIsoDateTime(syncState.last_synced_at) : 'نامشخص';
  const syncStatus = String(syncState?.last_sync_status || '').toLowerCase();

  const statusTone = isSyncing
    ? 'bg-sky-500/15 text-sky-600 dark:text-sky-400 border-sky-500/30'
    : syncStatus === 'failed'
      ? 'bg-rose-500/15 text-rose-600 dark:text-[#FF8599] border-rose-500/30'
      : 'bg-emerald-500/12 text-emerald-700 dark:text-[#00D4AA] border-emerald-500/30';

  const statusLabel = isSyncing
    ? 'در حال همگام‌سازی'
    : syncStatus === 'failed'
      ? 'خطا در همگام‌سازی'
      : 'آنلاین';

  return (
    <header className="sticky top-0 z-40 border-b border-slate-200 dark:border-white/10 bg-white/95 dark:bg-[#0D1117]/95 backdrop-blur-sm">
      <div className="max-w-[1760px] mx-auto px-3 sm:px-4 h-12 flex items-center justify-between gap-2">
        {/* Brand + Icon C (Strike Skew) */}
        <Link to="/workspace" className="flex items-center gap-2.5 shrink-0">
          <BrandLogo className="w-8 h-8 shrink-0" />
          <div className="leading-snug">
            <div className="text-xs font-extrabold text-slate-900 dark:text-[#F1F5F9]">
              ترمینال اختیار بورس
            </div>
            <div className="hidden sm:block text-[10px] font-mono text-slate-500 dark:text-[#7D899B] tracking-wide leading-tight">
              TSETMC OPTIONS DESK
            </div>
          </div>
        </Link>

        {/* Right Controls */}
        <div className="flex items-center gap-1.5 shrink-0">
          {availableDates.length > 0 && (
            <div
              title="تاریخ بازپخش اسنپ‌شات معاملاتی"
              className="relative hidden md:inline-flex items-center justify-between gap-2 shrink-0 h-8 min-w-[126px] rounded-md border border-slate-300 dark:border-white/10 bg-slate-50 dark:bg-[#131820] hover:bg-slate-100 dark:hover:bg-[#1B222D] text-slate-800 dark:text-slate-200 px-2.5 transition-colors"
            >
              <span dir="ltr" className="text-[11px] font-mono tabular-nums leading-none pointer-events-none">
                {formatTradeDateLabel(replayDate)}
              </span>
              <svg
                viewBox="0 0 20 20"
                fill="currentColor"
                aria-hidden="true"
                className="w-3.5 h-3.5 text-slate-400 shrink-0 pointer-events-none"
              >
                <path
                  fillRule="evenodd"
                  d="M5.23 7.21a.75.75 0 011.06.02L10 11.168l3.71-3.938a.75.75 0 111.08 1.04l-4.25 4.5a.75.75 0 01-1.08 0l-4.25-4.5a.75.75 0 01.02-1.06z"
                  clipRule="evenodd"
                />
              </svg>
              <select
                dir="ltr"
                value={replayDate}
                onChange={(e) => setReplayDate(e.target.value)}
                aria-label="تاریخ بازپخش اسنپ‌شات معاملاتی"
                className="absolute inset-0 w-full h-full opacity-0 cursor-pointer bg-[#0D1117] text-slate-100"
              >
                {availableDates.map((dt) => (
                  <option key={dt} value={dt}>
                    {formatTradeDateLabel(dt)}
                  </option>
                ))}
              </select>
            </div>
          )}

          <button
            type="button"
            onClick={() => refreshLiveData('manual', true)}
            disabled={isSyncing}
            title={`آخرین همگام‌سازی: ${lastSyncedLabel} | دریافت دستی داده زنده از TSETMC`}
            className="h-8 px-2.5 rounded-md text-[11px] font-medium border border-slate-300 dark:border-white/10 bg-white dark:bg-[#131820] hover:bg-slate-100 dark:hover:bg-[#1B222D] flex items-center gap-1.5 disabled:opacity-60 leading-normal"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isSyncing ? 'animate-spin text-sky-400' : ''}`} />
            <span className="hidden xl:inline">{isSyncing ? 'در حال دریافت...' : 'همگام‌سازی'}</span>
          </button>

          <div
            className={`hidden xl:flex h-8 items-center gap-1.5 px-2.5 rounded-md border text-[11px] font-semibold leading-normal ${statusTone}`}
            title={`قراردادها: ${formatNumber(healthStats?.contracts_count || 0)} | آخرین بروزرسانی: ${lastSyncedLabel}`}
          >
            <Activity className="w-3 h-3" />
            <span>{statusLabel}</span>
            {healthStats?.contracts_count ? (
              <Num className="opacity-85">· {formatNumber(healthStats.contracts_count)}</Num>
            ) : null}
          </div>

          <a
            href="/api/"
            target="_blank"
            rel="noreferrer"
            title="رابط برنامه‌نویسی API"
            className="hidden lg:inline-flex h-8 items-center gap-1 px-2.5 rounded-md text-[11px] border border-slate-300 dark:border-white/10 text-slate-600 dark:text-[#7D899B] hover:text-slate-900 dark:hover:text-slate-100 hover:bg-slate-100 dark:hover:bg-[#131820] leading-normal"
          >
            <span className="font-mono">API</span>
            <ExternalLink className="w-3 h-3" />
          </a>

          <button
            type="button"
            onClick={() => setAboutOpen(true)}
            title="درباره ترمینال اختیار بورس"
            className={`h-8 px-2.5 rounded-md text-[11px] font-medium border flex items-center gap-1.5 whitespace-nowrap transition-colors leading-normal ${
              aboutOpen
                ? 'border-[#00D4AA]/45 bg-[#00D4AA]/12 text-[#00D4AA]'
                : 'border-slate-300 dark:border-white/10 text-slate-600 dark:text-[#7D899B] hover:text-slate-900 dark:hover:text-slate-100 hover:bg-slate-100 dark:hover:bg-[#131820]'
            }`}
          >
            <Info className="w-3.5 h-3.5 shrink-0" />
            <span className="hidden sm:inline">درباره ما</span>
          </button>

          {!user && (
            <Link
              to="/auth"
              title="ورود یا ثبت‌نام با نام کاربری"
              className={`h-8 px-2.5 rounded-md text-[11px] font-bold flex items-center gap-1 whitespace-nowrap transition-colors leading-normal ${
                location.pathname.startsWith('/auth')
                  ? 'bg-[#00B38F] text-[#04140E]'
                  : 'bg-emerald-500/12 text-emerald-700 dark:text-[#00D4AA] border border-emerald-500/30 hover:bg-emerald-500/20'
              }`}
            >
              <KeyRound className="w-3.5 h-3.5 shrink-0" />
              <span className="hidden sm:inline">ورود</span>
            </Link>
          )}

          <Link
            to="/profile"
            aria-label="پروفایل کاربری"
            title={user ? `پروفایل کاربری (${user.full_name})` : 'پروفایل کاربری'}
            className={`relative w-8 h-8 rounded-md flex items-center justify-center transition-all border leading-normal ${
              user
                ? 'border-emerald-500/40 bg-emerald-500/12 text-emerald-700 dark:text-[#00D4AA] font-extrabold text-[11px] hover:border-emerald-400'
                : 'border-slate-300 dark:border-white/10 text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-[#131820]'
            } ${location.pathname.startsWith('/profile') ? 'ring-1 ring-[#00D4AA]' : ''}`}
          >
            {user ? (
              <>
                <span>{user.initials || 'TR'}</span>
                <span className="absolute -top-0.5 -right-0.5 w-2 h-2 rounded-full bg-[#00D4AA] ring-2 ring-white dark:ring-[#0D1117]" />
              </>
            ) : (
              <User className="w-4 h-4" />
            )}
          </Link>

          <button
            type="button"
            onClick={() => setDarkMode(!darkMode)}
            aria-label="تغییر پوسته روشن/تاریک"
            className="w-8 h-8 rounded-md border border-slate-300 dark:border-white/10 hover:bg-slate-100 dark:hover:bg-[#131820] flex items-center justify-center"
          >
            {darkMode ? <Sun className="w-4 h-4 text-amber-400" /> : <Moon className="w-4 h-4 text-slate-700" />}
          </button>
        </div>
      </div>

      {syncToast && (
        <div
          className={`border-t px-4 py-1.5 text-xs flex items-center justify-between ${
            syncToast.type === 'error'
              ? 'border-rose-500/30 bg-rose-500/10 text-rose-600 dark:text-[#FF8599]'
              : syncToast.type === 'info'
                ? 'border-amber-400/35 bg-amber-500/10 text-amber-800 dark:text-amber-200'
                : 'border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-[#00D4AA]'
          }`}
        >
          <div className="flex items-center gap-2">
            {syncToast.type === 'info' && <Info className="w-4 h-4 shrink-0" />}
            <span>{syncToast.message}</span>
          </div>
          <button type="button" onClick={dismissSyncToast} className="underline text-[11px]">
            بستن
          </button>
        </div>
      )}
    </header>
  );
}

export function SidebarRail() {
  const location = useLocation();
  const { aboutOpen, setAboutOpen } = useTerminal();
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem('tsetmc_rail_collapsed') === '1');

  const toggleCollapsed = () => {
    setCollapsed((prev) => {
      const next = !prev;
      localStorage.setItem('tsetmc_rail_collapsed', next ? '1' : '0');
      return next;
    });
  };

  return (
    <aside
      className={`border-b lg:border-b-0 lg:border-l border-slate-200 dark:border-white/10 bg-white dark:bg-[#090C11] shrink-0 transition-all duration-150 ${
        collapsed ? 'lg:w-14' : 'lg:w-48'
      }`}
    >
      <div className="p-1.5 flex lg:flex-col gap-1 overflow-x-auto no-scrollbar">
        <div className="hidden lg:flex items-center justify-between px-2 py-1 border-b border-slate-200 dark:border-white/10 mb-1">
          {!collapsed && (
            <span className="text-[11px] font-bold text-slate-500 dark:text-[#7D899B] leading-normal">
              ناوبری ترمینال
            </span>
          )}
          <button
            type="button"
            onClick={toggleCollapsed}
            title={collapsed ? 'باز کردن منو' : 'جمع کردن منو'}
            className="px-1.5 py-0.5 rounded text-[11px] font-mono text-slate-500 dark:text-[#7D899B] hover:bg-slate-100 dark:hover:bg-[#131820] mx-auto"
          >
            {collapsed ? '«' : '»'}
          </button>
        </div>

        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const active = item.matchPrefix
            ? location.pathname.startsWith(item.matchPrefix)
            : location.pathname.startsWith(item.to);
          return (
            <NavLink
              key={item.to}
              to={item.to}
              title={item.label}
              className={`px-2.5 py-2 rounded-md text-xs font-medium whitespace-nowrap flex items-center gap-2.5 transition-colors leading-snug ${
                active
                  ? 'bg-emerald-500/12 text-emerald-700 dark:text-[#00D4AA] font-bold border-r-2 border-[#00D4AA]'
                  : 'text-slate-600 dark:text-[#7D899B] hover:text-slate-900 dark:hover:text-slate-100 hover:bg-slate-100 dark:hover:bg-[#131820]'
              } ${collapsed ? 'lg:justify-center lg:px-1.5' : ''}`}
            >
              <Icon className="w-4 h-4 shrink-0" />
              <span className={collapsed ? 'lg:hidden' : ''}>{item.label}</span>
            </NavLink>
          );
        })}

        <div className="hidden lg:block my-1 border-t border-slate-200 dark:border-white/10" />
        <button
          type="button"
          onClick={() => setAboutOpen(true)}
          title="درباره ما"
          className={`px-2.5 py-2 rounded-md text-xs font-medium whitespace-nowrap flex items-center gap-2.5 transition-colors leading-snug ${
            aboutOpen
              ? 'bg-emerald-500/12 text-emerald-700 dark:text-[#00D4AA] font-bold border-r-2 border-[#00D4AA]'
              : 'text-slate-600 dark:text-[#7D899B] hover:text-slate-900 dark:hover:text-slate-100 hover:bg-slate-100 dark:hover:bg-[#131820]'
          } ${collapsed ? 'lg:justify-center lg:px-1.5' : ''}`}
        >
          <Info className="w-4 h-4 shrink-0" />
          <span className={collapsed ? 'lg:hidden' : ''}>درباره ما</span>
        </button>
      </div>
    </aside>
  );
}
