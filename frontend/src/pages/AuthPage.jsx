import React, { useEffect, useMemo, useState } from 'react';
import { Link, Navigate, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { api } from '../api/client';
import {
  ArrowRight,
  BrandLogo,
  CheckCircle2,
  Eye,
  EyeOff,
  Info,
  KeyRound,
  Lock,
  RefreshCw,
  ShieldCheck,
  User,
} from '../components/Icons';
import TraderAccessCard from '../components/TraderAccessCard';
import { useTerminal } from '../context/TerminalContext';

function evaluatePassword(pw) {
  const value = String(pw || '');
  const checks = {
    minLen: value.length >= 8,
    hasLetter: /[A-Za-z\u0600-\u06FF]/.test(value),
    hasDigit: /\d/.test(value),
    hasUpperOrSymbol: /[A-Z!@#$%^&*()_+\-=[\]{};':"\\|,.<>/?]/.test(value),
  };
  const score = Object.values(checks).filter(Boolean).length;
  const label =
    score <= 1 ? 'ضعیف' : score === 2 ? 'متوسط' : score === 3 ? 'خوب' : 'بسیار قوی';
  return { checks, score, label };
}

export default function AuthPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams] = useSearchParams();
  const { user, setUser, authLoading, refreshAuthUser } = useTerminal();

  const initialMode = searchParams.get('mode') === 'signup' ? 'signup' : 'login';
  const [mode, setMode] = useState(initialMode); // 'login' | 'signup'

  // Login fields
  const [loginUsername, setLoginUsername] = useState('');
  const [loginPassword, setLoginPassword] = useState('');
  const [showLoginPw, setShowLoginPw] = useState(false);

  // Signup fields
  const [firstName, setFirstName] = useState('');
  const [lastName, setLastName] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showSignupPw, setShowSignupPw] = useState(false);

  // Feedback & busy state
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [infoMsg, setInfoMsg] = useState('');
  const [signedInFlash, setSignedInFlash] = useState(false);

  useEffect(() => {
    const requestedMode = searchParams.get('mode');
    if (requestedMode === 'signup' || requestedMode === 'login') {
      setMode(requestedMode);
    }
  }, [searchParams]);

  const pwAnalysis = useMemo(() => evaluatePassword(password), [password]);

  if (!authLoading && user && !signedInFlash) {
    const target = location.state?.from || '/profile';
    return <Navigate to={target} replace />;
  }

  const switchMode = (nextMode) => {
    setMode(nextMode);
    setErrorMsg('');
    setInfoMsg('');
  };

  const handleSignupSubmit = async (e) => {
    e.preventDefault();
    setErrorMsg('');
    setInfoMsg('');

    const fn = firstName.trim();
    const ln = lastName.trim();
    const uname = username.trim();
    if (!fn || !ln || !uname || !password) {
      setErrorMsg('لطفاً نام، نام خانوادگی، نام کاربری و رمز عبور را کامل وارد کنید.');
      return;
    }
    if (uname.length < 3 || !/^[\w.@+-]+$/.test(uname)) {
      setErrorMsg('نام کاربری باید حداقل ۳ کاراکتر و شامل حروف انگلیسی، اعداد یا کاراکترهای مجاز باشد.');
      return;
    }
    if (password.length < 8) {
      setErrorMsg('رمز عبور باید حداقل ۸ کاراکتر باشد.');
      return;
    }

    setSubmitting(true);
    try {
      await api.getAuthCsrf();
      const res = await api.register({
        first_name: fn,
        last_name: ln,
        username: uname,
        password,
      });
      setSignedInFlash(true);
      setUser(res.user);
      setInfoMsg(res.detail || 'حساب کاربری با موفقیت ایجاد شد. در حال ورود به پروفایل...');
      await refreshAuthUser();
      setTimeout(() => {
        navigate('/profile', { replace: true });
      }, 450);
    } catch (err) {
      setErrorMsg(err?.message || 'خطا در ایجاد حساب کاربری.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleLoginSubmit = async (e) => {
    e.preventDefault();
    setErrorMsg('');
    setInfoMsg('');

    if (!loginUsername.trim() || !loginPassword) {
      setErrorMsg('لطفاً نام کاربری و رمز عبور خود را وارد کنید.');
      return;
    }

    setSubmitting(true);
    try {
      await api.getAuthCsrf();
      const res = await api.login({
        username: loginUsername.trim(),
        password: loginPassword,
      });
      setSignedInFlash(true);
      setUser(res.user);
      setInfoMsg(res.detail || 'ورود موفقیت‌آمیز بود.');
      await refreshAuthUser();
      setTimeout(() => {
        navigate(location.state?.from || '/profile', { replace: true });
      }, 400);
    } catch (err) {
      setErrorMsg(err?.message || 'نام کاربری یا رمز عبور نادرست است.');
    } finally {
      setSubmitting(false);
    }
  };

  const cardStage = signedInFlash
    ? 'verified'
    : mode === 'login'
      ? 'login'
      : firstName.trim() || lastName.trim() || username.trim()
        ? 'typing'
        : 'idle';

  return (
    <div className="min-h-[calc(100vh-4rem)] bg-slate-50 dark:bg-[#07090D] px-4 py-8 sm:py-10">
      <div className="max-w-5xl mx-auto grid grid-cols-1 lg:grid-cols-12 gap-5 items-stretch">
        {/* Right Column (RTL): Form Panel */}
        <div className="lg:col-span-7 rounded-lg border border-slate-200 dark:border-white/10 bg-white dark:bg-[#0D1117] p-6 sm:p-7 shadow-xl flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between gap-2 mb-5">
              <Link
                to="/workspace"
                className="inline-flex items-center gap-1.5 text-xs text-slate-500 dark:text-[#7D899B] hover:text-emerald-500 transition-colors"
              >
                <ArrowRight className="w-3.5 h-3.5" />
                <span>بازگشت به میزکار معاملاتی</span>
              </Link>

              <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded bg-emerald-500/10 text-emerald-700 dark:text-[#00D4AA] border border-emerald-500/25 text-[11px] font-semibold">
                <ShieldCheck className="w-3.5 h-3.5" />
                <span>ورود امن با نام کاربری</span>
              </span>
            </div>

            <div className="flex items-center gap-3 mb-5">
              <BrandLogo className="w-10 h-10 shrink-0" />
              <div>
                <h1 className="text-lg sm:text-xl font-black text-slate-900 dark:text-[#F1F5F9]">
                  {mode === 'login' ? 'ورود به ترمینال اختیار بورس' : 'ساخت حساب معامله‌گر جدید'}
                </h1>
                <p className="text-xs text-slate-500 dark:text-[#7D899B]">
                  {mode === 'login'
                    ? 'برای دسترسی به پروفایل و ابزارهای تخصصی با نام کاربری و رمز عبور وارد شوید.'
                    : 'حساب خود را با نام کاربری و رمز عبور ایجاد کنید و بلافاصله وارد ترمینال شوید.'}
                </p>
              </div>
            </div>

            {/* Segmented Mode Tabs */}
            <div className="grid grid-cols-2 p-1 rounded-md bg-slate-100 dark:bg-[#131820] border border-slate-200 dark:border-white/10 mb-5">
              <button
                type="button"
                onClick={() => switchMode('login')}
                className={`py-2 rounded text-xs font-bold transition-all leading-normal ${
                  mode === 'login'
                    ? 'bg-white dark:bg-[#0D1117] text-slate-900 dark:text-[#00D4AA] border border-slate-200 dark:border-[#00D4AA]/30 shadow-sm'
                    : 'text-slate-500 dark:text-[#7D899B] hover:text-slate-800 dark:hover:text-slate-200'
                }`}
              >
                ورود به حساب
              </button>
              <button
                type="button"
                onClick={() => switchMode('signup')}
                className={`py-2 rounded text-xs font-bold transition-all leading-normal ${
                  mode === 'signup'
                    ? 'bg-white dark:bg-[#0D1117] text-slate-900 dark:text-[#00D4AA] border border-slate-200 dark:border-[#00D4AA]/30 shadow-sm'
                    : 'text-slate-500 dark:text-[#7D899B] hover:text-slate-800 dark:hover:text-slate-200'
                }`}
              >
                ثبت‌نام سریع
              </button>
            </div>

            {errorMsg && (
              <div className="mb-4 rounded-md border border-rose-500/40 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-700 dark:text-[#FF8599] flex items-start gap-2">
                <Info className="w-4 h-4 shrink-0 mt-1" />
                <span>{errorMsg}</span>
              </div>
            )}

            {infoMsg && (
              <div className="mb-4 rounded-md border border-emerald-500/35 bg-emerald-500/10 px-3.5 py-2.5 text-xs text-emerald-700 dark:text-[#00D4AA] flex items-start gap-2">
                <CheckCircle2 className="w-4 h-4 shrink-0 mt-1" />
                <span>{infoMsg}</span>
              </div>
            )}

            {/* LOGIN FORM */}
            {mode === 'login' && (
              <form onSubmit={handleLoginSubmit} className="space-y-4">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1.5">
                    نام کاربری
                  </label>
                  <div className="relative">
                    <User className="w-4 h-4 text-slate-400 absolute right-3 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      dir="ltr"
                      autoComplete="username"
                      required
                      placeholder="username"
                      value={loginUsername}
                      onChange={(e) => setLoginUsername(e.target.value)}
                      className="w-full rounded-md border border-slate-300 dark:border-white/10 bg-slate-50 dark:bg-[#131820] pr-10 pl-3 py-2 text-sm text-left font-mono focus:outline-none focus:ring-1 focus:ring-[#00D4AA] focus:border-[#00D4AA]"
                    />
                  </div>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1.5">
                    رمز عبور
                  </label>
                  <div className="relative">
                    <Lock className="w-4 h-4 text-slate-400 absolute right-3 top-1/2 -translate-y-1/2" />
                    <input
                      type={showLoginPw ? 'text' : 'password'}
                      dir="ltr"
                      autoComplete="current-password"
                      required
                      placeholder="••••••••"
                      value={loginPassword}
                      onChange={(e) => setLoginPassword(e.target.value)}
                      className="w-full rounded-md border border-slate-300 dark:border-white/10 bg-slate-50 dark:bg-[#131820] pr-10 pl-10 py-2 text-sm text-left font-mono focus:outline-none focus:ring-1 focus:ring-[#00D4AA] focus:border-[#00D4AA]"
                    />
                    <button
                      type="button"
                      onClick={() => setShowLoginPw((v) => !v)}
                      aria-label="نمایش یا مخفی کردن رمز عبور"
                      className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-200"
                    >
                      {showLoginPw ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                    </button>
                  </div>
                </div>

                <button
                  type="submit"
                  disabled={submitting}
                  className="w-full py-2.5 rounded-md bg-[#00B38F] hover:bg-[#00D4AA] text-[#04140E] text-xs font-black transition-all flex items-center justify-center gap-2 disabled:opacity-60 leading-normal"
                >
                  {submitting ? (
                    <>
                      <RefreshCw className="w-4 h-4 animate-spin" />
                      <span>در حال بررسی اطلاعات...</span>
                    </>
                  ) : (
                    <>
                      <KeyRound className="w-4 h-4" />
                      <span>ورود به ترمینال</span>
                    </>
                  )}
                </button>
              </form>
            )}

            {/* SIGNUP FORM */}
            {mode === 'signup' && (
              <form onSubmit={handleSignupSubmit} className="space-y-4">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1.5">
                      نام
                    </label>
                    <div className="relative">
                      <User className="w-4 h-4 text-slate-400 absolute right-3 top-1/2 -translate-y-1/2" />
                      <input
                        type="text"
                        required
                        placeholder="مثلاً علی"
                        value={firstName}
                        onChange={(e) => setFirstName(e.target.value)}
                        className="w-full rounded-md border border-slate-300 dark:border-white/10 bg-slate-50 dark:bg-[#131820] pr-9 pl-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-[#00D4AA] focus:border-[#00D4AA]"
                      />
                    </div>
                  </div>

                  <div>
                    <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1.5">
                      نام خانوادگی
                    </label>
                    <input
                      type="text"
                      required
                      placeholder="مثلاً رضایی"
                      value={lastName}
                      onChange={(e) => setLastName(e.target.value)}
                      className="w-full rounded-md border border-slate-300 dark:border-white/10 bg-slate-50 dark:bg-[#131820] px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-[#00D4AA] focus:border-[#00D4AA]"
                    />
                  </div>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1.5">
                    نام کاربری (انگلیسی)
                  </label>
                  <div className="relative">
                    <User className="w-4 h-4 text-slate-400 absolute right-3 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      dir="ltr"
                      autoComplete="username"
                      required
                      minLength={3}
                      placeholder="ali_trader"
                      value={username}
                      onChange={(e) => setUsername(e.target.value)}
                      className="w-full rounded-md border border-slate-300 dark:border-white/10 bg-slate-50 dark:bg-[#131820] pr-10 pl-3 py-2 text-sm text-left font-mono focus:outline-none focus:ring-1 focus:ring-[#00D4AA] focus:border-[#00D4AA]"
                    />
                  </div>
                </div>

                <div>
                  <div className="flex items-center justify-between mb-1.5">
                    <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300">
                      رمز عبور (حداقل ۸ کاراکتر)
                    </label>
                    {password && (
                      <span
                        className={`text-[11px] font-bold ${
                          pwAnalysis.score >= 3
                            ? 'text-[#00D4AA]'
                            : pwAnalysis.score === 2
                              ? 'text-amber-400'
                              : 'text-[#FF4D6A]'
                        }`}
                      >
                        امنیت: {pwAnalysis.label}
                      </span>
                    )}
                  </div>
                  <div className="relative">
                    <Lock className="w-4 h-4 text-slate-400 absolute right-3 top-1/2 -translate-y-1/2" />
                    <input
                      type={showSignupPw ? 'text' : 'password'}
                      dir="ltr"
                      autoComplete="new-password"
                      required
                      minLength={8}
                      placeholder="حداقل ۸ کاراکتر ترکیبی"
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      className="w-full rounded-md border border-slate-300 dark:border-white/10 bg-slate-50 dark:bg-[#131820] pr-10 pl-10 py-2 text-sm text-left font-mono focus:outline-none focus:ring-1 focus:ring-[#00D4AA] focus:border-[#00D4AA]"
                    />
                    <button
                      type="button"
                      onClick={() => setShowSignupPw((v) => !v)}
                      aria-label="نمایش یا مخفی کردن رمز عبور"
                      className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-200"
                    >
                      {showSignupPw ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                    </button>
                  </div>
                </div>

                <button
                  type="submit"
                  disabled={submitting}
                  className="w-full py-2.5 rounded-md bg-[#00B38F] hover:bg-[#00D4AA] text-[#04140E] text-xs font-black transition-all flex items-center justify-center gap-2 disabled:opacity-60 leading-normal"
                >
                  {submitting ? (
                    <>
                      <RefreshCw className="w-4 h-4 animate-spin" />
                      <span>در حال ساخت حساب...</span>
                    </>
                  ) : (
                    <>
                      <KeyRound className="w-4 h-4" />
                      <span>ثبت‌نام و ورود فوری</span>
                    </>
                  )}
                </button>
              </form>
            )}
          </div>

          <div className="mt-6 pt-3 border-t border-slate-200 dark:border-white/10 text-[11px] text-slate-500 dark:text-[#7D899B] flex items-center justify-between gap-2">
            <span>نشست کاربری با کوکی امن HttpOnly + CSRF محافظت می‌شود.</span>
            <span className="font-mono">TSETMC AUTH</span>
          </div>
        </div>

        {/* Left Column (RTL): Live Interactive Trader Pass */}
        <div className="lg:col-span-5 flex flex-col justify-center gap-4 rounded-lg border border-slate-200 dark:border-white/10 bg-slate-100/80 dark:bg-[#0B0F15] p-5 sm:p-6">
          <div>
            <div className="text-xs font-bold text-emerald-700 dark:text-[#00D4AA] mb-1">
              پیش‌نمایش زنده کارت دسترسی معامله‌گر
            </div>
            <p className="text-xs text-slate-600 dark:text-[#7D899B]">
              بلافاصله پس از ثبت‌نام یا ورود، حساب کاربری شما فعال شده و به میزکار و ابزارهای تحلیلی دسترسی خواهید داشت.
            </p>
          </div>

          <TraderAccessCard
            firstName={mode === 'signup' ? firstName : user?.first_name || ''}
            lastName={mode === 'signup' ? lastName : user?.last_name || ''}
            username={mode === 'signup' ? username : loginUsername}
            stage={cardStage}
            strengthScore={mode === 'signup' ? pwAnalysis.score : 3}
          />
        </div>
      </div>
    </div>
  );
}
