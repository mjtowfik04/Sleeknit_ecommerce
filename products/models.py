from django.db import models
from django.utils.text import slugify
from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator
from vendors.models import Store
from decimal import Decimal, ROUND_HALF_UP
from django.utils import timezone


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
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(self, f"{self.name} {self.category.name}", "product")
        super().save(*args, **kwargs)

    @property
    def weight_label(self):
        if self.weight is None:
            return None
        number = f"{self.weight:f}"
        if "." in number:
            number = number.rstrip("0").rstrip(".")
        return f"{number} {self.weight_unit}"

    @property
    def final_price(self):
        if (
            self.has_discount
            and self.discount_percentage is not None
            and self.discount_percentage > 0
            ):

            if self.discount_expired_at and timezone.now() >= self.discount_expired_at:
                return self.price

            discount_amount = (
                self.price * Decimal(self.discount_percentage)
            ) / Decimal("100")
            discounted = self.price - discount_amount
            return discounted.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        return self.price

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
        ("NULL","NULL"),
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
        choices=SIZE_CHOICES,default='NULL'
    )
    value = models.CharField(max_length=50)
    class Meta:
        unique_together = ("product", "size", "value")
    def __str__(self):
        return f"{self.product.name} - {self.size} "