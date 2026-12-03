from django.contrib import admin

from market.models import (
    CrawlTask,
    DataQualityReport,
    OptionContract,
    SystemSyncState,
    UnderlyingAsset,
)


@admin.register(UnderlyingAsset)
class UnderlyingAssetAdmin(admin.ModelAdmin):
    list_display = ("ticker", "name_fa", "ins_code", "sector", "last_price", "daily_volume")
    search_fields = ("ticker", "name_fa", "ins_code")


@admin.register(OptionContract)
class OptionContractAdmin(admin.ModelAdmin):
    list_display = (
        "symbol",
        "underlying",
        "option_type",
        "strike_price",
        "maturity_jalali",
        "is_active",
        "last_price",
        "daily_volume",
    )
    list_filter = ("option_type", "is_active", "underlying")
    search_fields = ("symbol", "title_fa", "ins_code")


@admin.register(CrawlTask)
class CrawlTaskAdmin(admin.ModelAdmin):
    list_display = ("symbol", "ins_code", "trade_date", "status", "expected_trades", "fetched_record_count")
    list_filter = ("status", "instrument_kind")
    search_fields = ("symbol", "ins_code", "trade_date")


@admin.register(DataQualityReport)
class DataQualityReportAdmin(admin.ModelAdmin):
    list_display = ("symbol", "trade_date", "expected_trades", "cleaned_ticks", "missing_ticks", "match_pct", "status")
    list_filter = ("status", "instrument_kind")
    search_fields = ("symbol", "ins_code", "trade_date")


@admin.register(SystemSyncState)
class SystemSyncStateAdmin(admin.ModelAdmin):
    list_display = (
        "key",
        "is_syncing",
        "last_discovered_date",
        "last_daily_sync_date",
        "last_sync_status",
        "last_sync_finished_at",
    )
