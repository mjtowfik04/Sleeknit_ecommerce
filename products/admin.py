from django.contrib import admin
from .models import Product, ProductImage,Category,ProductSize,ProductAttribute,ProductVariant
admin.site.register(Product)
admin.site.register(ProductImage)
admin.site.register(Category)
admin.site.register(ProductSize)
admin.site.register(ProductAttribute)
admin.site.register(ProductVariant)
