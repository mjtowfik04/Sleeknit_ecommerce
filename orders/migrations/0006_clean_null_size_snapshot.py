from django.db import migrations


def clean(apps, schema_editor):
    OrderItem = apps.get_model("orders", "OrderItem")
    for item in OrderItem.objects.filter(size__startswith="NULL"):
        text = item.size
        if text == "NULL":
            item.size = ""
        elif text.startswith("NULL - "):
            item.size = text[len("NULL - "):]
        else:
            continue
        item.save(update_fields=["size"])


class Migration(migrations.Migration):

    dependencies = [
        ('orders', '0005_checkout_pricing'),
        ('products', '0005_size_remove_null_literal'),
    ]

    operations = [
        migrations.RunPython(clean, migrations.RunPython.noop),
    ]
