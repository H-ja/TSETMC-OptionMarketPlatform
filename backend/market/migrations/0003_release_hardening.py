from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("market", "0002_systemsyncstate")]

    operations = [
        migrations.AddField(
            model_name="systemsyncstate",
            name="discovery_failed_dates",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name="systemsyncstate",
            name="last_sync_job_id",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
    ]
