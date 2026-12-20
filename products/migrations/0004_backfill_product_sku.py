import uuid

from django.db import migrations


def backfill(apps, schema_editor):
    """আগে থেকে থাকা প্রোডাক্টগুলোর খালি SKU ভরে দেয়"""
    Product = apps.get_model("products", "Product")
    for product in Product.objects.filter(sku=""):
        sku = f"SK-{uuid.uuid4().hex[:8].upper()}"
        while Product.objects.filter(sku=sku).exists():
            sku = f"SK-{uuid.uuid4().hex[:8].upper()}"
        Product.objects.filter(pk=product.pk).update(sku=sku)


class Migration(migrations.Migration):
    dependencies = [("products", "0003_variants_attributes_brand_sku")]
    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
