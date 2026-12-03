from django.conf import settings
from django.urls import path

from market import auth_views, views

urlpatterns = [
    path("", views.api_root, name="api-root"),
    path("auth/csrf/", auth_views.auth_csrf, name="api-auth-csrf"),
    path("auth/me/", auth_views.auth_me, name="api-auth-me"),
    path("auth/login/", auth_views.auth_login, name="api-auth-login"),
    path("auth/logout/", auth_views.auth_logout, name="api-auth-logout"),
    path("auth/register/", auth_views.auth_register, name="api-auth-register"),
    path("health/", views.health_check, name="api-health"),
    path("health/live/", views.health_live, name="api-health-live"),
    path("health/ready/", views.health_ready, name="api-health-ready"),
    path("sync/status/", views.sync_status, name="api-sync-status"),
    path("sync/refresh/", views.sync_refresh, name="api-sync-refresh"),
    path("sync/auto-catchup/", views.sync_auto_catchup, name="api-sync-auto-catchup"),
    path("market-overview/", views.market_overview, name="api-market-overview"),
    path("underlyings/", views.underlyings_list, name="api-underlyings"),
    path("instruments/<str:ins_code>/daily-history/", views.instrument_daily_history, name="api-instrument-daily-history"),
    path("options/watchlist/", views.options_watchlist, name="api-options-watchlist"),
    path("options/chain/", views.options_chain, name="api-options-chain"),
    path("options/<str:ins_code>/candles/", views.option_candles, name="api-option-candles"),
    path("options/<str:ins_code>/ticks/", views.option_ticks, name="api-option-ticks"),
    path("options/<str:ins_code>/orderbook/", views.option_orderbook_live, name="api-option-orderbook"),
    path("market-map/", views.market_map, name="api-market-map"),
    path("data-quality/", views.data_quality_overview, name="api-data-quality"),
    path("analytics/black-scholes/", views.BlackScholesAnalyticsView.as_view(), name="api-analytics-black-scholes"),
    path("analytics/implied-volatility/", views.ImpliedVolatilityView.as_view(), name="api-analytics-implied-volatility"),
    path("analytics/volatility/<str:ins_code>/", views.instrument_volatility_analysis, name="api-analytics-volatility"),
    path("analytics/strategy-payoff/", views.StrategyPayoffView.as_view(), name="api-analytics-strategy-payoff"),
]

if getattr(settings, "ENABLE_API_DOCS", False) and "drf_spectacular" in settings.INSTALLED_APPS:
    from drf_spectacular.views import (
        SpectacularAPIView,
        SpectacularRedocView,
        SpectacularSwaggerView,
    )

    urlpatterns += [
        path("schema/", SpectacularAPIView.as_view(), name="api-schema"),
        path("docs/", SpectacularSwaggerView.as_view(url_name="api-schema"), name="api-swagger-ui"),
        path("redoc/", SpectacularRedocView.as_view(url_name="api-schema"), name="api-redoc"),
    ]
