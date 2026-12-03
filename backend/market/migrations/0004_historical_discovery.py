from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("market", "0003_release_hardening")]

    operations = [
        migrations.AddField(model_name="systemsyncstate", name="historical_discovery_cursor", field=models.CharField(blank=True, default="", max_length=8)),
        migrations.AddField(model_name="systemsyncstate", name="historical_discovery_completed", field=models.BooleanField(default=False)),
    ]
