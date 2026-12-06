from datetime import timedelta
from functools import wraps
import logging
import secrets

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.mail import send_mail
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .backends import is_allowed_ua_email
from .forms import (
    ClaimRequestForm,
    ForgotPasswordRequestForm,
    ForgotPasswordResetForm,
    ForgotPasswordVerifyForm,
    ItemCommentForm,
    LoginForm,
    LostFoundItemForm,
    RegisterForm,
    UA_LOGIN_DOMAIN_ERROR,
    UA_REGISTER_DOMAIN_ERROR,
)
from .models import (
    AdminAuditLog,
    Category,
    ClaimRequest,
    ItemComment,
    LostFoundItem,
    PasswordResetOTP,
)

logger = logging.getLogger(__name__)


def staff_required(view_func):
    """Ensure the authenticated user has staff or superuser privileges."""

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not (request.user.is_staff or request.user.is_superuser):
            return render(request, 'portal/403.html', status=403)
        return view_func(request, *args, **kwargs)

    return _wrapped


def login_view(request):
    if request.user.is_authenticated:
        return redirect('dashboard')

    if request.method == 'POST':
        submitted_email = (request.POST.get('email') or '').strip()
        form = LoginForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            login(request, user, backend='portal.backends.UAEmailAuthBackend')
            messages.success(request, f'Welcome back, {user.email or user.username}!')
            next_url = request.POST.get('next') or request.GET.get('next')
            if next_url and url_has_allowed_host_and_scheme(
                next_url,
                allowed_hosts={request.get_host()},
                require_https=request.is_secure(),
            ):
                return redirect(next_url)
            return redirect('dashboard')
        if submitted_email and not is_allowed_ua_email(submitted_email):
            messages.error(request, UA_LOGIN_DOMAIN_ERROR)
        else:
            messages.error(request, 'Invalid @ua.edu.ph email address or password. Please try again.')
    else:
        form = LoginForm(request)

    return render(
        request,
        'portal/login.html',
        {'form': form, 'next': request.GET.get('next', '')},
    )


def register_view(request):
    if request.user.is_authenticated:
        return redirect('dashboard')

    if request.method == 'POST':
        submitted_email = (request.POST.get('email') or '').strip()
        form = RegisterForm(request.POST)
        if form.is_valid():
            user = form.save()
            messages.success(
                request,
                f'Account created for "{user.email}". You may now sign in with your @ua.edu.ph email.',
            )
            return redirect('login')
        if submitted_email and not is_allowed_ua_email(submitted_email):
            messages.error(request, UA_REGISTER_DOMAIN_ERROR)
        else:
            messages.error(request, 'Please correct the errors below to complete registration.')
    else:
        form = RegisterForm()

    return render(request, 'portal/register.html', {'form': form})


def logout_view(request):
    if request.user.is_authenticated:
        logout(request)
        messages.success(request, 'You have been signed out.')
    return redirect('login')


def _clear_password_reset_session(request):
    for key in (
        'reset_email',
        'reset_verified_user_id',
        'reset_verified_otp_id',
        'reset_last_sent_ts',
    ):
        request.session.pop(key, None)


def _issue_and_send_otp(user):
    """Invalidate previous unused OTPs, create a fresh 6-digit code, and email it."""
    PasswordResetOTP.objects.filter(user=user, is_used=False).update(is_used=True)
    code = f'{secrets.randbelow(1_000_000):06d}'
    expires_at = timezone.now() + timedelta(minutes=PasswordResetOTP.EXPIRY_MINUTES)
    otp = PasswordResetOTP.objects.create(
        user=user,
        code=code,
        expires_at=expires_at,
    )

    subject = 'UA ASSUMPTIONFIND — Your 6-Digit Password Reset Code'
    plain_message = (
        f'Hello,\n\n'
        f'We received a password reset request for your UA ASSUMPTIONFIND account ({user.email}).\n\n'
        f'Your 6-digit verification code is: {code}\n\n'
        f'This code will expire in {PasswordResetOTP.EXPIRY_MINUTES} minutes.\n'
        f'If you did not request this password reset, you may safely ignore this email.\n\n'
        f'— UA ASSUMPTIONFIND • University of the Assumption'
    )
    html_message = (
        f'<div style="font-family: Inter, Arial, sans-serif; max-width: 520px; margin: 0 auto; '
        f'border: 1px solid #DEE2E6; border-top: 4px solid #C59B27; border-radius: 6px; padding: 24px; background: #FFFFFF;">'
        f'<div style="color: #0B2545; font-weight: 700; font-size: 16px; margin-bottom: 8px;">UA ASSUMPTIONFIND</div>'
        f'<p style="color: #374151; font-size: 14px; margin: 0 0 16px;">'
        f'Use the 6-digit verification code below to reset your password for <strong>{user.email}</strong>:</p>'
        f'<div style="background: #F4F6F9; border: 1px solid #DEE2E6; border-radius: 6px; padding: 16px; '
        f'text-align: center; font-size: 32px; font-weight: 700; letter-spacing: 0.35em; color: #0B2545; margin-bottom: 16px;">'
        f'{code}</div>'
        f'<p style="color: #6C757D; font-size: 13px; margin: 0 0 8px;">'
        f'This code is valid for <strong>{PasswordResetOTP.EXPIRY_MINUTES} minutes</strong> and can only be used once.</p>'
        f'<p style="color: #6C757D; font-size: 12px; margin: 0;">'
        f'If you did not request a password reset, you can safely ignore this message.</p>'
        f'</div>'
    )

    try:
        send_mail(
            subject=subject,
            message=plain_message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            html_message=html_message,
            fail_silently=False,
        )
    except Exception:
        logger.exception('Failed to send password reset OTP email to %s', user.email)

    return otp


def forgot_password_request(request):
    if request.user.is_authenticated:
        return redirect('dashboard')

    if request.method == 'POST':
        form = ForgotPasswordRequestForm(request.POST)
        if form.is_valid():
            email = form.cleaned_data['email']
            request.session['reset_email'] = email
            request.session.pop('reset_verified_user_id', None)
            request.session.pop('reset_verified_otp_id', None)
            request.session['reset_last_sent_ts'] = int(timezone.now().timestamp())

            user = (
                User.objects.filter(email__iexact=email, is_active=True)
                .order_by('-is_superuser', '-is_staff', 'id')
                .first()
            )
            if user is not None:
                _issue_and_send_otp(user)

            messages.success(
                request,
                'If an account exists for that @ua.edu.ph email, a 6-digit verification code has been sent (valid for 10 minutes).',
            )
            return redirect('forgot_password_verify')
        messages.error(request, 'Only official @ua.edu.ph email addresses are allowed.')
    else:
        initial = {}
        if request.session.get('reset_email'):
            initial['email'] = request.session['reset_email']
        form = ForgotPasswordRequestForm(initial=initial)

    return render(request, 'portal/forgot_password.html', {'form': form})


def forgot_password_verify(request):
    if request.user.is_authenticated:
        return redirect('dashboard')

    reset_email = (request.session.get('reset_email') or '').strip().lower()
    if not reset_email or not is_allowed_ua_email(reset_email):
        messages.warning(request, 'Please enter your @ua.edu.ph email address to request a verification code.')
        return redirect('forgot_password')

    now_ts = int(timezone.now().timestamp())
    last_sent_ts = int(request.session.get('reset_last_sent_ts') or 0)
    cooldown_remaining = max(0, PasswordResetOTP.RESEND_COOLDOWN_SECONDS - (now_ts - last_sent_ts))

    if request.method == 'POST':
        if request.POST.get('action') == 'resend':
            if cooldown_remaining > 0:
                messages.warning(
                    request,
                    f'Please wait {cooldown_remaining} seconds before requesting a new code.',
                )
                return redirect('forgot_password_verify')

            request.session['reset_last_sent_ts'] = now_ts
            user = (
                User.objects.filter(email__iexact=reset_email, is_active=True)
                .order_by('-is_superuser', '-is_staff', 'id')
                .first()
            )
            if user is not None:
                _issue_and_send_otp(user)

            messages.success(
                request,
                'If an account exists for that @ua.edu.ph email, a new 6-digit verification code has been sent.',
            )
            return redirect('forgot_password_verify')

        form = ForgotPasswordVerifyForm(request.POST)
        if form.is_valid():
            submitted_code = form.cleaned_data['code']
            user = (
                User.objects.filter(email__iexact=reset_email, is_active=True)
                .order_by('-is_superuser', '-is_staff', 'id')
                .first()
            )
            otp = (
                PasswordResetOTP.objects.filter(user=user, is_used=False)
                .order_by('-created_at')
                .first()
                if user is not None
                else None
            )

            if user is None or otp is None:
                messages.error(
                    request,
                    'Invalid or expired verification code. Please try again or request a new code.',
                )
            elif otp.is_expired or otp.attempts >= PasswordResetOTP.MAX_ATTEMPTS:
                otp.is_used = True
                otp.save(update_fields=['is_used'])
                messages.error(
                    request,
                    'This verification code has expired or reached maximum attempts. Please request a new code.',
                )
            elif not secrets.compare_digest(otp.code, submitted_code):
                otp.attempts += 1
                if otp.attempts >= PasswordResetOTP.MAX_ATTEMPTS:
                    otp.is_used = True
                    otp.save(update_fields=['attempts', 'is_used'])
                    messages.error(
                        request,
                        'Too many failed attempts. This verification code has been invalidated—please request a new code.',
                    )
                else:
                    otp.save(update_fields=['attempts'])
                    remaining = PasswordResetOTP.MAX_ATTEMPTS - otp.attempts
                    messages.error(
                        request,
                        f'Incorrect verification code. You have {remaining} attempt{"s" if remaining != 1 else ""} remaining.',
                    )
            else:
                request.session['reset_verified_user_id'] = user.pk
                request.session['reset_verified_otp_id'] = otp.pk
                messages.success(request, 'Verification code confirmed. Please set your new password.')
                return redirect('forgot_password_reset')
        else:
            messages.error(request, 'Please enter a valid 6-digit numeric verification code.')
    else:
        form = ForgotPasswordVerifyForm()

    return render(
        request,
        'portal/forgot_password_verify.html',
        {
            'form': form,
            'reset_email': reset_email,
            'cooldown_remaining': cooldown_remaining,
        },
    )


def forgot_password_reset(request):
    if request.user.is_authenticated:
        return redirect('dashboard')

    verified_user_id = request.session.get('reset_verified_user_id')
    verified_otp_id = request.session.get('reset_verified_otp_id')
    if not verified_user_id or not verified_otp_id:
        messages.warning(request, 'Please verify your 6-digit email code before resetting your password.')
        return redirect('forgot_password')

    user = User.objects.filter(pk=verified_user_id, is_active=True).first()
    otp = PasswordResetOTP.objects.filter(pk=verified_otp_id, user=user).first() if user else None

    if user is None or otp is None or not otp.is_valid:
        _clear_password_reset_session(request)
        messages.error(
            request,
            'Your password reset verification session has expired. Please request a new code.',
        )
        return redirect('forgot_password')

    if request.method == 'POST':
        form = ForgotPasswordResetForm(request.POST, user=user)
        if form.is_valid():
            user.set_password(form.cleaned_data['new_password1'])
            user.save(update_fields=['password'])

            otp.is_used = True
            otp.save(update_fields=['is_used'])
            PasswordResetOTP.objects.filter(user=user, is_used=False).update(is_used=True)
            _clear_password_reset_session(request)

            messages.success(
                request,
                'Your password has been reset successfully. You may now sign in with your new password.',
            )
            return redirect('login')
        messages.error(request, 'Please correct the password errors below.')
    else:
        form = ForgotPasswordResetForm(user=user)

    return render(
        request,
        'portal/forgot_password_reset.html',
        {
            'form': form,
            'reset_email': user.email,
        },
    )


@login_required
def dashboard(request):
    recent_items = (
        LostFoundItem.objects.select_related('category', 'reported_by')
        .prefetch_related('comments__author')[:8]
    )
    context = {
        'total_items': LostFoundItem.objects.count(),
        'unclaimed_items': LostFoundItem.objects.filter(
            status=LostFoundItem.STATUS_UNCLAIMED
        ).count(),
        'pending_claims': ClaimRequest.objects.filter(
            status=ClaimRequest.STATUS_PENDING
        ).count(),
        'returned_items': LostFoundItem.objects.filter(
            status=LostFoundItem.STATUS_RETURNED
        ).count(),
        'recent_items': recent_items,
        'comment_form': ItemCommentForm(),
    }
    return render(request, 'portal/dashboard.html', context)


@login_required
@staff_required
def admin_dashboard(request):
    # 1. Top KPI Summary Cards
    total_lost_items = LostFoundItem.objects.filter(
        report_type=LostFoundItem.REPORT_TYPE_LOST
    ).count()
    total_found_items = LostFoundItem.objects.filter(
        report_type=LostFoundItem.REPORT_TYPE_FOUND
    ).count()
    pending_items_qs = (
        LostFoundItem.objects.select_related('category', 'reported_by')
        .filter(verification_status=LostFoundItem.VERIFICATION_PENDING)
        .exclude(status=LostFoundItem.STATUS_RETURNED)
    )
    pending_claims_qs = ClaimRequest.objects.select_related(
        'item', 'item__category', 'item__reported_by', 'claimant'
    ).filter(status=ClaimRequest.STATUS_PENDING)

    pending_item_reports_count = pending_items_qs.count()
    pending_claims_count = pending_claims_qs.count()
    pending_total_count = pending_item_reports_count + pending_claims_count
    resolved_items_count = LostFoundItem.objects.filter(
        status=LostFoundItem.STATUS_RETURNED
    ).count()

    # 2. Searchable & Filterable Master Table
    master_items = LostFoundItem.objects.select_related('category', 'reported_by').all()
    master_q = (request.GET.get('q') or '').strip()
    master_status = (request.GET.get('status') or '').strip()
    master_category = (request.GET.get('category') or '').strip()
    master_verification = (request.GET.get('verification') or '').strip()

    if master_q:
        master_items = master_items.filter(
            Q(title__icontains=master_q)
            | Q(tracking_code__icontains=master_q)
            | Q(location__icontains=master_q)
            | Q(reported_by__username__icontains=master_q)
            | Q(description__icontains=master_q)
        )
    if master_status:
        master_items = master_items.filter(status=master_status)
    if master_category and master_category.isdigit():
        master_items = master_items.filter(category_id=int(master_category))
    if master_verification:
        master_items = master_items.filter(verification_status=master_verification)

    # 3. User & Role Management, Recent Comments Moderation + Recent Audit Log
    users_list = User.objects.order_by('-is_superuser', '-is_staff', 'username')
    recent_comments = ItemComment.objects.select_related('item', 'author').order_by('-created_at')[:30]
    audit_logs = AdminAuditLog.objects.select_related('actor')[:25]

    active_tab = request.GET.get('tab', 'items')
    if active_tab not in ('items', 'claims'):
        active_tab = 'items'

    context = {
        'total_lost_items': total_lost_items,
        'total_found_items': total_found_items,
        'pending_item_reports_count': pending_item_reports_count,
        'pending_claims_count': pending_claims_count,
        'pending_total_count': pending_total_count,
        'resolved_items_count': resolved_items_count,
        'pending_items': pending_items_qs,
        'pending_claims': pending_claims_qs,
        'master_items': master_items,
        'categories': Category.objects.all(),
        'status_choices': LostFoundItem.STATUS_CHOICES,
        'verification_choices': LostFoundItem.VERIFICATION_STATUS_CHOICES,
        'master_q': master_q,
        'master_status': master_status,
        'master_category': master_category,
        'master_verification': master_verification,
        'has_master_filters': any(
            [master_q, master_status, master_category, master_verification]
        ),
        'users_list': users_list,
        'recent_comments': recent_comments,
        'audit_logs': audit_logs,
        'active_tab': active_tab,
    }
    return render(request, 'portal/admin_dashboard.html', context)


@login_required
@staff_required
@require_POST
def admin_item_action(request, pk):
    item = get_object_or_404(LostFoundItem, pk=pk)
    action = (request.POST.get('action') or '').strip().lower()
    remarks = (request.POST.get('remarks') or '').strip()

    if action == 'verify':
        item.verification_status = LostFoundItem.VERIFICATION_VERIFIED
        if remarks:
            item.admin_remarks = remarks
        item.save(update_fields=['verification_status', 'admin_remarks', 'updated_at'])
        AdminAuditLog.objects.create(
            actor=request.user,
            action=AdminAuditLog.ACTION_ITEM_VERIFIED,
            target_type='LostFoundItem',
            target_label=f'{item.tracking_code} - {item.title}',
            remarks=remarks or 'Item report verified by admin.',
        )
        messages.success(
            request,
            f'Item {item.tracking_code} ("{item.title}") has been verified.',
        )
    elif action == 'reject':
        item.verification_status = LostFoundItem.VERIFICATION_REJECTED
        item.admin_remarks = remarks or 'Rejected by administrator during verification review.'
        item.save(update_fields=['verification_status', 'admin_remarks', 'updated_at'])
        AdminAuditLog.objects.create(
            actor=request.user,
            action=AdminAuditLog.ACTION_ITEM_REJECTED,
            target_type='LostFoundItem',
            target_label=f'{item.tracking_code} - {item.title}',
            remarks=item.admin_remarks,
        )
        messages.warning(
            request,
            f'Item {item.tracking_code} ("{item.title}") has been rejected.',
        )
    elif action == 'release':
        item.status = LostFoundItem.STATUS_RETURNED
        item.verification_status = LostFoundItem.VERIFICATION_VERIFIED
        if remarks:
            item.admin_remarks = remarks
        item.save(update_fields=['status', 'verification_status', 'admin_remarks', 'updated_at'])
        AdminAuditLog.objects.create(
            actor=request.user,
            action=AdminAuditLog.ACTION_ITEM_RELEASED,
            target_type='LostFoundItem',
            target_label=f'{item.tracking_code} - {item.title}',
            remarks=remarks or 'Marked as claimed/released to owner.',
        )
        messages.success(
            request,
            f'Item {item.tracking_code} ("{item.title}") marked as Claimed / Released.',
        )
    else:
        messages.error(request, 'Invalid admin item action.')

    return redirect(f"{reverse('admin_dashboard')}?tab=items")


@login_required
@staff_required
@require_POST
def admin_claim_action(request, pk):
    claim = get_object_or_404(
        ClaimRequest.objects.select_related('item', 'claimant'),
        pk=pk,
    )
    item = claim.item
    action = (request.POST.get('action') or '').strip().lower()
    remarks = (request.POST.get('remarks') or '').strip()

    if action == 'approve':
        claim.status = ClaimRequest.STATUS_APPROVED
        claim.admin_remarks = remarks or 'Ownership verified and approved for pickup.'
        claim.save(update_fields=['status', 'admin_remarks'])

        item.status = LostFoundItem.STATUS_RETURNED
        item.verification_status = LostFoundItem.VERIFICATION_VERIFIED
        item.save(update_fields=['status', 'verification_status', 'updated_at'])

        AdminAuditLog.objects.create(
            actor=request.user,
            action=AdminAuditLog.ACTION_CLAIM_APPROVED,
            target_type='ClaimRequest',
            target_label=f'{claim.claim_code} ({item.tracking_code} -> {claim.claimant.username})',
            remarks=claim.admin_remarks,
        )
        messages.success(
            request,
            f'Claim {claim.claim_code} approved. Item {item.tracking_code} marked as Claimed / Released.',
        )
    elif action == 'reject':
        claim.status = ClaimRequest.STATUS_REJECTED
        claim.admin_remarks = remarks or 'Insufficient proof of ownership.'
        claim.save(update_fields=['status', 'admin_remarks'])

        has_active_claims = item.claims.filter(
            status__in=[ClaimRequest.STATUS_PENDING, ClaimRequest.STATUS_APPROVED]
        ).exists()
        if not has_active_claims and item.status == LostFoundItem.STATUS_PENDING:
            item.status = LostFoundItem.STATUS_UNCLAIMED
            item.save(update_fields=['status', 'updated_at'])

        AdminAuditLog.objects.create(
            actor=request.user,
            action=AdminAuditLog.ACTION_CLAIM_REJECTED,
            target_type='ClaimRequest',
            target_label=f'{claim.claim_code} ({item.tracking_code} -> {claim.claimant.username})',
            remarks=claim.admin_remarks,
        )
        messages.info(request, f'Claim {claim.claim_code} has been rejected.')
    else:
        messages.error(request, 'Invalid admin claim action.')

    return redirect(f"{reverse('admin_dashboard')}?tab=claims")


@login_required
@staff_required
@require_POST
def admin_user_role_update(request, pk):
    target_user = get_object_or_404(User, pk=pk)
    role = (request.POST.get('role') or '').strip().lower()

    if role not in ('student', 'staff', 'superuser'):
        messages.error(request, 'Invalid role selection.')
        return redirect(f"{reverse('admin_dashboard')}#user-role-management")

    if target_user.pk == request.user.pk and role == 'student':
        messages.warning(request, 'You cannot remove your own admin/staff privileges.')
        return redirect(f"{reverse('admin_dashboard')}#user-role-management")

    if role == 'superuser' and not request.user.is_superuser:
        messages.warning(request, 'Only a superuser can grant superuser privileges.')
        return redirect(f"{reverse('admin_dashboard')}#user-role-management")

    if target_user.is_superuser and not request.user.is_superuser:
        messages.warning(request, 'Only a superuser can modify another superuser account.')
        return redirect(f"{reverse('admin_dashboard')}#user-role-management")

    old_role = (
        'Superuser'
        if target_user.is_superuser
        else ('Staff Admin' if target_user.is_staff else 'Student')
    )

    if role == 'student':
        target_user.is_staff = False
        target_user.is_superuser = False
        new_role = 'Student'
    elif role == 'staff':
        target_user.is_staff = True
        target_user.is_superuser = False
        new_role = 'Staff Admin'
    else:
        target_user.is_staff = True
        target_user.is_superuser = True
        new_role = 'Superuser'

    target_user.save(update_fields=['is_staff', 'is_superuser'])

    AdminAuditLog.objects.create(
        actor=request.user,
        action=AdminAuditLog.ACTION_USER_ROLE_UPDATED,
        target_type='User',
        target_label=target_user.username,
        remarks=f'Role changed from {old_role} to {new_role}.',
    )
    messages.success(
        request,
        f'Updated role for "{target_user.username}" to {new_role}.',
    )
    return redirect(f"{reverse('admin_dashboard')}#user-role-management")


@login_required
def item_list(request):
    items = LostFoundItem.objects.select_related('category', 'reported_by').all()

    query = (request.GET.get('q') or '').strip()
    selected_category = request.GET.get('category', '').strip()
    selected_report_type = request.GET.get('report_type', '').strip()
    selected_status = request.GET.get('status', '').strip()

    if query:
        items = items.filter(
            Q(title__icontains=query)
            | Q(tracking_code__icontains=query)
            | Q(location__icontains=query)
            | Q(description__icontains=query)
        )
    if selected_category:
        items = items.filter(category_id=selected_category)
    if selected_report_type:
        items = items.filter(report_type=selected_report_type)
    if selected_status:
        items = items.filter(status=selected_status)

    context = {
        'items': items,
        'categories': Category.objects.all(),
        'report_type_choices': LostFoundItem.REPORT_TYPE_CHOICES,
        'status_choices': LostFoundItem.STATUS_CHOICES,
        'query': query,
        'selected_category': selected_category,
        'selected_report_type': selected_report_type,
        'selected_status': selected_status,
        'has_filters': any([query, selected_category, selected_report_type, selected_status]),
    }
    return render(request, 'portal/item_list.html', context)


@login_required
def item_create(request):
    is_admin = request.user.is_staff or request.user.is_superuser
    if request.method == 'POST':
        form = LostFoundItemForm(request.POST, request.FILES, user=request.user)
        if form.is_valid():
            item = form.save(commit=False)
            item.reported_by = request.user
            if not is_admin:
                item.status = LostFoundItem.STATUS_UNCLAIMED
                item.verification_status = LostFoundItem.VERIFICATION_PENDING
            item.save()
            messages.success(
                request,
                f'Item "{item.title}" ({item.tracking_code}) has been reported successfully.',
            )
            return redirect('item_detail', pk=item.pk)
        messages.error(request, 'Please correct the errors below before submitting.')
    else:
        form = LostFoundItemForm(user=request.user)

    return render(
        request,
        'portal/item_form.html',
        {
            'form': form,
            'is_edit': False,
        },
    )


@login_required
def item_detail(request, pk):
    item = get_object_or_404(
        LostFoundItem.objects.select_related('category', 'reported_by').prefetch_related(
            'comments__author'
        ),
        pk=pk,
    )
    can_manage = request.user.is_staff or request.user.is_superuser

    if request.method == 'POST':
        if item.status == LostFoundItem.STATUS_RETURNED:
            messages.warning(
                request,
                'This item has already been returned and is closed for new claims.',
            )
            return redirect('item_detail', pk=item.pk)

        if item.claims.filter(
            claimant=request.user,
            status=ClaimRequest.STATUS_PENDING,
        ).exists():
            messages.warning(
                request,
                'You already have a pending claim request for this item.',
            )
            return redirect('item_detail', pk=item.pk)

        claim_form = ClaimRequestForm(request.POST)
        if claim_form.is_valid():
            claim = claim_form.save(commit=False)
            claim.item = item
            claim.claimant = request.user
            claim.save()
            if item.status == LostFoundItem.STATUS_UNCLAIMED:
                item.status = LostFoundItem.STATUS_PENDING
                item.save(update_fields=['status', 'updated_at'])
            messages.success(
                request,
                f'Claim request {claim.claim_code} submitted and is now pending review.',
            )
            return redirect('item_detail', pk=item.pk)
        messages.error(request, 'Please provide valid ownership proof details.')
    else:
        claim_form = ClaimRequestForm()

    if can_manage:
        claims = item.claims.select_related('claimant').all()
        approved_claim = claims.filter(status=ClaimRequest.STATUS_APPROVED).first()
    else:
        claims = item.claims.filter(claimant=request.user).select_related('claimant')
        approved_claim = claims.filter(status=ClaimRequest.STATUS_APPROVED).first()

    has_pending_claim = item.claims.filter(
        claimant=request.user,
        status=ClaimRequest.STATUS_PENDING,
    ).exists()

    item_qr_payload = (
        f'{item.tracking_code} | {item.title} | {item.location} | '
        f'{request.build_absolute_uri(request.path)}'
    )

    context = {
        'item': item,
        'can_manage': can_manage,
        'claims': claims,
        'approved_claim': approved_claim,
        'claim_form': claim_form,
        'comments': item.comments.all(),
        'comment_form': ItemCommentForm(),
        'has_pending_claim': has_pending_claim,
        'item_qr_payload': item_qr_payload,
    }
    return render(request, 'portal/item_detail.html', context)


@login_required
@require_POST
def item_comment_create(request, pk):
    item = get_object_or_404(LostFoundItem, pk=pk)
    form = ItemCommentForm(request.POST)
    if form.is_valid():
        comment = form.save(commit=False)
        comment.item = item
        comment.author = request.user
        comment.save()
        messages.success(
            request,
            f'Your comment on {item.tracking_code} has been posted.',
        )
    else:
        messages.error(request, 'Comment must be at least 3 characters long.')

    next_url = request.POST.get('next', '').strip()
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(next_url)
    return redirect(f"{reverse('item_detail', args=[item.pk])}#item-comments")


@login_required
@staff_required
@require_POST
def item_comment_delete(request, pk):
    comment = get_object_or_404(
        ItemComment.objects.select_related('item', 'author'),
        pk=pk,
    )
    item = comment.item
    author_label = comment.author.email or comment.author.username
    snippet = comment.message[:120]
    comment.delete()

    AdminAuditLog.objects.create(
        actor=request.user,
        action=AdminAuditLog.ACTION_COMMENT_DELETED,
        target_type='ItemComment',
        target_label=f'{item.tracking_code} (by {author_label})',
        remarks=f'Removed comment: "{snippet}"',
    )
    messages.success(request, f'Comment by {author_label} has been removed.')

    next_url = request.POST.get('next', '').strip()
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(next_url)
    return redirect(f"{reverse('item_detail', args=[item.pk])}#item-comments")


@login_required
@staff_required
def item_update(request, pk):
    item = get_object_or_404(LostFoundItem, pk=pk)

    if request.method == 'POST':
        form = LostFoundItemForm(request.POST, request.FILES, instance=item, user=request.user)
        if form.is_valid():
            updated_item = form.save()
            messages.success(
                request,
                f'Item "{updated_item.title}" ({updated_item.tracking_code}) has been updated.',
            )
            return redirect('item_detail', pk=updated_item.pk)
        messages.error(request, 'Please correct the errors below before saving changes.')
    else:
        form = LostFoundItemForm(instance=item, user=request.user)

    return render(
        request,
        'portal/item_form.html',
        {
            'form': form,
            'item': item,
            'is_edit': True,
        },
    )


@login_required
@staff_required
def item_delete(request, pk):
    item = get_object_or_404(
        LostFoundItem.objects.select_related('category', 'reported_by'),
        pk=pk,
    )

    if request.method == 'POST':
        tracking_code = item.tracking_code
        title = item.title
        item.delete()
        messages.success(
            request,
            f'Item "{title}" ({tracking_code}) has been permanently deleted.',
        )
        return redirect('item_list')

    return render(request, 'portal/item_confirm_delete.html', {'item': item})


@login_required
@staff_required
@require_POST
def claim_update_status(request, pk):
    claim = get_object_or_404(
        ClaimRequest.objects.select_related('item', 'claimant'),
        pk=pk,
    )
    item = claim.item

    new_status = (request.POST.get('status') or request.POST.get('action') or '').upper()
    remarks = (request.POST.get('remarks') or '').strip()

    if new_status == ClaimRequest.STATUS_APPROVED:
        claim.status = ClaimRequest.STATUS_APPROVED
        if remarks:
            claim.admin_remarks = remarks
        claim.save(update_fields=['status', 'admin_remarks'])
        item.status = LostFoundItem.STATUS_RETURNED
        item.verification_status = LostFoundItem.VERIFICATION_VERIFIED
        item.save(update_fields=['status', 'verification_status', 'updated_at'])
        AdminAuditLog.objects.create(
            actor=request.user,
            action=AdminAuditLog.ACTION_CLAIM_APPROVED,
            target_type='ClaimRequest',
            target_label=f'{claim.claim_code} ({item.tracking_code} -> {claim.claimant.email or claim.claimant.username})',
            remarks=remarks or 'Approved via item detail view.',
        )
        messages.success(
            request,
            f'Claim {claim.claim_code} approved for pickup. Item {item.tracking_code} is now marked as Returned.',
        )
    elif new_status == ClaimRequest.STATUS_REJECTED:
        claim.status = ClaimRequest.STATUS_REJECTED
        if remarks:
            claim.admin_remarks = remarks
        claim.save(update_fields=['status', 'admin_remarks'])
        has_active_claims = item.claims.filter(
            status__in=[ClaimRequest.STATUS_PENDING, ClaimRequest.STATUS_APPROVED]
        ).exists()
        if not has_active_claims and item.status == LostFoundItem.STATUS_PENDING:
            item.status = LostFoundItem.STATUS_UNCLAIMED
            item.save(update_fields=['status', 'updated_at'])
        AdminAuditLog.objects.create(
            actor=request.user,
            action=AdminAuditLog.ACTION_CLAIM_REJECTED,
            target_type='ClaimRequest',
            target_label=f'{claim.claim_code} ({item.tracking_code} -> {claim.claimant.email or claim.claimant.username})',
            remarks=remarks or 'Rejected via item detail view.',
        )
        messages.info(request, f'Claim {claim.claim_code} has been rejected.')
    else:
        messages.error(request, 'Invalid claim status action.')

    return redirect('item_detail', pk=item.pk)
