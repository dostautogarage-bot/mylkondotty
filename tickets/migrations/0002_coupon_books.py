from django.db import migrations, models

BOOK_SIZE = 50


def backfill_books(apps, schema_editor):
    """Book of a coupon = (number - 1) // 50 + 1. Existing assignments stay on the coupon rows."""
    Ticket = apps.get_model("tickets", "Ticket")
    last = Ticket.objects.order_by("-number").values_list("number", flat=True).first() or 0
    for book in range((last - 1) // BOOK_SIZE + 1):
        first = book * BOOK_SIZE + 1
        Ticket.objects.filter(number__gte=first, number__lte=first + BOOK_SIZE - 1).update(book=book + 1)


class Migration(migrations.Migration):

    dependencies = [
        ('tickets', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='ticket',
            name='book',
            field=models.PositiveIntegerField(db_index=True, default=0),
        ),
        migrations.RunPython(backfill_books, migrations.RunPython.noop),
        # The total is now configurable, so the fixed upper bound goes away.
        migrations.RemoveConstraint(model_name='ticket', name='ticket_number_in_range'),
        migrations.AddConstraint(
            model_name='ticket',
            constraint=models.CheckConstraint(condition=models.Q(('number__gte', 1)), name='ticket_number_positive'),
        ),
        # Books replace the one-range-per-user allocations; who holds a coupon lives on the coupon rows.
        migrations.DeleteModel(name='TicketAllocation'),
    ]
