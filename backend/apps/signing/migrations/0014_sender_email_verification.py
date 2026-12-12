from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("signing", "0013_deadlines_reminders_266"),
    ]

    operations = [
        migrations.AddField(
            model_name="document",
            name="sender_email_verified_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="document",
            name="sender_verification_attempts",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="document",
            name="sender_verification_code_hash",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="document",
            name="sender_verification_expires_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
