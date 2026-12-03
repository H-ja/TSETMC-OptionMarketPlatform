const API_BASE = (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/$/, '');

export function buildApiUrl(path, params = {}) {
  const url = new URL(`${API_BASE}${path}`, window.location.origin);
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') {
      url.searchParams.set(k, String(v));
    }
  });
  return url.toString();
}

function getCookie(name) {
  if (typeof document === 'undefined' || !document.cookie) return '';
  const match = document.cookie.match(new RegExp(`(^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[2]) : '';
}

async function request(path, params = {}, options = {}) {
  const url = buildApiUrl(path, params);
  const method = (options.method || 'GET').toUpperCase();
  const csrfToken = method !== 'GET' && method !== 'HEAD' ? getCookie('csrftoken') : '';
  const fetchOptions = {
    method,
    credentials: 'same-origin',
    headers: {
      Accept: 'application/json',
      ...(options.body ? { 'Content-Type': 'application/json' } : {}),
      ...(csrfToken ? { 'X-CSRFToken': csrfToken } : {}),
    },
  };
  if (options.body !== undefined) {
    fetchOptions.body = typeof options.body === 'string' ? options.body : JSON.stringify(options.body);
  }

  const res = await fetch(url, fetchOptions);
  if (!res.ok) {
    let message = `API Error (${res.status})`;
    let errData = null;
    try {
      errData = await res.json();
      if (errData?.detail) message = String(errData.detail);
      else if (errData?.error) message = String(errData.error);
      else if (errData && typeof errData === 'object') {
        const firstVal = Object.values(errData)[0];
        if (Array.isArray(firstVal) && firstVal.length > 0) message = String(firstVal[0]);
        else if (typeof firstVal === 'string') message = firstVal;
      }
    } catch {
      const text = await res.text();
      if (text) message = text.slice(0, 200);
    }
    const err = new Error(message);
    err.status = res.status;
    err.data = errData;
    throw err;
  }
  return res.json();
}

export const api = {
  getAuthCsrf: () => request('/auth/csrf/'),
  getMe: () => request('/auth/me/'),
  updateProfile: (payload) => request('/auth/me/', {}, { method: 'PATCH', body: payload }),
  login: (payload) => request('/auth/login/', {}, { method: 'POST', body: payload }),
  logout: () => request('/auth/logout/', {}, { method: 'POST', body: {} }),
  register: (payload) => request('/auth/register/', {}, { method: 'POST', body: payload }),
  getHealth: () => request('/health/'),
  getSyncStatus: () => request('/sync/status/'),
  getCatchupStatus: () => request('/sync/auto-catchup/'),
  triggerAutoCatchup: () => request('/sync/auto-catchup/', {}, { method: 'POST', body: {} }),
  triggerLiveRefresh: (payload = { trigger: 'manual', force_today: true }) =>
    request('/sync/refresh/', {}, { method: 'POST', body: payload }),
  getMarketOverview: (params = {}) => request('/market-overview/', params),
  getUnderlyings: (params = {}) => request('/underlyings/', params),
  getDailyHistory: (insCode, params = {}) => request(`/instruments/${insCode}/daily-history/`, params),
  getDailyHistoryCsvUrl: (insCode, params = {}) =>
    buildApiUrl(`/instruments/${insCode}/daily-history/`, { ...params, download: 'csv' }),
  getVolatilityAnalysis: (insCode, params = {}) => request(`/analytics/volatility/${insCode}/`, params),
  getWatchlist: (params = {}) => request('/options/watchlist/', params),
  getOptionChain: (params = {}) => request('/options/chain/', params),
  getOptionCandles: (insCode, params = {}) => request(`/options/${insCode}/candles/`, params),
  getOptionTicks: (insCode, params = {}) => request(`/options/${insCode}/ticks/`, params),
  getOptionOrderbook: (insCode) => request(`/options/${insCode}/orderbook/`),
  getMarketMap: (params = {}) => request('/market-map/', params),
  getDataQuality: (params = {}) => request('/data-quality/', params),
  calcBlackScholes: (payload) => request('/analytics/black-scholes/', {}, { method: 'POST', body: payload }),
  calcImpliedVolatility: (payload) => request('/analytics/implied-volatility/', {}, { method: 'POST', body: payload }),
  getStrategyPresets: (params = {}) => request('/analytics/strategy-payoff/', params),
  evalStrategyPayoff: (payload) => request('/analytics/strategy-payoff/', {}, { method: 'POST', body: payload }),
};
