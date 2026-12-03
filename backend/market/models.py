from __future__ import annotations

from django.db import models


class UnderlyingAsset(models.Model):
    ticker = models.CharField(max_length=32, unique=True, db_index=True)
    name_fa = models.CharField(max_length=128)
    name_en = models.CharField(max_length=128, blank=True, default="")
    ins_code = models.CharField(max_length=32, unique=True, db_index=True)
    sector = models.CharField(max_length=128, blank=True, default="")
    last_price = models.FloatField(default=0.0)
    prev_close = models.FloatField(default=0.0)
    daily_volume = models.BigIntegerField(default=0)
    daily_value = models.FloatField(default=0.0)
    daily_history_synced = models.BooleanField(default=False, db_index=True)
    daily_min_date = models.CharField(max_length=8, blank=True, default="")
    daily_max_date = models.CharField(max_length=8, blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "market_underlyingasset"
        ordering = ["ticker"]

    def __str__(self) -> str:
        return f"{self.ticker} ({self.ins_code})"


class OptionContract(models.Model):
    class OptionType(models.TextChoices):
        CALL = "CALL", "Call (اختیار خرید)"
        PUT = "PUT", "Put (اختیار فروش)"

    ins_code = models.CharField(max_length=32, unique=True, db_index=True)
    symbol = models.CharField(max_length=32, db_index=True)
    title_fa = models.CharField(max_length=160)
    underlying = models.ForeignKey(
        UnderlyingAsset,
        on_delete=models.CASCADE,
        related_name="options",
    )
    option_type = models.CharField(max_length=8, choices=OptionType.choices, db_index=True)
    strike_price = models.FloatField(db_index=True)
    maturity_jalali = models.CharField(max_length=16, db_index=True)
    maturity_date = models.DateField(db_index=True)
    contract_size = models.IntegerField(default=1000)
    is_active = models.BooleanField(default=True, db_index=True)

    last_price = models.FloatField(default=0.0)
    close_price = models.FloatField(default=0.0)
    prev_close = models.FloatField(default=0.0)
    bid_price = models.FloatField(default=0.0)
    ask_price = models.FloatField(default=0.0)
    bid_volume = models.BigIntegerField(default=0)
    ask_volume = models.BigIntegerField(default=0)
    open_interest = models.BigIntegerField(default=0)
    daily_volume = models.BigIntegerField(default=0)
    daily_value = models.FloatField(default=0.0)
    daily_trades = models.IntegerField(default=0)
    last_trade_date = models.CharField(max_length=8, blank=True, default="")
    daily_history_synced = models.BooleanField(default=False, db_index=True)
    daily_min_date = models.CharField(max_length=8, blank=True, default="")
    daily_max_date = models.CharField(max_length=8, blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "market_optioncontract"
        ordering = ["underlying__ticker", "maturity_date", "strike_price", "option_type"]
        indexes = [
            models.Index(fields=["underlying", "maturity_jalali"], name="idx_opt_under_mat"),
            models.Index(fields=["daily_history_synced", "is_active"], name="idx_opt_daily_sync"),
        ]

    def __str__(self) -> str:
        return f"{self.symbol} ({self.option_type} K={self.strike_price})"


class CrawlTask(models.Model):
    ins_code = models.CharField(max_length=32, db_index=True)
    symbol = models.CharField(max_length=32, blank=True, default="")
    instrument_kind = models.CharField(max_length=16, default="OPTION")
    trade_date = models.CharField(max_length=8, db_index=True)
    expected_trades = models.IntegerField(default=0)
    status = models.CharField(max_length=24, default="PENDING", db_index=True)
    attempts = models.IntegerField(default=0)
    raw_file_path = models.CharField(max_length=255, blank=True, default="")
    raw_byte_size = models.BigIntegerField(default=0)
    raw_sha256 = models.CharField(max_length=64, blank=True, default="")
    fetched_record_count = models.IntegerField(default=0)
    error_message = models.TextField(blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "market_crawltask"
        unique_together = ("ins_code", "trade_date")
        ordering = ["-trade_date", "ins_code"]
        indexes = [
            models.Index(fields=["status", "trade_date", "instrument_kind"], name="idx_ct_status_date_kind"),
            models.Index(fields=["instrument_kind", "status"], name="idx_ct_kind_status"),
        ]

    def __str__(self) -> str:
        return f"{self.symbol or self.ins_code} @ {self.trade_date} [{self.status}]"


class DataQualityReport(models.Model):
    ins_code = models.CharField(max_length=32, db_index=True)
    symbol = models.CharField(max_length=32, blank=True, default="")
    underlying_ticker = models.CharField(max_length=32, blank=True, default="")
    instrument_kind = models.CharField(max_length=16, default="OPTION")
    trade_date = models.CharField(max_length=8, db_index=True)
    expected_trades = models.IntegerField(default=0)
    cleaned_ticks = models.IntegerField(default=0)
    canceled_ticks = models.IntegerField(default=0)
    duplicate_ticks = models.IntegerField(default=0)
    missing_ticks = models.IntegerField(default=0)
    match_pct = models.FloatField(default=100.0)
    status = models.CharField(max_length=16, default="PASS", db_index=True)
    note = models.TextField(blank=True, default="")
    checked_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "market_dataqualityreport"
        unique_together = ("ins_code", "trade_date")
        ordering = ["missing_ticks", "-trade_date", "ins_code"]
        indexes = [
            models.Index(fields=["trade_date", "status"], name="idx_dq_date_status"),
            models.Index(fields=["instrument_kind", "status"], name="idx_dq_kind_status"),
        ]

    def __str__(self) -> str:
        return f"{self.symbol} ({self.trade_date}): {self.match_pct:.2f}% [{self.status}]"


class SystemSyncState(models.Model):
    key = models.CharField(max_length=32, unique=True, default="default")
    last_discovered_date = models.CharField(max_length=8, blank=True, default="")
    discovery_failed_dates = models.JSONField(default=list, blank=True)
    historical_discovery_cursor = models.CharField(max_length=8, blank=True, default="")
    historical_discovery_completed = models.BooleanField(default=False)
    last_sync_job_id = models.CharField(max_length=64, blank=True, default="")
    last_daily_sync_date = models.CharField(max_length=8, blank=True, default="")
    is_syncing = models.BooleanField(default=False, db_index=True)
    last_sync_trigger = models.CharField(max_length=32, blank=True, default="")
    last_sync_started_at = models.DateTimeField(null=True, blank=True)
    last_sync_finished_at = models.DateTimeField(null=True, blank=True)
    last_sync_status = models.CharField(max_length=32, default="idle")
    last_sync_summary = models.JSONField(default=dict, blank=True)
    last_error = models.TextField(blank=True, default="")
    last_etl_run_at = models.DateTimeField(null=True, blank=True)
    crawler_activity = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "market_systemsyncstate"

    def __str__(self) -> str:
        return (
            f"SystemSyncState({self.key}: syncing={self.is_syncing}, "
            f"discovered={self.last_discovered_date})"
        )
