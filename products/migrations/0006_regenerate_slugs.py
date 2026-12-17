from django.db import migrations
from django.utils.text import slugify


def regenerate(apps, schema_editor):
    for model_name, fallback in (("Category", "category"), ("Product", "product")):
        Model = apps.get_model("products", model_name)
        used = set()
        rows = list(Model.objects.order_by("pk"))
        for row in rows:
            text = row.name
            if model_name == "Product":
                text = f"{row.name} {row.category.name}"
            base = slugify(text)[:200] or fallback
            if base.isdigit():
                base = f"{fallback}-{base}"
            slug, number = base, 2
            while slug in used:
                slug = f"{base}-{number}"
                number += 1
            used.add(slug)
            row.slug = slug
        # আগে অস্থায়ী মান, যাতে unique constraint এ ধাক্কা না লাগে
        for row in rows:
            Model.objects.filter(pk=row.pk).update(slug=f"tmp--{row.pk}")
        for row in rows:
            Model.objects.filter(pk=row.pk).update(slug=row.slug)


class Migration(migrations.Migration):
    dependencies = [("products", "0005_slug_length")]
    operations = [migrations.RunPython(regenerate, migrations.RunPython.noop)]
