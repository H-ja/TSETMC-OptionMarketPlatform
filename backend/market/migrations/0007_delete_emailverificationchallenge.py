from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("market", "0006_emailverificationchallenge"),
    ]

    operations = [
        migrations.DeleteModel(
            name="EmailVerificationChallenge",
        ),
    ]
