from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("market", "0005_historical_tracking_and_indexes"),
    ]

    operations = [
        migrations.CreateModel(
            name="EmailVerificationChallenge",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("email", models.EmailField(db_index=True, max_length=254)),
                (
                    "purpose",
                    models.CharField(
                        choices=[("SIGNUP", "Signup Verification")],
                        db_index=True,
                        default="SIGNUP",
                        max_length=16,
                    ),
                ),
                ("first_name", models.CharField(blank=True, default="", max_length=150)),
                ("last_name", models.CharField(blank=True, default="", max_length=150)),
                ("password_hash", models.CharField(blank=True, default="", max_length=255)),
                ("code_hash", models.CharField(max_length=255)),
                ("expires_at", models.DateTimeField(db_index=True)),
                ("last_sent_at", models.DateTimeField()),
                ("attempts", models.PositiveSmallIntegerField(default=0)),
                ("is_used", models.BooleanField(db_index=True, default=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "db_table": "market_emailverificationchallenge",
                "ordering": ["-created_at"],
                "indexes": [
                    models.Index(fields=["email", "purpose", "is_used"], name="idx_evc_email_purp_used"),
                ],
            },
        ),
    ]
