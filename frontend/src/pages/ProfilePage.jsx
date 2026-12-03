import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../api/client';
import {
  ArrowRight,
  BadgeCheck,
  CheckCircle2,
  Info,
  KeyRound,
  LogOut,
  RefreshCw,
  ShieldCheck,
  User,
} from '../components/Icons';
import TraderAccessCard from '../components/TraderAccessCard';
import { useTerminal } from '../context/TerminalContext';
import { formatIsoDateTime } from '../utils/formatters';

export default function ProfilePage() {
  const navigate = useNavigate();
  const { user, setUser, authLoading, logoutUser } = useTerminal();

  const [firstName, setFirstName] = useState(user?.first_name || '');
  const [lastName, setLastName] = useState(user?.last_name || '');
  const [saving, setSaving] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState('');
  const [saveError, setSaveError] = useState('');

  useEffect(() => {
    if (user) {
      setFirstName(user.first_name || '');
      setLastName(user.last_name || '');
    }
  }, [user]);

  const handleUpdateProfile = async (e) => {
    e.preventDefault();
    setSaveSuccess('');
    setSaveError('');
    if (!firstName.trim() || !lastName.trim()) {
      setSaveError('نام و نام خانوادگی نمی‌تواند خالی باشد.');
      return;
    }

    setSaving(true);
    try {
      const res = await api.updateProfile({
        first_name: firstName.trim(),
        last_name: lastName.trim(),
      });
      setUser(res.user);
      setSaveSuccess('اطلاعات پروفایل با موفقیت ذخیره شد.');
    } catch (err) {
      setSaveError(err?.message || 'ذخیره اطلاعات پروفایل ناموفق بود.');
    } finally {
      setSaving(false);
    }
  };

  const handleLogout = async () => {
    setLoggingOut(true);
    try {
      await logoutUser();
      navigate('/auth', { replace: true });
    } finally {
      setLoggingOut(false);
    }
  };

  if (authLoading) {
    return (
      <div className="max-w-4xl mx-auto px-4 py-16 text-center text-sm text-slate-500 dark:text-[#7D899B]">
        در حال بارگذاری اطلاعات پروفایل...
      </div>
    );
  }

  if (!user) {
    return (
      <div className="max-w-xl mx-auto px-4 py-14">
        <div className="rounded-lg border border-slate-200 dark:border-white/10 bg-white dark:bg-[#0D1117] p-8 text-center shadow-lg space-y-5">
          <div className="w-12 h-12 rounded-md bg-emerald-500/15 text-[#00D4AA] mx-auto flex items-center justify-center">
            <User className="w-6 h-6" />
          </div>
          <div>
            <h1 className="text-xl font-black text-slate-900 dark:text-white">
              حساب کاربری فعال نیست
            </h1>
            <p className="text-xs sm:text-sm text-slate-500 dark:text-[#7D899B] mt-2">
              برای مشاهده پروفایل و کارت دسترسی معاملاتی، با نام کاربری و رمز عبور وارد شوید یا حساب جدید بسازید.
            </p>
          </div>
          <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
            <Link
              to="/auth"
              className="px-5 py-2 rounded-md bg-[#00B38F] hover:bg-[#00D4AA] text-[#04140E] text-xs font-black inline-flex items-center gap-2 leading-normal"
            >
              <KeyRound className="w-4 h-4" />
              <span>ورود / ثبت‌نام</span>
            </Link>
            <Link
              to="/workspace"
              className="px-4 py-2 rounded-md border border-slate-300 dark:border-white/10 text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-[#131820] leading-normal"
            >
              بازگشت به میزکار
            </Link>
          </div>
        </div>
      </div>
    );
  }

  const joinedLabel = user.date_joined ? formatIsoDateTime(user.date_joined) : 'نامشخص';
  const lastLoginLabel = user.last_login ? formatIsoDateTime(user.last_login) : 'هم‌اکنون';

  return (
    <div className="max-w-5xl mx-auto px-4 py-6 space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-black text-slate-900 dark:text-white">
            پروفایل معامله‌گر و مدیریت دسترسی
          </h1>
          <p className="text-xs text-slate-500 dark:text-[#7D899B] mt-0.5">
            مشخصات هویتی، نام کاربری و سطح دسترسی ترمینال اختیار بورس
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Link
            to="/workspace"
            className="px-3 py-1.5 rounded-md border border-slate-300 dark:border-white/10 text-xs font-medium hover:bg-slate-100 dark:hover:bg-[#131820] inline-flex items-center gap-1.5 leading-normal"
          >
            <span>میزکار</span>
            <ArrowRight className="w-3.5 h-3.5" />
          </Link>
          <button
            type="button"
            onClick={handleLogout}
            disabled={loggingOut}
            className="px-3.5 py-1.5 rounded-md border border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-[#FF8599] hover:bg-rose-500/20 text-xs font-bold inline-flex items-center gap-1.5 disabled:opacity-60 leading-normal"
          >
            <LogOut className="w-3.5 h-3.5" />
            <span>{loggingOut ? 'در حال خروج...' : 'خروج از حساب'}</span>
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* Access Card + Session Metadata */}
        <div className="lg:col-span-5 space-y-4">
          <TraderAccessCard
            firstName={firstName}
            lastName={lastName}
            username={user.username}
            stage="verified"
            strengthScore={4}
            isStaff={user.is_staff}
            memberSince={joinedLabel.split(' ')[0]}
          />

          <div className="rounded-lg border border-slate-200 dark:border-white/10 bg-white dark:bg-[#0D1117] p-4 space-y-3 text-xs">
            <div className="flex items-center justify-between">
              <span className="text-slate-500 dark:text-[#7D899B] flex items-center gap-1.5">
                <BadgeCheck className="w-4 h-4 text-[#00D4AA]" />
                <span>وضعیت حساب:</span>
              </span>
              <span className="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-700 dark:text-[#00D4AA] font-semibold leading-normal">
                فعال
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-500 dark:text-[#7D899B] flex items-center gap-1.5">
                <ShieldCheck className="w-4 h-4 text-sky-400" />
                <span>سطح کاربری:</span>
              </span>
              <span className="font-semibold text-slate-800 dark:text-slate-200">
                {user.is_staff ? 'مدیر سیستم (دسترسی کامل)' : 'کاربر معامله‌گر'}
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-500 dark:text-[#7D899B]">تاریخ عضویت:</span>
              <span className="font-mono tabular-nums text-slate-700 dark:text-slate-300" dir="ltr">
                {joinedLabel}
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-500 dark:text-[#7D899B]">آخرین ورود:</span>
              <span className="font-mono tabular-nums text-slate-700 dark:text-slate-300" dir="ltr">
                {lastLoginLabel}
              </span>
            </div>
          </div>
        </div>

        {/* Edit Profile Form */}
        <div className="lg:col-span-7 rounded-lg border border-slate-200 dark:border-white/10 bg-white dark:bg-[#0D1117] p-6 shadow-sm">
          <h2 className="text-base font-extrabold text-slate-900 dark:text-white mb-1">
            ویرایش مشخصات هویتی
          </h2>
          <p className="text-xs text-slate-500 dark:text-[#7D899B] mb-5">
            تغییر نام و نام خانوادگی به‌صورت آنی روی کارت دسترسی شما اعمال می‌شود.
          </p>

          {saveError && (
            <div className="mb-4 rounded-md border border-rose-500/35 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-700 dark:text-[#FF8599] flex items-center gap-2">
              <Info className="w-4 h-4 shrink-0" />
              <span>{saveError}</span>
            </div>
          )}

          {saveSuccess && (
            <div className="mb-4 rounded-md border border-emerald-500/35 bg-emerald-500/10 px-3.5 py-2.5 text-xs text-emerald-700 dark:text-[#00D4AA] flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 shrink-0" />
              <span>{saveSuccess}</span>
            </div>
          )}

          <form onSubmit={handleUpdateProfile} className="space-y-4">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1.5">
                  نام
                </label>
                <input
                  type="text"
                  required
                  value={firstName}
                  onChange={(e) => setFirstName(e.target.value)}
                  className="w-full rounded-md border border-slate-300 dark:border-white/10 bg-slate-50 dark:bg-[#131820] px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-[#00D4AA] focus:border-[#00D4AA]"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1.5">
                  نام خانوادگی
                </label>
                <input
                  type="text"
                  required
                  value={lastName}
                  onChange={(e) => setLastName(e.target.value)}
                  className="w-full rounded-md border border-slate-300 dark:border-white/10 bg-slate-50 dark:bg-[#131820] px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-[#00D4AA] focus:border-[#00D4AA]"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1.5">
                نام کاربری ثبت‌شده
              </label>
              <div className="relative">
                <User className="w-4 h-4 text-slate-400 absolute right-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  dir="ltr"
                  disabled
                  value={user.username}
                  className="w-full rounded-md border border-slate-200 dark:border-white/10 bg-slate-100 dark:bg-[#07090D] pr-10 pl-3 py-2 text-sm text-left font-mono text-slate-500 dark:text-[#7D899B] cursor-not-allowed"
                />
              </div>
            </div>

            <div className="pt-2 flex items-center justify-end">
              <button
                type="submit"
                disabled={saving}
                className="px-5 py-2 rounded-md bg-[#00B38F] hover:bg-[#00D4AA] text-[#04140E] text-xs font-black inline-flex items-center gap-2 disabled:opacity-60 leading-normal"
              >
                {saving ? (
                  <>
                    <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                    <span>در حال ذخیره...</span>
                  </>
                ) : (
                  <span>ذخیره تغییرات پروفایل</span>
                )}
              </button>
            </div>
          </form>
        </div>
      </div>
    </div>
  );
}
