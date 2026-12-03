import React from 'react';
import { NavLink, Outlet } from 'react-router-dom';
import { ListFilter, GitCompareArrows, CandlestickChart as ChartIcon } from '../../components/Icons';
import { useTerminal } from '../../context/TerminalContext';

export default function OptionsHubPage() {
  const { selectedInsCode } = useTerminal();

  const subTabs = [
    { to: '/options/watchlist', label: 'دیده‌بان آپشن', icon: ListFilter },
    { to: '/options/chain', label: 'زنجیره قراردادها', icon: GitCompareArrows },
    { to: `/options/chart/${selectedInsCode}`, label: 'نمودار و جریان تیک', icon: ChartIcon },
  ];

  return (
    <div className="space-y-4">
      {/* Optionbaaz-inspired Sub-Navigation Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl px-4 py-2.5 shadow-sm">
        <div className="flex items-center gap-2">
          {subTabs.map((tab) => {
            const Icon = tab.icon;
            return (
              <NavLink
                key={tab.to}
                to={tab.to}
                className={({ isActive }) =>
                  `inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs sm:text-sm font-semibold transition-colors ${
                    isActive
                      ? 'bg-sky-600/15 text-sky-700 dark:text-sky-300 border border-sky-500/40'
                      : 'text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800'
                  }`
                }
              >
                <Icon className="w-4 h-4" />
                <span>{tab.label}</span>
              </NavLink>
            );
          })}
        </div>

        <span className="text-xs text-slate-500 dark:text-slate-400">
          مرکز تحلیل قراردادهای اختیار خرید (Call) و اختیار فروش (Put)
        </span>
      </div>

      <Outlet />
    </div>
  );
}
