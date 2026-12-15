from django.db import migrations, models


class Migration(migrations.Migration):
    """Panchayats / municipalities are no longer owned by an Admin; names are unique globally."""

    dependencies = [
        ("accounts", "0006_user_contact_details"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="panchayat",
            name="uniq_panchayat_name_per_admin",
        ),
        migrations.RemoveField(
            model_name="panchayat",
            name="admin",
        ),
        migrations.AddConstraint(
            model_name="panchayat",
            constraint=models.UniqueConstraint(fields=["name_key"], name="uniq_panchayat_name"),
        ),
    ]
