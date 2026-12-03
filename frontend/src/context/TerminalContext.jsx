import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../api/client';
import { formatTradeDateLabel, toPersianDigits } from '../utils/formatters';

const TerminalContext = createContext(null);

export function TerminalProvider({ children }) {
  const [darkMode, setDarkMode] = useState(() => {
    const saved = localStorage.getItem('tsetmc_theme');
    return saved ? saved === 'dark' : true;
  });

  const [replayDate, setReplayDate] = useState(() => {
    return localStorage.getItem('tsetmc_replay_date') || '';
  });

  const [availableDates, setAvailableDates] = useState([]);
  const [selectedInsCode, setSelectedInsCode] = useState('');
  const [healthStats, setHealthStats] = useState(null);
  const [syncState, setSyncState] = useState(null);
  const [isSyncing, setIsSyncing] = useState(false);
  const [syncToast, setSyncToast] = useState(null);
  const [refreshVersion, setRefreshVersion] = useState(0);
  const [user, setUser] = useState(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [aboutOpen, setAboutOpen] = useState(false);

  const pollTimerRef = useRef(null);
  const pollStartedAtRef = useRef(0);
  const pollInFlightRef = useRef(false);

  useEffect(() => {
    const root = document.documentElement;
    if (darkMode) {
      root.classList.add('dark');
      localStorage.setItem('tsetmc_theme', 'dark');
    } else {
      root.classList.remove('dark');
      localStorage.setItem('tsetmc_theme', 'light');
    }
  }, [darkMode]);

  useEffect(() => {
    localStorage.setItem('tsetmc_replay_date', replayDate);
  }, [replayDate]);

  const loadHealthAndDefaultContract = useCallback(async () => {
    try {
      const data = await api.getHealth();
      setHealthStats(data);
      if (data.sync) {
        setSyncState(data.sync);
      }
      const dates = data.available_replay_dates || [];
      setAvailableDates(dates);
      if (dates.length > 0 && (!replayDate || !dates.includes(replayDate))) {
        setReplayDate(data.default_replay_date || dates[dates.length - 1]);
      }
      if (!selectedInsCode) {
        const wl = await api.getWatchlist({ status: 'active' });
        const list = wl.results || [];
        if (list.length > 0) {
          const preferred = list.find((item) => item.has_chart_data) || list[0];
          setSelectedInsCode(preferred.ins_code);
        }
      }
    } catch {
      // Handled gracefully by individual page loaders
    }
  }, [replayDate, selectedInsCode]);

  const stopPolling = useCallback(() => {
    if (pollTimerRef.current) {
      clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  }, []);

  const startPollingUntilComplete = useCallback(
    (showToastOnFinish = true) => {
      stopPolling();
      pollStartedAtRef.current = Date.now();
      pollTimerRef.current = setInterval(async () => {
        if (pollInFlightRef.current) return;
        if (Date.now() - pollStartedAtRef.current > 10 * 60 * 1000) {
          stopPolling();
          setIsSyncing(false);
          if (showToastOnFinish) {
            setSyncToast({
              type: 'error',
              message: 'درخواست هنوز در صف یا در حال اجراست؛ وضعیت Worker را بررسی کنید.',
            });
          }
          return;
        }

        pollInFlightRef.current = true;
        try {
          const st = await api.getSyncStatus();
          setSyncState(st);
          const statusValue = String(st.status || '').toLowerCase();
          const pending = st.is_syncing || ['queued', 'running', 'already_running'].includes(statusValue);
          if (!pending) {
            stopPolling();
            setIsSyncing(false);
            await loadHealthAndDefaultContract();
            setRefreshVersion((v) => v + 1);
            if (showToastOnFinish) {
              if (statusValue === 'failed' || st.error) {
                setSyncToast({
                  type: 'error',
                  message: `خطا در به‌روزرسانی زنده از TSETMC: ${st.error || 'خطای ناشناخته'}`,
                });
              } else if (statusValue === 'completed') {
                setSyncToast({
                  type: 'success',
                  message: `همگام‌سازی زنده کامل شد: ${toPersianDigits(
                    st.new_contracts || 0
                  )} قرارداد جدید و ${toPersianDigits(st.new_ticks || 0)} تیک دریافت شد.`,
                });
              }
            }
          }
        } catch {
          // Keep polling through transient API/network failures.
        } finally {
          pollInFlightRef.current = false;
        }
      }, 2000);
    },
    [loadHealthAndDefaultContract, stopPolling]
  );

  const refreshLiveData = useCallback(
    async (trigger = 'manual', showToast = true) => {
      setIsSyncing(true);
      try {
        const res = await api.triggerLiveRefresh({
          trigger,
          force_today: true,
        });
        setSyncState(res);

        const statusValue = String(res.status || '').toLowerCase();
        if (res.is_syncing || ['queued', 'running', 'already_running'].includes(statusValue)) {
          startPollingUntilComplete(showToast);
          return res;
        }

        setIsSyncing(false);
        await loadHealthAndDefaultContract();
        setRefreshVersion((v) => v + 1);

        if (showToast) {
          if (statusValue === 'failed' || res.error) {
            setSyncToast({
              type: 'error',
              message: `خطا در همگام‌سازی با TSETMC: ${res.error || 'خطای شبکه'}`,
            });
          } else if (statusValue === 'completed') {
            setSyncToast({
              type: 'success',
              message: `به‌روزرسانی زنده TSETMC انجام شد: ${toPersianDigits(
                res.new_contracts || 0
              )} قرارداد جدید • ${toPersianDigits(res.new_ticks || 0)} تیک جدید`,
            });
          }
        }
        return res;
      } catch (err) {
        setIsSyncing(false);
        if (showToast) {
          const message = String(err?.message || '');
          const isAuthRequired = err?.status === 401 || err?.status === 403 || message.includes('403');
          const lastDt = healthStats?.catchup?.last_collected_date;
          const lastLabel = lastDt ? formatTradeDateLabel(lastDt) : 'نامشخص';
          setSyncToast({
            type: isAuthRequired ? 'info' : 'error',
            message: isAuthRequired
              ? `همگام سازی دستی ویژه مدیر است. آخرین داده: ${lastLabel}`
              : `خطا در ارتباط با سرور برای دریافت داده زنده: ${message}`,
          });
        }
        return null;
      }
    },
    [healthStats, loadHealthAndDefaultContract, startPollingUntilComplete]
  );

  const refreshAuthUser = useCallback(async () => {
    setAuthLoading(true);
    try {
      const data = await api.getMe();
      setUser(data?.authenticated ? data.user : null);
      return data?.authenticated ? data.user : null;
    } catch {
      setUser(null);
      return null;
    } finally {
      setAuthLoading(false);
    }
  }, []);

  const logoutUser = useCallback(async () => {
    try {
      await api.logout();
    } finally {
      setUser(null);
    }
  }, []);

  useEffect(() => {
    loadHealthAndDefaultContract();
    refreshAuthUser();
    api.triggerAutoCatchup()
      .then((res) => {
        if (!res) return;
        const st = String(res.status || '').toLowerCase();
        if (st === 'gap_too_large') {
          setSyncToast({
            type: 'info',
            message: `فاصله داده‌های محلی بیش از ${res.max_catchup_days || 14} روز است؛ برای دریافت تاریخچه کامل، اسکریپت bootstrap را روی سرور اجرا کنید.`,
          });
          return;
        }
        if (res.is_syncing || ['queued', 'running', 'already_running'].includes(st)) {
          setSyncState(res);
          setIsSyncing(true);
          if (res.from_date && res.to_date) {
            setSyncToast({
              type: 'success',
              message: `همگام‌سازی خودکار داده‌های جدید از ${formatTradeDateLabel(res.from_date)} تا ${formatTradeDateLabel(res.to_date)} آغاز شد.`,
            });
          }
          startPollingUntilComplete(true);
        }
      })
      .catch(() => {
        // Fallback to sync status check if auto-catchup is unavailable.
      });

    api.getSyncStatus()
      .then((st) => {
        setSyncState(st);
        const statusValue = String(st.status || '').toLowerCase();
        if (st.is_syncing || ['queued', 'running', 'already_running'].includes(statusValue)) {
          setIsSyncing(true);
          startPollingUntilComplete(false);
        }
      })
      .catch(() => {
        // The page remains usable if the optional sync-status endpoint is unavailable.
      });

    return () => stopPolling();
  }, []);

  useEffect(() => {
    if (!syncToast) return undefined;
    const timer = setTimeout(() => setSyncToast(null), 7000);
    return () => clearTimeout(timer);
  }, [syncToast]);

  const dismissSyncToast = useCallback(() => setSyncToast(null), []);

  const contextValue = useMemo(
    () => ({
      darkMode,
      setDarkMode,
      replayDate,
      setReplayDate,
      availableDates,
      selectedInsCode,
      setSelectedInsCode,
      healthStats,
      syncState,
      isSyncing,
      syncToast,
      dismissSyncToast,
      refreshLiveData,
      refreshVersion,
      user,
      setUser,
      authLoading,
      aboutOpen,
      setAboutOpen,
      refreshAuthUser,
      logoutUser,
    }),
    [
      darkMode,
      replayDate,
      availableDates,
      selectedInsCode,
      healthStats,
      syncState,
      isSyncing,
      syncToast,
      dismissSyncToast,
      refreshLiveData,
      refreshVersion,
      user,
      authLoading,
      aboutOpen,
      refreshAuthUser,
      logoutUser,
    ]
  );

  return (
    <TerminalContext.Provider value={contextValue}>
      {children}
    </TerminalContext.Provider>
  );
}

export function useTerminal() {
  const ctx = useContext(TerminalContext);
  if (!ctx) {
    throw new Error('useTerminal must be used inside TerminalProvider');
  }
  return ctx;
}
