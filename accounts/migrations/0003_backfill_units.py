from django.db import migrations

from core.utils import clean_text, name_key


def create_units(apps, schema_editor):
    """Every existing Unit Coordinator gets a real Unit (one per panchayat + unit name)."""
    User = apps.get_model("accounts", "User")
    Unit = apps.get_model("accounts", "Unit")
    for user in User.objects.filter(role="unit", unit__isnull=True):
        name = clean_text(user.unit_name)
        unit, _ = Unit.objects.get_or_create(
            panchayat_id=user.panchayat_id, name_key=name_key(name), defaults={"name": name}
        )
        User.objects.filter(pk=user.pk).update(unit=unit, unit_name=unit.name)


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0002_units"),
    ]

    operations = [
        migrations.RunPython(create_units, migrations.RunPython.noop),
    ]
