from django.db import models
from django.utils.text import slugify
from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator
from vendors.models import Store
from decimal import Decimal, ROUND_HALF_UP
from django.utils import timezone
import uuid


def unique_slug(obj, text, fallback):
    """নাম থেকে slug; আগে থাকলে শেষে -2, -3 বসে"""
    base = slugify(text)[:200] or fallback
    if base.isdigit():
        base = f"{fallback}-{base}"
    others = type(obj)._default_manager.exclude(pk=obj.pk)
    slug, number = base, 2
    while others.filter(slug=slug).exists():
        slug = f"{base}-{number}"
        number += 1
    return slug


class Category(models.Model):
    name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    parent = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="subcategories"
    )
    image = models.ImageField(
        upload_to="categories/",
        blank=True,
        null=True
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    def save(self, *args, **kwargs):
            if not self.slug:
                self.slug = unique_slug(self, self.name, "category")
            super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Product(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
    store = models.ForeignKey(
        Store,
        on_delete=models.CASCADE,
        related_name="products"
    )
    name = models.CharField(max_length=200)
    brand = models.CharField(max_length=100, blank=True, default="")
    sku = models.CharField(max_length=60, blank=True, default="")
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="products"
    )
    description = models.TextField()
    price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0)]
    )
    discount_price=models.DecimalField(
        max_digits=10,
        null=True,
        blank=True,
        decimal_places=2,
        validators=[MinValueValidator(0)]
    )
    stock = models.PositiveIntegerField(default=0)
    weight = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)]
    )
    class WeightUnit(models.TextChoices):
        KG = "kg", "kg"
        GRAM = "g", "g"

    weight_unit = models.CharField(
        max_length=2,
        choices=WeightUnit.choices,
        default=WeightUnit.KG
    )
    has_discount = models.BooleanField(default=False)
    discount_percentage = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[
            MinValueValidator(0),
            MaxValueValidator(100)
        ]
    )
    discount_expired_at = models.DateTimeField(
        null=True,
        blank=True
    )
    mix_design_available = models.BooleanField(default=False)
    custom_design_available = models.BooleanField(default=False)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.APPROVED
    )
    # admin reject করলে কারণ এখানে থাকে (ভেন্ডর দেখে ঠিক করতে পারে); approve/resubmit হলে খালি হয়
    rejection_reason = models.TextField(blank=True, default="")
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["sku"],
                condition=~models.Q(sku=""),
                name="unique_product_sku",
            )
        ]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(self, f"{self.name} {self.category.name}", "product")
        if not self.sku:
            self.sku = f"SK-{uuid.uuid4().hex[:8].upper()}"
        super().save(*args, **kwargs)

    @property
    def weight_label(self):
        if self.weight is None:
            return None
        number = f"{self.weight:f}"
        if "." in number:
            number = number.rstrip("0").rstrip(".")
        return f"{number} {self.weight_unit}"

    def apply_discount(self, base_price):
        """base_price-এ প্রোডাক্টের চালু discount বসিয়ে দাম ফেরত দেয়"""
        if (
            self.has_discount
            and self.discount_percentage is not None
            and self.discount_percentage > 0
        ):
            if self.discount_expired_at and timezone.now() >= self.discount_expired_at:
                return base_price
            discount_amount = (
                base_price * Decimal(self.discount_percentage)
            ) / Decimal("100")
            discounted = base_price - discount_amount
            return discounted.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return base_price

    @property
    def final_price(self):
        return self.apply_discount(self.price)

    @property
    def has_variants(self):
        # prefetch করা থাকলে extra query হয় না
        return len(self.variants.all()) > 0

    def get_available_stock(self):
        """variant থাকলে active variant-গুলোর স্টকের যোগফল, না থাকলে নিজের stock"""
        variants = list(self.variants.all())
        if variants:
            return sum(v.stock for v in variants if v.is_active)
        return self.stock

    def __str__(self):
        return self.name


class ProductImage(models.Model):
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="images"
    )
    image = models.ImageField(
        upload_to="products/images/"
    )
    is_primary = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    def __str__(self):
        return f"{self.product.name} Image"
    
class ProductSize(models.Model):
    SIZE_CHOICES = [
        ("S", "Small"),
        ("M", "Medium"),
        ("L", "Large"),
        ("XL", "Extra Large"),
        ("XXL", "Double Extra Large"),
    ]
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="sizes"
    )
    size = models.CharField(
        max_length=10,
        choices=SIZE_CHOICES, blank=True, default=""
    )
    value = models.CharField(max_length=50)
    class Meta:
        unique_together = ("product", "size", "value")
    def __str__(self):
        return f"{self.product.name} - {self.size} "

class ProductAttribute(models.Model):
    """
    ভেন্ডরের নিজের ইচ্ছামতো attribute: Size, Color, Material, Storage, Weight ...
    name ফ্রি-টেক্সট, তাই নতুন ধরনের attribute-এর জন্য কোড/মাইগ্রেশন বদলাতে হয় না।
    একই name-এ একাধিক value দেওয়া যায় (যেমন Color: Red, Color: Blue)।
    """
    SUGGESTED_NAMES = [
        "Size", "Color", "Material", "Storage", "Weight",
        "Brand", "Style", "Pattern", "Fit", "Capacity",
    ]

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="attributes"
    )
    name = models.CharField(max_length=50)
    value = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(
                models.functions.Lower("name"),
                models.functions.Lower("value"),
                "product",
                name="unique_attribute_per_product",
            )
        ]

    def save(self, *args, **kwargs):
        self.name = " ".join(self.name.split())
        self.value = " ".join(self.value.split())
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.product.name} - {self.name}: {self.value}"


def make_options_key(options):
    """{"Color": "Black", "Storage": "128GB"} -> "|color=black|storage=128gb|"
    বড়-ছোট হাতের অক্ষর ও অতিরিক্ত space উপেক্ষা করে, order-ও গুরুত্বহীন"""
    parts = sorted(
        f"{' '.join(str(n).split()).lower()}={' '.join(str(v).split()).lower()}"
        for n, v in options.items()
    )
    return "|" + "|".join(parts) + "|"


class ProductVariant(models.Model):
    """
    একটা কেনা যায় এমন সংমিশ্রণ: যেমন Color=Black + Storage=128GB।
    নিজের SKU, (ঐচ্ছিক) নিজের দাম ও নিজের stock থাকে।
    """
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="variants"
    )
    sku = models.CharField(max_length=80, unique=True, blank=True)
    options = models.JSONField(default=dict)
    options_key = models.CharField(max_length=500, editable=False)
    price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
        help_text="খালি রাখলে প্রোডাক্টের দাম ব্যবহার হবে",
    )
    stock = models.PositiveIntegerField(default=0)
    image = models.ForeignKey(
        ProductImage,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="variants",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["product", "options_key"],
                name="unique_variant_options_per_product",
            )
        ]

    def save(self, *args, **kwargs):
        self.options = {
            " ".join(str(n).split()): " ".join(str(v).split())
            for n, v in self.options.items()
        }
        self.options_key = make_options_key(self.options)
        if not self.sku:
            number = self.product.variants.count() + 1
            sku = f"{self.product.sku}-{number}"
            while ProductVariant.objects.filter(sku=sku).exists():
                number += 1
                sku = f"{self.product.sku}-{number}"
            self.sku = sku
        super().save(*args, **kwargs)

    @property
    def label(self):
        return " / ".join(f"{n}: {v}" for n, v in self.options.items())

    @property
    def base_price(self):
        return self.price if self.price is not None else self.product.price

    @property
    def final_price(self):
        return self.product.apply_discount(self.base_price)

    def __str__(self):
        return f"{self.product.name} ({self.label})"
