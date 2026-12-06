
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):

    ordering = ['email']

    list_display = [
        'id',
        'email',
        'name',
        'user_name',
        'role',
        'phone',
        'is_staff',
        'is_active',
    ]

    list_filter = [
        'role',
        'is_staff',
        'is_active',
        'is_superuser',
    ]

    search_fields = [
        'email',
        'name',
        'user_name',
        'phone',
    ]

    fieldsets = (
        ('Personal Information', {
            'fields': (
                'email',
                'name',
                'user_name',
                'phone',
                'role',
                'password',
            )
        }),

        ('Permissions', {
            'fields': (
                'is_active',
                'is_staff',
                'is_superuser',
                'groups',
                'user_permissions',
            )
        }),

        ('Important Dates', {
            'fields': (
                'last_login',
                'date_joined',
            )
        }),
    )

    add_fieldsets = (
        ('Create New User', {
            'classes': ('wide',),
            'fields': (
                'email',
                'name',
                'user_name',
                'role',
                'phone',
                'password1',
                'password2',
                'is_staff',
                'is_superuser',
            ),
        }),
    )

    readonly_fields = [
        'last_login',
        'date_joined',
    ]
