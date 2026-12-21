from django.db import migrations, models


def clear_null_literal(apps, schema_editor):
    ProductSize = apps.get_model("products", "ProductSize")
    ProductSize.objects.filter(size="NULL").update(size="")


class Migration(migrations.Migration):

    dependencies = [
        ('products', '0004_backfill_product_sku'),
    ]

    operations = [
        migrations.AlterField(
            model_name='productsize',
            name='size',
            field=models.CharField(blank=True, choices=[('S', 'Small'), ('M', 'Medium'), ('L', 'Large'), ('XL', 'Extra Large'), ('XXL', 'Double Extra Large')], default='', max_length=10),
        ),
        migrations.RunPython(clear_null_literal, migrations.RunPython.noop),
    ]
