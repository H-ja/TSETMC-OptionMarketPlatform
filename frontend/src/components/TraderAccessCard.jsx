import React, { useState } from 'react';
import { BadgeCheck, BrandLogo, ShieldCheck } from './Icons';

function getInitials(firstName, lastName, username) {
  const fn = String(firstName || '').trim();
  const ln = String(lastName || '').trim();
  if (fn && ln) return `${fn[0]}${ln[0]}`.toUpperCase();
  if (fn) return fn.slice(0, 2).toUpperCase();
  const cleanUser = String(username || '').trim();
  if (cleanUser) return cleanUser.slice(0, 2).toUpperCase();
  return 'OP';
}

export default function TraderAccessCard({
  firstName = '',
  lastName = '',
  username = '',
  stage = 'idle', // 'idle' | 'typing' | 'verified' | 'login'
  strengthScore = 0, // 0..4
  isStaff = false,
  memberSince = '',
}) {
  const [tilt, setTilt] = useState({ rx: 0, ry: 0, gx: 50, gy: 50 });

  const fullName = `${String(firstName || '').trim()} ${String(lastName || '').trim()}`.trim();
  const initials = getInitials(firstName, lastName, username);

  const stageMeta = {
    verified: {
      badge: isStaff ? 'مدیر سیستم • دسترسی کامل' : 'حساب فعال معاملاتی',
      pillClass: 'bg-emerald-500/15 text-emerald-300 border-emerald-400/35',
      ringClass: 'from-emerald-400 via-teal-400 to-cyan-400',
      codeLabel: 'ACTIVE ACCESS',
    },
    login: {
      badge: 'احراز هویت نشست ترمینال',
      pillClass: 'bg-sky-500/15 text-sky-300 border-sky-400/35',
      ringClass: 'from-sky-400 via-cyan-400 to-emerald-400',
      codeLabel: 'SESSION AUTH',
    },
    typing: {
      badge: 'در حال صدور کارت عضویت',
      pillClass: 'bg-emerald-500/15 text-emerald-200 border-emerald-400/30',
      ringClass: 'from-emerald-400 via-sky-400 to-teal-300',
      codeLabel: 'LIVE PREVIEW',
    },
    idle: {
      badge: 'آماده ثبت مشخصات',
      pillClass: 'bg-slate-800 text-slate-300 border-white/10',
      ringClass: 'from-slate-500 via-emerald-500/70 to-sky-500/70',
      codeLabel: 'TSETMC QUANT ID',
    },
  }[stage] || {
    badge: 'آماده ثبت مشخصات',
    pillClass: 'bg-slate-800 text-slate-300 border-white/10',
    ringClass: 'from-emerald-400 via-sky-400 to-teal-300',
    codeLabel: 'TSETMC QUANT ID',
  };

  const handleMouseMove = (e) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const x = (e.clientX - rect.left) / rect.width;
    const y = (e.clientY - rect.top) / rect.height;
    setTilt({
      rx: (0.5 - y) * 8,
      ry: (x - 0.5) * 8,
      gx: Math.round(x * 100),
      gy: Math.round(y * 100),
    });
  };

  const resetTilt = () => setTilt({ rx: 0, ry: 0, gx: 50, gy: 50 });

  return (
    <div
      onMouseMove={handleMouseMove}
      onMouseLeave={resetTilt}
      style={{
        transform: `perspective(900px) rotateX(${tilt.rx}deg) rotateY(${tilt.ry}deg)`,
        transition: 'transform 180ms ease-out',
      }}
      className="relative w-full rounded-lg overflow-hidden border border-white/10 bg-[#0D1117] shadow-2xl select-none"
    >
      {/* Dynamic spotlight glow following pointer */}
      <div
        className="pointer-events-none absolute inset-0 opacity-40 transition-opacity"
        style={{
          background: `radial-gradient(circle at ${tilt.gx}% ${tilt.gy}%, rgba(0, 212, 170, 0.22), rgba(56, 189, 248, 0.06) 45%, transparent 72%)`,
        }}
      />

      {/* Subtle options payoff curve & grid watermark */}
      <svg
        viewBox="0 0 400 180"
        className="pointer-events-none absolute inset-0 w-full h-full opacity-20"
        preserveAspectRatio="none"
        aria-hidden="true"
      >
        <defs>
          <pattern id="cardGrid" width="24" height="24" patternUnits="userSpaceOnUse">
            <path d="M 24 0 L 0 0 0 24" fill="none" stroke="rgba(125,137,155,0.22)" strokeWidth="0.6" />
          </pattern>
        </defs>
        <rect width="400" height="180" fill="url(#cardGrid)" />
        <path
          d="M 10 140 L 145 140 Q 170 140 195 110 L 390 25"
          fill="none"
          stroke="#00D4AA"
          strokeWidth="2.2"
          strokeDasharray="5 4"
        />
        <circle cx="195" cy="110" r="4" fill="#00D4AA" />
      </svg>

      <div className="relative p-5 flex flex-col gap-5">
        {/* Card header with Strike Skew Icon C */}
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <BrandLogo className="w-8 h-8 shrink-0" />
            <div>
              <div className="text-xs font-bold text-slate-100 leading-snug">کارت دسترسی ترمینال اختیار</div>
              <div className="text-[11px] font-mono tracking-wider text-[#00D4AA] tabular-nums leading-normal">
                {stageMeta.codeLabel}
              </div>
            </div>
          </div>

          <span className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded text-[11px] font-semibold border leading-normal ${stageMeta.pillClass}`}>
            {stage === 'verified' ? <BadgeCheck className="w-3.5 h-3.5" /> : <ShieldCheck className="w-3.5 h-3.5" />}
            <span>{stageMeta.badge}</span>
          </span>
        </div>

        {/* Dynamic Identity Row */}
        <div className="flex items-center gap-4">
          <div className={`p-[2px] rounded-lg bg-gradient-to-br ${stageMeta.ringClass} shrink-0 shadow-lg`}>
            <div className="w-14 h-14 rounded-md bg-[#07090D] flex items-center justify-center text-lg font-black text-white tracking-wider">
              {initials}
            </div>
          </div>

          <div className="min-w-0 flex-1">
            <div className="text-[11px] text-[#7D899B] mb-0.5">نام دارنده دسترسی</div>
            <div className="text-base sm:text-lg font-extrabold text-white truncate">
              {fullName || <span className="text-slate-500 font-medium">نام و نام خانوادگی شما...</span>}
            </div>
            <div dir="ltr" className="text-xs font-mono text-sky-300/95 truncate text-right mt-0.5">
              @{String(username || '').trim() || 'trader_username'}
            </div>
          </div>
        </div>

        {/* Footer Telemetry Strip */}
        <div className="pt-3 border-t border-white/10 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <span className="text-[11px] text-[#7D899B]">قدرت رمز عبور:</span>
            <div className="flex items-center gap-1" aria-label="نشانگر قدرت رمز عبور">
              {[1, 2, 3, 4].map((bar) => {
                const filled = stage === 'verified' ? true : strengthScore >= bar;
                const colorClass =
                  stage === 'verified' || strengthScore >= 3
                    ? 'bg-[#00D4AA]'
                    : strengthScore === 2
                      ? 'bg-amber-400'
                      : 'bg-[#FF4D6A]';
                return (
                  <span
                    key={bar}
                    className={`h-1.5 w-5 rounded-sm transition-all duration-300 ${
                      filled ? colorClass : 'bg-slate-700'
                    }`}
                  />
                );
              })}
            </div>
          </div>

          <div className="text-[11px] font-mono text-[#7D899B] tabular-nums" dir="ltr">
            {memberSince ? `SINCE ${memberSince}` : 'SESSION ACCESS'}
          </div>
        </div>
      </div>
    </div>
  );
}
