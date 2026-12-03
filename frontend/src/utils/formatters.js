/**
 * Financial & Jalali formatting utilities for the Iranian TSETMC Options Terminal.
 * Enforces English numerals (0-9) across all numerical values and formatted dates.
 */

const PERSIAN_AND_ARABIC_DIGITS = /[۰-۹٠-٩]/g;

export function toEnglishDigits(value) {
  if (value === null || value === undefined) return '';
  return String(value).replace(PERSIAN_AND_ARABIC_DIGITS, (ch) => {
    const code = ch.charCodeAt(0);
    if (code >= 0x06f0 && code <= 0x06f9) return String(code - 0x06f0);
    if (code >= 0x0660 && code <= 0x0669) return String(code - 0x0660);
    return ch;
  });
}

// Keep export name available if imported anywhere, but enforce English digits output.
export function toPersianDigits(value) {
  return toEnglishDigits(value);
}

export function formatNumber(num, decimals = 0) {
  if (num === null || num === undefined || Number.isNaN(Number(num))) return '-';
  const fixed = Number(num).toLocaleString('en-US', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
  return fixed;
}

export function formatCompactValue(rials) {
  if (rials === null || rials === undefined || Number.isNaN(Number(rials))) return '-';
  const val = Number(rials);
  const abs = Math.abs(val);
  const sign = val < 0 ? '-' : '';
  if (abs >= 1e12) return `${sign}${formatNumber(abs / 1e12, 2)} همت`;
  if (abs >= 1e9) return `${sign}${formatNumber(abs / 1e9, 2)} میلیارد`;
  if (abs >= 1e6) return `${sign}${formatNumber(abs / 1e6, 2)} میلیون`;
  if (abs >= 1e3) return `${sign}${formatNumber(abs / 1e3, 1)} هزار`;
  return formatNumber(val, 0);
}

export function formatPercent(pct, decimals = 2) {
  if (pct === null || pct === undefined || Number.isNaN(Number(pct))) return '-';
  const val = Number(pct);
  const sign = val > 0 ? '+' : '';
  return `${sign}${val.toFixed(decimals)}%`;
}

/**
 * Exact Gregorian -> Jalali (Solar Hijri) calendar conversion.
 */
export function gregorianToJalali(gy, gm, gd) {
  const gdm = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334];
  let gy2 = gm > 2 ? gy + 1 : gy;
  let days =
    355666 +
    365 * gy +
    Math.floor((gy2 + 3) / 4) -
    Math.floor((gy2 + 99) / 100) +
    Math.floor((gy2 + 399) / 400) +
    gd +
    gdm[gm - 1];
  let jy = -1595 + 33 * Math.floor(days / 12053);
  days %= 12053;
  jy += 4 * Math.floor(days / 1461);
  days %= 1461;
  if (days > 365) {
    jy += Math.floor((days - 1) / 365);
    days = (days - 1) % 365;
  }
  const jm = days < 186 ? 1 + Math.floor(days / 31) : 7 + Math.floor((days - 186) / 30);
  const jd = 1 + (days < 186 ? days % 31 : (days - 186) % 30);
  return { jy, jm, jd };
}

const _DATE_LABEL_CACHE = new Map();

export function formatTradeDateLabel(yyyymmdd) {
  if (!yyyymmdd) return '-';
  const raw = String(yyyymmdd).trim();
  if (_DATE_LABEL_CACHE.has(raw)) return _DATE_LABEL_CACHE.get(raw);
  if (raw.length === 8 && /^\d{8}$/.test(raw)) {
    const gy = Number(raw.slice(0, 4));
    const gm = Number(raw.slice(4, 6));
    const gd = Number(raw.slice(6, 8));
    if (gy >= 1900 && gm >= 1 && gm <= 12 && gd >= 1 && gd <= 31) {
      const { jy, jm, jd } = gregorianToJalali(gy, gm, gd);
      const formatted = `${jy}/${String(jm).padStart(2, '0')}/${String(jd).padStart(2, '0')}`;
      _DATE_LABEL_CACHE.set(raw, formatted);
      return formatted;
    }
  }
  return toEnglishDigits(raw);
}

export function formatTimeHms(hhmmss) {
  if (!hhmmss && hhmmss !== 0) return '-';
  const s = String(hhmmss).padStart(6, '0');
  if (s.length >= 6) {
    return `${s.slice(0, 2)}:${s.slice(2, 4)}:${s.slice(4, 6)}`;
  }
  return s;
}

export function formatIsoDateTime(isoStr) {
  if (!isoStr) return '-';
  const dt = new Date(isoStr);
  if (Number.isNaN(dt.getTime())) return String(isoStr);
  const y = dt.getFullYear();
  const m = dt.getMonth() + 1;
  const d = dt.getDate();
  const { jy, jm, jd } = gregorianToJalali(y, m, d);
  const hh = String(dt.getHours()).padStart(2, '0');
  const mm = String(dt.getMinutes()).padStart(2, '0');
  return `${jy}/${String(jm).padStart(2, '0')}/${String(jd).padStart(2, '0')} ${hh}:${mm}`;
}

export function getChangeColorClass(val) {
  if (val === null || val === undefined || Number(val) === 0) return 'text-slate-400';
  return Number(val) > 0 ? 'text-emerald-500 dark:text-emerald-400' : 'text-rose-500 dark:text-rose-400';
}
