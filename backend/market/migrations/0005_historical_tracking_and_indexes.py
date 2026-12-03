from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("market", "0004_historical_discovery"),
    ]

    operations = [
        migrations.AddField(
            model_name="underlyingasset",
            name="daily_history_synced",
            field=models.BooleanField(db_index=True, default=False),
        ),
        migrations.AddField(
            model_name="underlyingasset",
            name="daily_min_date",
            field=models.CharField(blank=True, default="", max_length=8),
        ),
        migrations.AddField(
            model_name="underlyingasset",
            name="daily_max_date",
            field=models.CharField(blank=True, default="", max_length=8),
        ),
        migrations.AddField(
            model_name="optioncontract",
            name="bid_volume",
            field=models.BigIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="optioncontract",
            name="ask_volume",
            field=models.BigIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="optioncontract",
            name="daily_history_synced",
            field=models.BooleanField(db_index=True, default=False),
        ),
        migrations.AddField(
            model_name="optioncontract",
            name="daily_min_date",
            field=models.CharField(blank=True, default="", max_length=8),
        ),
        migrations.AddField(
            model_name="optioncontract",
            name="daily_max_date",
            field=models.CharField(blank=True, default="", max_length=8),
        ),
        migrations.AddField(
            model_name="systemsyncstate",
            name="last_etl_run_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="systemsyncstate",
            name="crawler_activity",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddIndex(
            model_name="optioncontract",
            index=models.Index(fields=["underlying", "maturity_jalali"], name="idx_opt_under_mat"),
        ),
        migrations.AddIndex(
            model_name="optioncontract",
            index=models.Index(fields=["daily_history_synced", "is_active"], name="idx_opt_daily_sync"),
        ),
        migrations.AddIndex(
            model_name="crawltask",
            index=models.Index(fields=["status", "trade_date", "instrument_kind"], name="idx_ct_status_date_kind"),
        ),
        migrations.AddIndex(
            model_name="crawltask",
            index=models.Index(fields=["instrument_kind", "status"], name="idx_ct_kind_status"),
        ),
        migrations.AddIndex(
            model_name="dataqualityreport",
            index=models.Index(fields=["trade_date", "status"], name="idx_dq_date_status"),
        ),
        migrations.AddIndex(
            model_name="dataqualityreport",
            index=models.Index(fields=["instrument_kind", "status"], name="idx_dq_kind_status"),
        ),
    ]
