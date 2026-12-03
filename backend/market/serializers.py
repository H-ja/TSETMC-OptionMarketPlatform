"""
DRF Serializers for Underlying Assets, Option Contracts, Crawl Tasks, and Quality Reports.
"""

from __future__ import annotations

from rest_framework import serializers

from market.models import CrawlTask, DataQualityReport, OptionContract, UnderlyingAsset


class UnderlyingAssetSerializer(serializers.ModelSerializer):
    """Serializer for the 25 TSE underlying stocks with option activity rollups."""

    price_change = serializers.FloatField(read_only=True)
    price_change_pct = serializers.FloatField(read_only=True)
    active_options_count = serializers.IntegerField(read_only=True)
    expired_options_count = serializers.IntegerField(read_only=True)
    total_options_count = serializers.IntegerField(read_only=True)
    total_option_volume = serializers.IntegerField(read_only=True)
    total_option_value = serializers.FloatField(read_only=True)

    class Meta:
        model = UnderlyingAsset
        fields = [
            "id",
            "ticker",
            "name_fa",
            "name_en",
            "ins_code",
            "sector",
            "last_price",
            "prev_close",
            "price_change",
            "price_change_pct",
            "daily_volume",
            "daily_value",
            "daily_history_synced",
            "daily_min_date",
            "daily_max_date",
            "active_options_count",
            "expired_options_count",
            "total_options_count",
            "total_option_volume",
            "total_option_value",
        ]


class OptionContractSerializer(serializers.ModelSerializer):
    """Serializer for option contracts enriched with live/replay moneyness & Greeks."""

    underlying_ticker = serializers.CharField(source="underlying.ticker", read_only=True)
    underlying_name_fa = serializers.CharField(source="underlying.name_fa", read_only=True)
    underlying_ins_code = serializers.CharField(source="underlying.ins_code", read_only=True)
    underlying_price = serializers.FloatField(read_only=True)
    price_change = serializers.FloatField(read_only=True)
    price_change_pct = serializers.FloatField(read_only=True)
    intrinsic_value = serializers.FloatField(read_only=True)
    time_value = serializers.FloatField(read_only=True)
    moneyness_pct = serializers.FloatField(read_only=True)
    moneyness_status = serializers.CharField(read_only=True)
    days_to_maturity = serializers.IntegerField(read_only=True)

    class Meta:
        model = OptionContract
        fields = [
            "id",
            "ins_code",
            "symbol",
            "title_fa",
            "underlying_ticker",
            "underlying_name_fa",
            "underlying_ins_code",
            "underlying_price",
            "option_type",
            "strike_price",
            "maturity_jalali",
            "maturity_date",
            "days_to_maturity",
            "contract_size",
            "is_active",
            "last_price",
            "close_price",
            "prev_close",
            "price_change",
            "price_change_pct",
            "bid_price",
            "ask_price",
            "bid_volume",
            "ask_volume",
            "open_interest",
            "daily_volume",
            "daily_value",
            "daily_trades",
            "last_trade_date",
            "intrinsic_value",
            "time_value",
            "moneyness_pct",
            "moneyness_status",
        ]


class CrawlTaskSerializer(serializers.ModelSerializer):
    class Meta:
        model = CrawlTask
        fields = [
            "id",
            "ins_code",
            "symbol",
            "instrument_kind",
            "trade_date",
            "expected_trades",
            "status",
            "attempts",
            "raw_file_path",
            "raw_byte_size",
            "fetched_record_count",
            "error_message",
            "updated_at",
        ]


class DataQualityReportSerializer(serializers.ModelSerializer):
    class Meta:
        model = DataQualityReport
        fields = [
            "id",
            "ins_code",
            "symbol",
            "underlying_ticker",
            "instrument_kind",
            "trade_date",
            "expected_trades",
            "cleaned_ticks",
            "canceled_ticks",
            "duplicate_ticks",
            "missing_ticks",
            "match_pct",
            "status",
            "note",
            "checked_at",
        ]


class BlackScholesInputSerializer(serializers.Serializer):
    ins_code = serializers.CharField(required=False, allow_blank=True, max_length=24)
    option_type = serializers.ChoiceField(choices=["CALL", "PUT"], default="CALL")
    spot_price = serializers.FloatField(min_value=0.0001)
    strike_price = serializers.FloatField(min_value=0.0001)
    days_to_expiry = serializers.FloatField(min_value=0.0, max_value=3650.0)
    volatility = serializers.FloatField(min_value=0.0001, max_value=10.0, help_text="Annualized decimal (e.g. 0.45 for 45%)")
    risk_free_rate = serializers.FloatField(min_value=-0.2, max_value=2.0, default=0.25)
    dividend_yield = serializers.FloatField(min_value=0.0, max_value=1.0, default=0.0)


class ImpliedVolatilityInputSerializer(serializers.Serializer):
    ins_code = serializers.CharField(required=False, allow_blank=True, max_length=24)
    option_type = serializers.ChoiceField(choices=["CALL", "PUT"], default="CALL")
    market_price = serializers.FloatField(min_value=0.0001)
    spot_price = serializers.FloatField(min_value=0.0001)
    strike_price = serializers.FloatField(min_value=0.0001)
    days_to_expiry = serializers.FloatField(min_value=0.0001, max_value=3650.0)
    risk_free_rate = serializers.FloatField(min_value=-0.2, max_value=2.0, default=0.25)
    dividend_yield = serializers.FloatField(min_value=0.0, max_value=1.0, default=0.0)


class StrategyLegSerializer(serializers.Serializer):
    instrument_type = serializers.ChoiceField(choices=["CALL", "PUT", "UNDERLYING"])
    side = serializers.ChoiceField(choices=["LONG", "SHORT"], default="LONG")
    quantity = serializers.FloatField(min_value=0.001, default=1.0)
    strike = serializers.FloatField(required=False, allow_null=True, min_value=0.0001)
    premium = serializers.FloatField(min_value=0.0)
    contract_size = serializers.IntegerField(min_value=1, default=1000)
    days_to_expiry = serializers.FloatField(required=False, allow_null=True, min_value=0.0)
    volatility = serializers.FloatField(required=False, allow_null=True, min_value=0.0001, max_value=10.0)


class StrategyPayoffInputSerializer(serializers.Serializer):
    spot_price = serializers.FloatField(min_value=0.0001)
    strategy_preset = serializers.CharField(required=False, allow_blank=True)
    legs = StrategyLegSerializer(many=True, required=False)
    volatility = serializers.FloatField(min_value=0.0001, max_value=10.0, default=0.45)
    days_to_expiry = serializers.FloatField(min_value=0.0, max_value=3650.0, default=30.0)
    contract_size = serializers.IntegerField(min_value=1, default=1000)
    risk_free_rate = serializers.FloatField(min_value=-0.2, max_value=2.0, default=0.25)
    dividend_yield = serializers.FloatField(min_value=0.0, max_value=1.0, default=0.0)
    include_fees = serializers.BooleanField(default=False)
    min_spot = serializers.FloatField(required=False, allow_null=True, min_value=0.0)
    max_spot = serializers.FloatField(required=False, allow_null=True, min_value=0.0001)
    num_points = serializers.IntegerField(min_value=21, max_value=201, default=81)


class RegisterSerializer(serializers.Serializer):
    first_name = serializers.CharField(max_length=150, trim_whitespace=True)
    last_name = serializers.CharField(max_length=150, trim_whitespace=True)
    username = serializers.RegexField(
        regex=r"^[\w.@+-]{3,150}$",
        min_length=3,
        max_length=150,
        trim_whitespace=True,
        error_messages={
            "invalid": "نام کاربری باید حداقل ۳ کاراکتر و شامل حروف انگلیسی، اعداد یا @/./+/-/_ باشد.",
        },
    )
    password = serializers.CharField(write_only=True, min_length=8, max_length=128)


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150, trim_whitespace=True, required=False, allow_blank=True)
    identifier = serializers.CharField(max_length=254, trim_whitespace=True, required=False, allow_blank=True)
    password = serializers.CharField(write_only=True, max_length=128)

    def validate(self, attrs: dict) -> dict:
        username = str(attrs.get("username") or attrs.get("identifier") or "").strip()
        if not username:
            raise serializers.ValidationError({"username": "لطفاً نام کاربری را وارد کنید."})
        attrs["username"] = username
        return attrs


class ProfileUpdateSerializer(serializers.Serializer):
    first_name = serializers.CharField(max_length=150, trim_whitespace=True)
    last_name = serializers.CharField(max_length=150, trim_whitespace=True)
