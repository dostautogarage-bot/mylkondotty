import django.core.validators
from decimal import Decimal
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='sitesettings',
            name='total_coupons',
            # 30000 = the previous fixed total, so existing installations keep working unchanged.
            field=models.PositiveIntegerField(default=30000, verbose_name='Total coupons'),
        ),
        migrations.AlterField(
            model_name='sitesettings',
            name='ticket_price',
            field=models.DecimalField(blank=True, decimal_places=2, help_text='Same price for every coupon. Leave unset until the price is confirmed.', max_digits=10, null=True, validators=[django.core.validators.MinValueValidator(Decimal('0.01'))], verbose_name='Coupon price (₹)'),
        ),
    ]
