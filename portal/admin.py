from django.contrib import admin

from .models import (
    AdminAuditLog,
    Category,
    ClaimRequest,
    ItemComment,
    LostFoundItem,
    PasswordResetOTP,
)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'description')
    search_fields = ('name',)


@admin.register(LostFoundItem)
class LostFoundItemAdmin(admin.ModelAdmin):
    list_display = (
        'tracking_code',
        'title',
        'category',
        'report_type',
        'status',
        'verification_status',
        'location',
        'date_reported',
        'reported_by',
    )
    list_filter = ('report_type', 'status', 'verification_status', 'category', 'date_reported')
    search_fields = ('tracking_code', 'title', 'location', 'description')
    readonly_fields = ('tracking_code', 'created_at', 'updated_at')


@admin.register(ClaimRequest)
class ClaimRequestAdmin(admin.ModelAdmin):
    list_display = ('claim_code', 'item', 'claimant', 'status', 'submitted_at')
    list_filter = ('status', 'submitted_at')
    search_fields = ('claim_code', 'item__tracking_code', 'item__title', 'claimant__username')
    readonly_fields = ('claim_code', 'submitted_at')


@admin.register(ItemComment)
class ItemCommentAdmin(admin.ModelAdmin):
    list_display = ('item', 'author', 'created_at', 'message')
    list_filter = ('created_at',)
    search_fields = ('item__tracking_code', 'item__title', 'author__email', 'message')
    readonly_fields = ('created_at',)


@admin.register(AdminAuditLog)
class AdminAuditLogAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'actor', 'action', 'target_type', 'target_label')
    list_filter = ('action', 'target_type', 'created_at')
    search_fields = ('target_label', 'remarks', 'actor__username')
    readonly_fields = ('created_at',)


@admin.register(PasswordResetOTP)
class PasswordResetOTPAdmin(admin.ModelAdmin):
    list_display = ('user', 'created_at', 'expires_at', 'is_used', 'attempts')
    list_filter = ('is_used', 'created_at')
    search_fields = ('user__email', 'user__username')
    readonly_fields = ('created_at', 'expires_at')
