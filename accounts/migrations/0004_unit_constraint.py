from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0003_backfill_units"),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="user",
            constraint=models.CheckConstraint(
                condition=models.Q(models.Q(("role", "unit"), ("unit__isnull", False)), models.Q(models.Q(("role", "unit"), _negated=True), ("unit__isnull", True)), _connector="OR"),
                name="user_unit_iff_unit_role",
            ),
        ),
    ]
