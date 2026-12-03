from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("market", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="SystemSyncState",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("key", models.CharField(default="default", max_length=32, unique=True)),
                ("last_discovered_date", models.CharField(blank=True, default="", max_length=8)),
                ("last_daily_sync_date", models.CharField(blank=True, default="", max_length=8)),
                ("is_syncing", models.BooleanField(db_index=True, default=False)),
                ("last_sync_trigger", models.CharField(blank=True, default="", max_length=32)),
                ("last_sync_started_at", models.DateTimeField(blank=True, null=True)),
                ("last_sync_finished_at", models.DateTimeField(blank=True, null=True)),
                ("last_sync_status", models.CharField(default="idle", max_length=32)),
                ("last_sync_summary", models.JSONField(blank=True, default=dict)),
                ("last_error", models.TextField(blank=True, default="")),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"db_table": "market_systemsyncstate"},
        ),
    ]
