from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone


class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)

    class Meta:
        verbose_name_plural = 'Categories'
        ordering = ['name']

    def __str__(self):
        return self.name


class LostFoundItem(models.Model):
    REPORT_TYPE_FOUND = 'FOUND'
    REPORT_TYPE_LOST = 'LOST'
    REPORT_TYPE_CHOICES = [
        (REPORT_TYPE_FOUND, 'Found Item'),
        (REPORT_TYPE_LOST, 'Lost Item'),
    ]

    STATUS_UNCLAIMED = 'UNCLAIMED'
    STATUS_PENDING = 'PENDING'
    STATUS_RETURNED = 'RETURNED'
    STATUS_CHOICES = [
        (STATUS_UNCLAIMED, 'Unclaimed'),
        (STATUS_PENDING, 'Claim Pending'),
        (STATUS_RETURNED, 'Returned'),
    ]

    VERIFICATION_PENDING = 'PENDING'
    VERIFICATION_VERIFIED = 'VERIFIED'
    VERIFICATION_REJECTED = 'REJECTED'
    VERIFICATION_STATUS_CHOICES = [
        (VERIFICATION_PENDING, 'Pending Verification'),
        (VERIFICATION_VERIFIED, 'Verified'),
        (VERIFICATION_REJECTED, 'Rejected'),
    ]

    tracking_code = models.CharField(max_length=20, unique=True, blank=True)
    title = models.CharField(max_length=150)
    category = models.ForeignKey(
        Category,
        on_delete=models.CASCADE,
        related_name='items',
    )
    report_type = models.CharField(max_length=10, choices=REPORT_TYPE_CHOICES)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_UNCLAIMED,
    )
    verification_status = models.CharField(
        max_length=20,
        choices=VERIFICATION_STATUS_CHOICES,
        default=VERIFICATION_PENDING,
    )
    admin_remarks = models.TextField(blank=True)
    location = models.CharField(max_length=150)
    date_reported = models.DateField()
    description = models.TextField()
    verification_hint = models.CharField(max_length=255)
    image = models.ImageField(upload_to='items/', blank=True, null=True)
    reported_by = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='reported_items',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def get_evidence_url(self):
        """Return photo URL from direct URL, Supabase item-evidence bucket, or local media."""
        if not self.image or not self.image.name:
            return None
        name = str(self.image.name).strip()
        if name.startswith(('http://', 'https://')):
            return name
        supabase_url = getattr(settings, 'SUPABASE_URL', '').strip().rstrip('/')
        supabase_bucket = getattr(settings, 'SUPABASE_BUCKET', 'item-evidence').strip().strip('/')
        if supabase_url and not self.image.storage.exists(name):
            return f'{supabase_url}/storage/v1/object/public/{supabase_bucket}/{name.lstrip("/")}'
        try:
            return self.image.url
        except ValueError:
            return None

    def save(self, *args, **kwargs):
        if not self.tracking_code:
            existing_codes = LostFoundItem.objects.filter(
                tracking_code__startswith='UA-LF-'
            ).values_list('tracking_code', flat=True)
            max_num = 0
            for code in existing_codes:
                suffix = code.removeprefix('UA-LF-')
                if suffix.isdigit():
                    max_num = max(max_num, int(suffix))
            self.tracking_code = f'UA-LF-{max_num + 1:04d}'
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.tracking_code} - {self.title}'


class ClaimRequest(models.Model):
    STATUS_PENDING = 'PENDING'
    STATUS_APPROVED = 'APPROVED'
    STATUS_REJECTED = 'REJECTED'
    STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending Review'),
        (STATUS_APPROVED, 'Approved for Pickup'),
        (STATUS_REJECTED, 'Rejected'),
    ]

    item = models.ForeignKey(
        LostFoundItem,
        on_delete=models.CASCADE,
        related_name='claims',
    )
    claimant = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='claims',
    )
    proof_description = models.TextField()
    claim_code = models.CharField(max_length=20, unique=True, blank=True)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_PENDING,
    )
    admin_remarks = models.TextField(blank=True)
    submitted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-submitted_at']

    def save(self, *args, **kwargs):
        if not self.claim_code:
            existing_codes = ClaimRequest.objects.filter(
                claim_code__startswith='CLM-'
            ).values_list('claim_code', flat=True)
            max_num = 0
            for code in existing_codes:
                suffix = code.removeprefix('CLM-')
                if suffix.isdigit():
                    max_num = max(max_num, int(suffix))
            self.claim_code = f'CLM-{max_num + 1:04d}'
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.claim_code} - {self.item.title} ({self.claimant.username})'


class ItemComment(models.Model):
    item = models.ForeignKey(
        LostFoundItem,
        on_delete=models.CASCADE,
        related_name='comments',
    )
    author = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='item_comments',
    )
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f'Comment on {self.item.tracking_code} by {self.author.email or self.author.username}'


class AdminAuditLog(models.Model):
    ACTION_ITEM_VERIFIED = 'ITEM_VERIFIED'
    ACTION_ITEM_REJECTED = 'ITEM_REJECTED'
    ACTION_ITEM_RELEASED = 'ITEM_RELEASED'
    ACTION_CLAIM_APPROVED = 'CLAIM_APPROVED'
    ACTION_CLAIM_REJECTED = 'CLAIM_REJECTED'
    ACTION_USER_ROLE_UPDATED = 'USER_ROLE_UPDATED'
    ACTION_COMMENT_DELETED = 'COMMENT_DELETED'

    ACTION_CHOICES = [
        (ACTION_ITEM_VERIFIED, 'Item Verified'),
        (ACTION_ITEM_REJECTED, 'Item Rejected'),
        (ACTION_ITEM_RELEASED, 'Item Claimed / Released'),
        (ACTION_CLAIM_APPROVED, 'Claim Approved'),
        (ACTION_CLAIM_REJECTED, 'Claim Rejected'),
        (ACTION_USER_ROLE_UPDATED, 'User Role Updated'),
        (ACTION_COMMENT_DELETED, 'Comment Moderated'),
    ]

    actor = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='admin_audit_logs',
    )
    action = models.CharField(max_length=40, choices=ACTION_CHOICES)
    target_type = models.CharField(max_length=40)
    target_label = models.CharField(max_length=180)
    remarks = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        actor_name = self.actor.username if self.actor else 'System'
        return f'{self.get_action_display()} - {self.target_label} ({actor_name})'


class PasswordResetOTP(models.Model):
    MAX_ATTEMPTS = 5
    EXPIRY_MINUTES = 10
    RESEND_COOLDOWN_SECONDS = 60

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='password_reset_otps',
    )
    code = models.CharField(max_length=6)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    is_used = models.BooleanField(default=False)
    attempts = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Password Reset OTP'
        verbose_name_plural = 'Password Reset OTPs'

    def save(self, *args, **kwargs):
        if not self.expires_at:
            self.expires_at = timezone.now() + timedelta(minutes=self.EXPIRY_MINUTES)
        super().save(*args, **kwargs)

    @property
    def is_expired(self):
        return timezone.now() > self.expires_at

    @property
    def is_valid(self):
        return not self.is_used and not self.is_expired and self.attempts < self.MAX_ATTEMPTS

    def __str__(self):
        return f'OTP for {self.user.email or self.user.username} (used={self.is_used})'
