import base64
import binascii
import json

from django.contrib.auth import authenticate
from django.db.models import Q
from django.http import JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.csrf import csrf_exempt

from .models import Category, LostFoundItem


def _authenticate_request(request):
    """Return authenticated User from session or HTTP Basic Auth, or None."""
    if request.user.is_authenticated:
        return request.user

    auth_header = request.META.get('HTTP_AUTHORIZATION', '')
    if not auth_header.startswith('Basic '):
        return None

    encoded_credentials = auth_header.split(' ', 1)[1].strip()
    try:
        decoded = base64.b64decode(encoded_credentials).decode('utf-8')
        username, password = decoded.split(':', 1)
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return None

    user = authenticate(request, username=username, password=password)
    if user is not None and user.is_active:
        return user
    return None


def _parse_json_body(request):
    """Parse JSON request body; returns (data_dict, error_response)."""
    if not request.body:
        return None, JsonResponse({'error': 'Request body cannot be empty.'}, status=400)
    try:
        data = json.loads(request.body.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None, JsonResponse({'error': 'Invalid JSON payload.'}, status=400)
    if not isinstance(data, dict):
        return None, JsonResponse({'error': 'JSON body must be an object.'}, status=400)
    return data, None


def _serialize_item(item, user=None):
    return {
        'id': item.pk,
        'tracking_code': item.tracking_code,
        'title': item.title,
        'category_id': item.category_id,
        'category_name': item.category.name,
        'report_type': item.report_type,
        'report_type_display': item.get_report_type_display(),
        'status': item.status,
        'status_display': item.get_status_display(),
        'location': item.location,
        'date_reported': item.date_reported.isoformat(),
        'description': item.description,
        'verification_hint': item.verification_hint,
        'verification_status': item.verification_status,
        'image_url': item.get_evidence_url(),
        'reported_by': item.reported_by.email or item.reported_by.username,
        'reported_by_id': item.reported_by_id,
        'can_manage': bool(user and (user.is_staff or user.is_superuser)),
        'detail_url': reverse('item_detail', args=[item.pk]),
        'edit_url': reverse('item_update', args=[item.pk]),
        'delete_url': reverse('item_delete', args=[item.pk]),
        'created_at': item.created_at.isoformat(),
        'updated_at': item.updated_at.isoformat(),
    }


@csrf_exempt
def api_items(request):
    user = _authenticate_request(request)

    if request.method == 'GET':
        items = LostFoundItem.objects.select_related('category', 'reported_by').all()

        query = (request.GET.get('q') or '').strip()
        status_filter = (request.GET.get('status') or '').strip()
        category_filter = (request.GET.get('category') or '').strip()
        report_type_filter = (request.GET.get('report_type') or '').strip()

        if query:
            items = items.filter(
                Q(title__icontains=query)
                | Q(location__icontains=query)
                | Q(tracking_code__icontains=query)
                | Q(description__icontains=query)
            )
        if status_filter:
            items = items.filter(status=status_filter)
        if category_filter:
            if category_filter.isdigit():
                items = items.filter(category_id=int(category_filter))
            else:
                items = items.none()
        if report_type_filter:
            items = items.filter(report_type=report_type_filter)

        serialized = [_serialize_item(item, user) for item in items]
        return JsonResponse({'count': len(serialized), 'items': serialized}, status=200)

    if request.method == 'POST':
        if user is None:
            return JsonResponse(
                {'error': 'Authentication credentials were not provided or are invalid.'},
                status=401,
            )

        data, error_response = _parse_json_body(request)
        if error_response is not None:
            return error_response

        required_fields = [
            'title',
            'category_id',
            'report_type',
            'location',
            'date_reported',
            'description',
        ]
        errors = {}
        for field in required_fields:
            value = data.get(field)
            if value is None or (isinstance(value, str) and not value.strip()):
                errors[field] = 'This field is required.'

        category = None
        if 'category_id' not in errors:
            try:
                category = Category.objects.get(pk=int(data['category_id']))
            except (ValueError, TypeError, Category.DoesNotExist):
                errors['category_id'] = 'Invalid category_id.'

        valid_report_types = {choice[0] for choice in LostFoundItem.REPORT_TYPE_CHOICES}
        report_type = str(data.get('report_type', '')).strip().upper()
        if 'report_type' not in errors and report_type not in valid_report_types:
            errors['report_type'] = f"Must be one of: {', '.join(sorted(valid_report_types))}."

        valid_statuses = {choice[0] for choice in LostFoundItem.STATUS_CHOICES}
        is_admin = user.is_staff or user.is_superuser
        if is_admin:
            status_value = str(
                data.get('status') or LostFoundItem.STATUS_UNCLAIMED
            ).strip().upper()
            if status_value not in valid_statuses:
                errors['status'] = f"Must be one of: {', '.join(sorted(valid_statuses))}."
        else:
            status_value = LostFoundItem.STATUS_UNCLAIMED

        parsed_date = None
        if 'date_reported' not in errors:
            parsed_date = parse_date(str(data.get('date_reported', '')).strip())
            if parsed_date is None:
                errors['date_reported'] = 'Invalid date format. Use YYYY-MM-DD.'
            elif parsed_date > timezone.localdate():
                errors['date_reported'] = 'Date reported cannot be in the future.'

        if errors:
            return JsonResponse({'error': 'Validation failed.', 'errors': errors}, status=400)

        verification_hint = str(
            data.get('verification_hint') or 'Provide distinguishing details to confirm ownership.'
        ).strip()

        item = LostFoundItem.objects.create(
            title=str(data['title']).strip(),
            category=category,
            report_type=report_type,
            status=status_value,
            location=str(data['location']).strip(),
            date_reported=parsed_date,
            description=str(data['description']).strip(),
            verification_hint=verification_hint,
            reported_by=user,
        )
        return JsonResponse(_serialize_item(item, user), status=201)

    return JsonResponse({'error': 'Method not allowed.'}, status=405)


@csrf_exempt
def api_item_detail(request, pk):
    user = _authenticate_request(request)
    item = (
        LostFoundItem.objects.select_related('category', 'reported_by')
        .filter(pk=pk)
        .first()
    )
    if item is None:
        return JsonResponse({'error': 'Item not found.'}, status=404)

    if request.method == 'GET':
        return JsonResponse(_serialize_item(item, user), status=200)

    if request.method in ('PATCH', 'POST'):
        if user is None:
            return JsonResponse(
                {'error': 'Authentication credentials were not provided or are invalid.'},
                status=401,
            )

        if not (user.is_staff or user.is_superuser):
            return JsonResponse(
                {'error': 'Admin privileges are required to update item status.'},
                status=403,
            )

        data, error_response = _parse_json_body(request)
        if error_response is not None:
            return error_response

        valid_statuses = {choice[0] for choice in LostFoundItem.STATUS_CHOICES}
        valid_report_types = {choice[0] for choice in LostFoundItem.REPORT_TYPE_CHOICES}
        errors = {}
        updated = False

        if 'status' in data:
            new_status = str(data.get('status') or '').strip().upper()
            if new_status not in valid_statuses:
                errors['status'] = f"Must be one of: {', '.join(sorted(valid_statuses))}."
            else:
                item.status = new_status
                updated = True

        if 'title' in data:
            title = str(data.get('title') or '').strip()
            if not title:
                errors['title'] = 'Title cannot be blank.'
            else:
                item.title = title
                updated = True

        if 'location' in data:
            location = str(data.get('location') or '').strip()
            if not location:
                errors['location'] = 'Location cannot be blank.'
            else:
                item.location = location
                updated = True

        if 'description' in data:
            description = str(data.get('description') or '').strip()
            if not description:
                errors['description'] = 'Description cannot be blank.'
            else:
                item.description = description
                updated = True

        if 'report_type' in data:
            new_type = str(data.get('report_type') or '').strip().upper()
            if new_type not in valid_report_types:
                errors['report_type'] = f"Must be one of: {', '.join(sorted(valid_report_types))}."
            else:
                item.report_type = new_type
                updated = True

        if errors:
            return JsonResponse({'error': 'Validation failed.', 'errors': errors}, status=400)

        if not updated:
            return JsonResponse(
                {'error': 'No valid updatable fields provided (e.g., status).'},
                status=400,
            )

        item.save()
        return JsonResponse(_serialize_item(item, user), status=200)

    if request.method == 'DELETE':
        if user is None:
            return JsonResponse(
                {'error': 'Authentication credentials were not provided or are invalid.'},
                status=401,
            )

        if not (user.is_staff or user.is_superuser):
            return JsonResponse(
                {'error': 'Admin privileges are required to delete items.'},
                status=403,
            )

        item.delete()
        return JsonResponse({'message': 'Item deleted'}, status=200)

    return JsonResponse({'error': 'Method not allowed.'}, status=405)

