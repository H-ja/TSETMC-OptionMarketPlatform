# Generated for the initial TSETMC market schema.
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="UnderlyingAsset",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("ticker", models.CharField(db_index=True, max_length=32, unique=True)),
                ("name_fa", models.CharField(max_length=128)),
                ("name_en", models.CharField(blank=True, default="", max_length=128)),
                ("ins_code", models.CharField(db_index=True, max_length=32, unique=True)),
                ("sector", models.CharField(blank=True, default="", max_length=128)),
                ("last_price", models.FloatField(default=0.0)),
                ("prev_close", models.FloatField(default=0.0)),
                ("daily_volume", models.BigIntegerField(default=0)),
                ("daily_value", models.FloatField(default=0.0)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"db_table": "market_underlyingasset", "ordering": ["ticker"]},
        ),
        migrations.CreateModel(
            name="CrawlTask",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("ins_code", models.CharField(db_index=True, max_length=32)),
                ("symbol", models.CharField(blank=True, default="", max_length=32)),
                ("instrument_kind", models.CharField(default="OPTION", max_length=16)),
                ("trade_date", models.CharField(db_index=True, max_length=8)),
                ("expected_trades", models.IntegerField(default=0)),
                ("status", models.CharField(db_index=True, default="PENDING", max_length=24)),
                ("attempts", models.IntegerField(default=0)),
                ("raw_file_path", models.CharField(blank=True, default="", max_length=255)),
                ("raw_byte_size", models.BigIntegerField(default=0)),
                ("raw_sha256", models.CharField(blank=True, default="", max_length=64)),
                ("fetched_record_count", models.IntegerField(default=0)),
                ("error_message", models.TextField(blank=True, default="")),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"db_table": "market_crawltask", "ordering": ["-trade_date", "ins_code"], "unique_together": {("ins_code", "trade_date")}},
        ),
        migrations.CreateModel(
            name="DataQualityReport",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("ins_code", models.CharField(db_index=True, max_length=32)),
                ("symbol", models.CharField(blank=True, default="", max_length=32)),
                ("underlying_ticker", models.CharField(blank=True, default="", max_length=32)),
                ("instrument_kind", models.CharField(default="OPTION", max_length=16)),
                ("trade_date", models.CharField(db_index=True, max_length=8)),
                ("expected_trades", models.IntegerField(default=0)),
                ("cleaned_ticks", models.IntegerField(default=0)),
                ("canceled_ticks", models.IntegerField(default=0)),
                ("duplicate_ticks", models.IntegerField(default=0)),
                ("missing_ticks", models.IntegerField(default=0)),
                ("match_pct", models.FloatField(default=100.0)),
                ("status", models.CharField(db_index=True, default="PASS", max_length=16)),
                ("note", models.TextField(blank=True, default="")),
                ("checked_at", models.DateTimeField(auto_now=True)),
            ],
            options={"db_table": "market_dataqualityreport", "ordering": ["missing_ticks", "-trade_date", "ins_code"], "unique_together": {("ins_code", "trade_date")}},
        ),
        migrations.CreateModel(
            name="OptionContract",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("ins_code", models.CharField(db_index=True, max_length=32, unique=True)),
                ("symbol", models.CharField(db_index=True, max_length=32)),
                ("title_fa", models.CharField(max_length=160)),
                ("option_type", models.CharField(choices=[("CALL", "Call (اختیار خرید)"), ("PUT", "Put (اختیار فروش)")], db_index=True, max_length=8)),
                ("strike_price", models.FloatField(db_index=True)),
                ("maturity_jalali", models.CharField(db_index=True, max_length=16)),
                ("maturity_date", models.DateField(db_index=True)),
                ("contract_size", models.IntegerField(default=1000)),
                ("is_active", models.BooleanField(db_index=True, default=True)),
                ("last_price", models.FloatField(default=0.0)),
                ("close_price", models.FloatField(default=0.0)),
                ("prev_close", models.FloatField(default=0.0)),
                ("bid_price", models.FloatField(default=0.0)),
                ("ask_price", models.FloatField(default=0.0)),
                ("open_interest", models.BigIntegerField(default=0)),
                ("daily_volume", models.BigIntegerField(default=0)),
                ("daily_value", models.FloatField(default=0.0)),
                ("daily_trades", models.IntegerField(default=0)),
                ("last_trade_date", models.CharField(blank=True, default="", max_length=8)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("underlying", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="options", to="market.underlyingasset")),
            ],
            options={"db_table": "market_optioncontract", "ordering": ["underlying__ticker", "maturity_date", "strike_price", "option_type"]},
        ),
    ]
