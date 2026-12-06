import base64
import json
from datetime import timedelta

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import (
    AdminAuditLog,
    Category,
    ClaimRequest,
    ItemComment,
    LostFoundItem,
    PasswordResetOTP,
)


class AuthenticationTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin@ua.edu.ph',
            password='Admin@2026',
            email='admin@ua.edu.ph',
            is_staff=True,
            is_superuser=True,
        )
        self.student = User.objects.create_user(
            username='student1',
            password='student123',
            email='student1@ua.edu.ph',
        )

    def test_login_page_renders_email_only_elements_and_styles(self):
        response = self.client.get(reverse('login'))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        for token in [
            'id="id_email"',
            'id="id_password"',
            'id="btn-login"',
            'admin@ua.edu.ph',
            'Admin@2026',
            'student1@ua.edu.ph',
            '@keyframes fadeUp',
            '.portal-card',
            'UA ASSUMPTIONFIND',
            'C-PEITEL2B',
        ]:
            self.assertIn(token, html)
        self.assertNotIn('id="id_username"', html)

    def test_register_page_renders_email_only_elements(self):
        response = self.client.get(reverse('register'))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        for token in ['id="id_email"', 'id="btn-register"', 'admin@ua.edu.ph', 'student1@ua.edu.ph']:
            self.assertIn(token, html)
        self.assertNotIn('id="id_username"', html)

    def test_login_rejects_non_ua_email_and_plain_username(self):
        expected_error = 'Only official @ua.edu.ph email addresses are allowed to sign in.'

        r_gmail = self.client.post(
            reverse('login'),
            {'email': 'student1@gmail.com', 'password': 'student123'},
        )
        self.assertEqual(r_gmail.status_code, 200)
        self.assertContains(r_gmail, expected_error)
        self.assertFalse(r_gmail.wsgi_request.user.is_authenticated)

        r_username = self.client.post(
            reverse('login'),
            {'email': 'student1', 'password': 'student123'},
        )
        self.assertEqual(r_username.status_code, 200)
        self.assertContains(r_username, expected_error)
        self.assertFalse(r_username.wsgi_request.user.is_authenticated)

    def test_invalid_login_shows_error_alert(self):
        response = self.client.post(
            reverse('login'),
            {'email': 'student1@ua.edu.ph', 'password': 'wrongpassword'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'alert-danger')

    def test_valid_email_login_case_insensitive_and_logout_flow(self):
        response = self.client.post(
            reverse('login'),
            {'email': 'STUDENT1@UA.EDU.PH', 'password': 'student123'},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="btn-logout"')
        self.assertContains(response, 'id="nav-create-item"')
        self.assertContains(response, 'student1@ua.edu.ph')
        self.assertContains(response, 'alert-success')

        logout_response = self.client.post(reverse('logout'), follow=True)
        self.assertEqual(logout_response.status_code, 200)
        self.assertRedirects(logout_response, reverse('login'))
        self.assertContains(logout_response, 'You have been signed out.')

    def test_admin_email_login_accesses_admin_dashboard(self):
        resp = self.client.post(
            reverse('login'),
            {'email': 'admin@ua.edu.ph', 'password': 'Admin@2026'},
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        admin_resp = self.client.get(reverse('admin_dashboard'))
        self.assertEqual(admin_resp.status_code, 200)

    def test_register_rejects_non_ua_email_and_accepts_ua_email(self):
        bad_resp = self.client.post(
            reverse('register'),
            {
                'email': 'outsider@gmail.com',
                'first_name': 'Out',
                'last_name': 'Sider',
                'password1': 'UaPortal2026!',
                'password2': 'UaPortal2026!',
            },
        )
        self.assertEqual(bad_resp.status_code, 200)
        self.assertContains(bad_resp, 'Only official @ua.edu.ph email addresses are allowed to register.')
        self.assertFalse(User.objects.filter(email='outsider@gmail.com').exists())

        ok_resp = self.client.post(
            reverse('register'),
            {
                'email': 'MSantos@UA.EDU.PH',
                'first_name': 'Maria',
                'last_name': 'Santos',
                'password1': 'UaPortal2026!',
                'password2': 'UaPortal2026!',
            },
            follow=True,
        )
        self.assertRedirects(ok_resp, reverse('login'))
        created_user = User.objects.get(email='msantos@ua.edu.ph')
        self.assertEqual(created_user.username, 'msantos@ua.edu.ph')
        self.assertContains(ok_resp, 'alert-success')

        # Confirm newly registered user can immediately sign in with email only
        login_resp = self.client.post(
            reverse('login'),
            {'email': 'msantos@ua.edu.ph', 'password': 'UaPortal2026!'},
            follow=True,
        )
        self.assertEqual(login_resp.status_code, 200)
        self.assertTrue(login_resp.wsgi_request.user.is_authenticated)


class PortalCrudAndClaimsTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin',
            password='admin123',
            is_staff=True,
            is_superuser=True,
        )
        self.owner = User.objects.create_user(
            username='student1',
            password='student123',
        )
        self.other_student = User.objects.create_user(
            username='student2',
            password='student123',
        )
        self.electronics = Category.objects.create(name='Electronics')
        self.wallets = Category.objects.create(name='Bags & Wallets')

        self.item = LostFoundItem.objects.create(
            title='White Wireless Earbuds',
            category=self.electronics,
            report_type=LostFoundItem.REPORT_TYPE_FOUND,
            status=LostFoundItem.STATUS_UNCLAIMED,
            location='UA Library',
            date_reported=timezone.localdate(),
            description='Found on the second floor reading table near the window.',
            verification_hint='Describe the sticker on the charging case.',
            reported_by=self.owner,
        )

    def test_protected_views_require_login(self):
        for url in [
            reverse('dashboard'),
            reverse('item_list'),
            reverse('item_create'),
            reverse('item_detail', args=[self.item.pk]),
            reverse('item_update', args=[self.item.pk]),
            reverse('item_delete', args=[self.item.pk]),
        ]:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn('/login/', response['Location'])

    def test_dashboard_kpi_counts(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['total_items'], 1)
        self.assertEqual(response.context['unclaimed_items'], 1)
        self.assertEqual(response.context['pending_claims'], 0)
        self.assertEqual(response.context['returned_items'], 0)
        self.assertContains(response, 'id="nav-create-item"')

    def test_item_list_search_and_filters(self):
        LostFoundItem.objects.create(
            title='Black Leather Wallet',
            category=self.wallets,
            report_type=LostFoundItem.REPORT_TYPE_LOST,
            status=LostFoundItem.STATUS_RETURNED,
            location='Main Canteen',
            date_reported=timezone.localdate(),
            description='Lost near the lunch counter at noon.',
            verification_hint='Name two cards inside the wallet.',
            reported_by=self.admin,
        )
        self.client.force_login(self.owner)

        r = self.client.get(reverse('item_list'), {'q': 'Wallet'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.context['items']), 1)
        self.assertContains(r, 'Black Leather Wallet')

        r = self.client.get(
            reverse('item_list'),
            {
                'category': self.electronics.pk,
                'report_type': 'FOUND',
                'status': 'UNCLAIMED',
            },
        )
        self.assertEqual(len(r.context['items']), 1)
        self.assertContains(r, 'White Wireless Earbuds')

    def test_item_create_and_validation(self):
        self.client.force_login(self.owner)
        get_resp = self.client.get(reverse('item_create'))
        self.assertEqual(get_resp.status_code, 200)
        self.assertContains(get_resp, 'id="btn-save-item"')

        # Future date rejected
        bad_resp = self.client.post(
            reverse('item_create'),
            {
                'title': 'Blue Tumbler',
                'category': self.wallets.pk,
                'report_type': 'FOUND',
                'status': 'UNCLAIMED',
                'location': 'Building A',
                'date_reported': (timezone.localdate() + timedelta(days=2)).isoformat(),
                'description': 'Found in Room A-204 after afternoon class.',
                'verification_hint': 'Sticker color near base',
            },
        )
        self.assertEqual(bad_resp.status_code, 200)
        self.assertContains(bad_resp, 'Date reported cannot be in the future.')

        # Valid create
        ok_resp = self.client.post(
            reverse('item_create'),
            {
                'title': 'Blue Insulated Tumbler',
                'category': self.wallets.pk,
                'report_type': 'FOUND',
                'status': 'UNCLAIMED',
                'location': 'Building A',
                'date_reported': timezone.localdate().isoformat(),
                'description': 'Found in Room A-204 after afternoon class.',
                'verification_hint': 'Sticker color near base',
            },
            follow=True,
        )
        new_item = LostFoundItem.objects.get(title='Blue Insulated Tumbler')
        self.assertEqual(new_item.reported_by, self.owner)
        self.assertTrue(new_item.tracking_code.startswith('UA-LF-'))
        self.assertRedirects(ok_resp, reverse('item_detail', args=[new_item.pk]))
        self.assertContains(ok_resp, 'id="item-qrcode"')
        self.assertContains(ok_resp, 'qrcode.min.js')

    def test_item_update_permissions_and_save(self):
        # Regular user (even original reporter) gets 403 Forbidden and sees no Edit/Delete buttons
        self.client.force_login(self.owner)
        detail = self.client.get(reverse('item_detail', args=[self.item.pk]))
        self.assertNotContains(detail, 'id="btn-edit-item"')
        self.assertNotContains(detail, 'id="btn-delete-item"')
        blocked = self.client.get(reverse('item_update', args=[self.item.pk]))
        self.assertEqual(blocked.status_code, 403)

        # Admin can see Edit/Delete buttons and update item
        self.client.force_login(self.admin)
        admin_detail = self.client.get(reverse('item_detail', args=[self.item.pk]))
        self.assertContains(admin_detail, 'id="btn-edit-item"')
        self.assertContains(admin_detail, 'id="btn-delete-item"')

        updated = self.client.post(
            reverse('item_update', args=[self.item.pk]),
            {
                'title': 'White Wireless Earbuds (Updated)',
                'category': self.electronics.pk,
                'report_type': 'FOUND',
                'status': 'UNCLAIMED',
                'location': 'UA Library 2F',
                'date_reported': timezone.localdate().isoformat(),
                'description': 'Found on the second floor reading table near the window.',
                'verification_hint': 'Describe the sticker on the charging case.',
            },
            follow=True,
        )
        self.assertRedirects(updated, reverse('item_detail', args=[self.item.pk]))
        self.item.refresh_from_db()
        self.assertEqual(self.item.title, 'White Wireless Earbuds (Updated)')
        self.assertEqual(self.item.location, 'UA Library 2F')

    def test_item_delete_permissions_and_confirmation(self):
        # Regular user (even original reporter) gets 403 Forbidden on delete
        self.client.force_login(self.owner)
        blocked = self.client.post(reverse('item_delete', args=[self.item.pk]))
        self.assertEqual(blocked.status_code, 403)
        self.assertTrue(LostFoundItem.objects.filter(pk=self.item.pk).exists())

        self.client.force_login(self.admin)
        confirm = self.client.get(reverse('item_delete', args=[self.item.pk]))
        self.assertEqual(confirm.status_code, 200)
        self.assertContains(confirm, 'id="btn-confirm-delete"')

        deleted = self.client.post(reverse('item_delete', args=[self.item.pk]), follow=True)
        self.assertRedirects(deleted, reverse('item_list'))
        self.assertFalse(LostFoundItem.objects.filter(pk=self.item.pk).exists())

    def test_claim_submission_and_approval_marks_item_returned(self):
        # Other student submits claim
        self.client.force_login(self.other_student)
        claim_resp = self.client.post(
            reverse('item_detail', args=[self.item.pk]),
            {'proof_description': 'It has a blue university crest sticker on the back of the case.'},
            follow=True,
        )
        self.assertRedirects(claim_resp, reverse('item_detail', args=[self.item.pk]))
        claim = ClaimRequest.objects.get(item=self.item, claimant=self.other_student)
        self.assertTrue(claim.claim_code.startswith('CLM-'))
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, LostFoundItem.STATUS_PENDING)

        # Non-admin claimant and non-admin reporter both get 403 Forbidden
        unauth = self.client.post(
            reverse('claim_update_status', args=[claim.pk]),
            {'status': 'APPROVED'},
        )
        self.assertEqual(unauth.status_code, 403)
        self.client.force_login(self.owner)
        unauth_owner = self.client.post(
            reverse('claim_update_status', args=[claim.pk]),
            {'status': 'APPROVED'},
        )
        self.assertEqual(unauth_owner.status_code, 403)
        claim.refresh_from_db()
        self.assertEqual(claim.status, ClaimRequest.STATUS_PENDING)

        # Staff approves -> parent item becomes RETURNED and Claim Pass QR renders
        self.client.force_login(self.admin)
        approve = self.client.post(
            reverse('claim_update_status', args=[claim.pk]),
            {'status': 'APPROVED'},
            follow=True,
        )
        self.assertRedirects(approve, reverse('item_detail', args=[self.item.pk]))
        claim.refresh_from_db()
        self.item.refresh_from_db()
        self.assertEqual(claim.status, ClaimRequest.STATUS_APPROVED)
        self.assertEqual(self.item.status, LostFoundItem.STATUS_RETURNED)
        self.assertContains(approve, 'id="claim-qrcode"')
        self.assertContains(approve, claim.claim_code)

    def test_claim_rejection_reverts_item_to_unclaimed(self):
        claim = ClaimRequest.objects.create(
            item=self.item,
            claimant=self.other_student,
            proof_description='I think this might be my white earbuds case.',
        )
        self.item.status = LostFoundItem.STATUS_PENDING
        self.item.save()

        self.client.force_login(self.admin)
        resp = self.client.post(
            reverse('claim_update_status', args=[claim.pk]),
            {'status': 'REJECTED'},
            follow=True,
        )
        self.assertRedirects(resp, reverse('item_detail', args=[self.item.pk]))
        claim.refresh_from_db()
        self.item.refresh_from_db()
        self.assertEqual(claim.status, ClaimRequest.STATUS_REJECTED)
        self.assertEqual(self.item.status, LostFoundItem.STATUS_UNCLAIMED)

    def test_regular_user_can_comment_and_only_admin_can_moderate(self):
        # Regular user sees no admin dropdown on dashboard or Mark Returned on item_list
        self.client.force_login(self.other_student)
        dash = self.client.get(reverse('dashboard'))
        self.assertNotContains(dash, 'Approve / Verify')
        self.assertNotContains(dash, 'Mark Claimed / Released')
        self.assertNotContains(dash, 'Edit Item')
        self.assertContains(dash, 'Post Comment')

        items_page = self.client.get(reverse('item_list'))
        self.assertNotContains(items_page, 'Mark Returned')

        # Regular user posts a comment
        post_resp = self.client.post(
            reverse('item_comment_create', args=[self.item.pk]),
            {'message': 'Is the case white with a tiny scratch on the lid?'},
            follow=True,
        )
        self.assertEqual(post_resp.status_code, 200)
        comment = ItemComment.objects.get(item=self.item, author=self.other_student)
        self.assertContains(post_resp, 'tiny scratch on the lid')

        # Regular user cannot delete comment -> 403
        del_unauth = self.client.post(reverse('item_comment_delete', args=[comment.pk]))
        self.assertEqual(del_unauth.status_code, 403)
        self.assertTrue(ItemComment.objects.filter(pk=comment.pk).exists())

        # Admin moderates/deletes comment -> succeeds & logs audit
        self.client.force_login(self.admin)
        del_admin = self.client.post(
            reverse('item_comment_delete', args=[comment.pk]),
            follow=True,
        )
        self.assertEqual(del_admin.status_code, 200)
        self.assertFalse(ItemComment.objects.filter(pk=comment.pk).exists())
        self.assertTrue(
            AdminAuditLog.objects.filter(action=AdminAuditLog.ACTION_COMMENT_DELETED).exists()
        )


class RestApiTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin',
            email='admin@ua.edu.ph',
            password='Admin@2026',
            is_staff=True,
            is_superuser=True,
        )
        self.owner = User.objects.create_user(
            username='student1',
            email='student1@ua.edu.ph',
            password='student123',
        )
        self.other = User.objects.create_user(
            username='student2',
            email='student2@ua.edu.ph',
            password='student123',
        )
        self.category = Category.objects.create(name='Electronics')
        self.item = LostFoundItem.objects.create(
            title='Silver Power Bank',
            category=self.category,
            report_type=LostFoundItem.REPORT_TYPE_FOUND,
            status=LostFoundItem.STATUS_UNCLAIMED,
            location='UA Library',
            date_reported=timezone.localdate(),
            description='Found near the charging station on the ground floor.',
            verification_hint='State the brand and sticker on the back.',
            reported_by=self.owner,
        )

    def _basic_auth_header(self, username, password):
        token = base64.b64encode(f'{username}:{password}'.encode('utf-8')).decode('ascii')
        return f'Basic {token}'

    def test_api_items_get_and_filters(self):
        LostFoundItem.objects.create(
            title='Blue Umbrella',
            category=self.category,
            report_type=LostFoundItem.REPORT_TYPE_LOST,
            status=LostFoundItem.STATUS_RETURNED,
            location='Main Canteen',
            date_reported=timezone.localdate(),
            description='Left beside the entrance table.',
            verification_hint='Handle color',
            reported_by=self.admin,
        )

        resp = self.client.get(reverse('api_items'))
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data['count'], 2)
        self.assertEqual(len(data['items']), 2)

        q_resp = self.client.get(reverse('api_items'), {'q': 'Power Bank', 'status': 'UNCLAIMED'})
        self.assertEqual(q_resp.status_code, 200)
        q_data = q_resp.json()
        self.assertEqual(q_data['count'], 1)
        self.assertEqual(q_data['items'][0]['tracking_code'], self.item.tracking_code)

    def test_api_items_post_unauthenticated_returns_401(self):
        resp = self.client.post(
            reverse('api_items'),
            data=json.dumps({'title': 'Test'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 401)

    def test_api_items_post_basic_auth_validation_and_201(self):
        headers = {'HTTP_AUTHORIZATION': self._basic_auth_header('student1@ua.edu.ph', 'student123')}

        # Missing required fields -> 400
        bad_resp = self.client.post(
            reverse('api_items'),
            data=json.dumps({'title': 'Incomplete Item'}),
            content_type='application/json',
            **headers,
        )
        self.assertEqual(bad_resp.status_code, 400)
        self.assertIn('errors', bad_resp.json())

        # Valid payload -> 201
        valid_payload = {
            'title': 'Black Calculator',
            'category_id': self.category.pk,
            'report_type': 'FOUND',
            'location': 'Building A',
            'date_reported': timezone.localdate().isoformat(),
            'description': 'Found on desk in Room A-102.',
        }
        ok_resp = self.client.post(
            reverse('api_items'),
            data=json.dumps(valid_payload),
            content_type='application/json',
            **headers,
        )
        self.assertEqual(ok_resp.status_code, 201)
        body = ok_resp.json()
        self.assertEqual(body['title'], 'Black Calculator')
        self.assertEqual(body['reported_by'], 'student1@ua.edu.ph')
        self.assertTrue(body['tracking_code'].startswith('UA-LF-'))

    def test_api_item_detail_get_404_and_200(self):
        missing = self.client.get(reverse('api_item_detail', args=[99999]))
        self.assertEqual(missing.status_code, 404)

        ok = self.client.get(reverse('api_item_detail', args=[self.item.pk]))
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()['tracking_code'], self.item.tracking_code)

    def test_api_item_detail_patch_auth_and_update(self):
        # Unauthenticated -> 401
        unauth = self.client.patch(
            reverse('api_item_detail', args=[self.item.pk]),
            data=json.dumps({'status': 'RETURNED'}),
            content_type='application/json',
        )
        self.assertEqual(unauth.status_code, 401)

        # Regular non-admin user -> 403 Forbidden
        self.client.force_login(self.owner)
        forbidden = self.client.patch(
            reverse('api_item_detail', args=[self.item.pk]),
            data=json.dumps({'status': 'RETURNED'}),
            content_type='application/json',
        )
        self.assertEqual(forbidden.status_code, 403)

        # Admin with invalid status -> 400
        self.client.force_login(self.admin)
        bad = self.client.patch(
            reverse('api_item_detail', args=[self.item.pk]),
            data=json.dumps({'status': 'INVALID_STATUS'}),
            content_type='application/json',
        )
        self.assertEqual(bad.status_code, 400)

        # Admin valid PATCH -> 200
        ok = self.client.patch(
            reverse('api_item_detail', args=[self.item.pk]),
            data=json.dumps({'status': 'RETURNED'}),
            content_type='application/json',
        )
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()['status'], 'RETURNED')
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, LostFoundItem.STATUS_RETURNED)

    def test_api_item_detail_delete_auth_401_403_200(self):
        # Unauthenticated -> 401
        r401 = self.client.delete(reverse('api_item_detail', args=[self.item.pk]))
        self.assertEqual(r401.status_code, 401)

        # Forbidden user -> 403
        r403 = self.client.delete(
            reverse('api_item_detail', args=[self.item.pk]),
            HTTP_AUTHORIZATION=self._basic_auth_header('student2@ua.edu.ph', 'student123'),
        )
        self.assertEqual(r403.status_code, 403)
        self.assertTrue(LostFoundItem.objects.filter(pk=self.item.pk).exists())

        # Staff user -> 200
        r200 = self.client.delete(
            reverse('api_item_detail', args=[self.item.pk]),
            HTTP_AUTHORIZATION=self._basic_auth_header('admin@ua.edu.ph', 'Admin@2026'),
        )
        self.assertEqual(r200.status_code, 200)
        self.assertEqual(r200.json(), {'message': 'Item deleted'})
        self.assertFalse(LostFoundItem.objects.filter(pk=self.item.pk).exists())

    def test_item_list_template_includes_fetch_api_and_admin_only_mark_returned(self):
        # Regular user sees Fetch API filtering, but NO Mark Returned button or PATCH handler
        self.client.force_login(self.owner)
        student_resp = self.client.get(reverse('item_list'))
        self.assertEqual(student_resp.status_code, 200)
        student_html = student_resp.content.decode()
        self.assertIn('/api/items/', student_html)
        self.assertNotIn('Mark Returned', student_html)
        self.assertNotIn('data-item-id="' + str(self.item.pk) + '"', student_html)

        # Admin sees Mark Returned button and X-CSRFToken PATCH handler
        self.client.force_login(self.admin)
        admin_resp = self.client.get(reverse('item_list'))
        self.assertEqual(admin_resp.status_code, 200)
        admin_html = admin_resp.content.decode()
        self.assertIn('X-CSRFToken', admin_html)
        self.assertIn('data-item-id="' + str(self.item.pk) + '"', admin_html)
        self.assertIn('Mark Returned', admin_html)


class AdminDashboardTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin',
            password='Admin@2026',
            email='admin@ua.edu.ph',
            is_staff=True,
            is_superuser=True,
        )
        self.student = User.objects.create_user(
            username='student1',
            password='student123',
            email='student1@ua.edu.ph',
        )
        self.electronics = Category.objects.create(name='Electronics')
        self.bags = Category.objects.create(name='Bags & Wallets')

        self.found_item = LostFoundItem.objects.create(
            title='Black Power Bank',
            category=self.electronics,
            report_type=LostFoundItem.REPORT_TYPE_FOUND,
            status=LostFoundItem.STATUS_UNCLAIMED,
            location='UA Library',
            date_reported=timezone.localdate(),
            description='Found on table 4 near the entrance.',
            verification_hint='Sticker on bottom corner',
            reported_by=self.student,
        )
        self.lost_item = LostFoundItem.objects.create(
            title='Brown Leather Wallet',
            category=self.bags,
            report_type=LostFoundItem.REPORT_TYPE_LOST,
            status=LostFoundItem.STATUS_PENDING,
            location='Main Canteen',
            date_reported=timezone.localdate(),
            description='Lost near the cashier line.',
            verification_hint='Cards inside wallet',
            reported_by=self.student,
        )
        self.claim = ClaimRequest.objects.create(
            item=self.lost_item,
            claimant=self.student,
            proof_description='Contains my UA student ID and library card.',
        )

    def test_admin_dashboard_requires_login_and_staff(self):
        # Unauthenticated -> 302 login
        r_anon = self.client.get(reverse('admin_dashboard'))
        self.assertEqual(r_anon.status_code, 302)
        self.assertIn('/login/', r_anon['Location'])

        # Regular student -> 403 Forbidden
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(reverse('admin_dashboard')).status_code, 403)
        self.assertEqual(
            self.client.post(
                reverse('admin_item_action', args=[self.found_item.pk]),
                {'action': 'verify'},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                reverse('admin_claim_action', args=[self.claim.pk]),
                {'action': 'approve'},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                reverse('admin_user_role_update', args=[self.student.pk]),
                {'role': 'staff'},
            ).status_code,
            403,
        )

    def test_admin_dashboard_kpis_and_master_filters(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('admin_dashboard'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['total_lost_items'], 1)
        self.assertEqual(resp.context['total_found_items'], 1)
        self.assertEqual(resp.context['pending_item_reports_count'], 2)
        self.assertEqual(resp.context['pending_claims_count'], 1)
        self.assertEqual(resp.context['pending_total_count'], 3)
        self.assertEqual(resp.context['resolved_items_count'], 0)

        filtered = self.client.get(
            reverse('admin_dashboard'),
            {'q': 'Power Bank', 'status': 'UNCLAIMED', 'category': self.electronics.pk},
        )
        self.assertEqual(filtered.status_code, 200)
        self.assertEqual(len(filtered.context['master_items']), 1)
        self.assertEqual(filtered.context['master_items'][0].pk, self.found_item.pk)

    def test_admin_item_verify_reject_and_release_with_audit_log(self):
        self.client.force_login(self.admin)

        # Verify
        self.client.post(
            reverse('admin_item_action', args=[self.found_item.pk]),
            {'action': 'verify', 'remarks': 'Checked at Guardhouse.'},
        )
        self.found_item.refresh_from_db()
        self.assertEqual(self.found_item.verification_status, LostFoundItem.VERIFICATION_VERIFIED)
        self.assertEqual(self.found_item.admin_remarks, 'Checked at Guardhouse.')

        # Reject with remarks
        self.client.post(
            reverse('admin_item_action', args=[self.found_item.pk]),
            {'action': 'reject', 'remarks': 'Duplicate report.'},
        )
        self.found_item.refresh_from_db()
        self.assertEqual(self.found_item.verification_status, LostFoundItem.VERIFICATION_REJECTED)
        self.assertEqual(self.found_item.admin_remarks, 'Duplicate report.')

        # Mark as Claimed / Released
        self.client.post(
            reverse('admin_item_action', args=[self.found_item.pk]),
            {'action': 'release', 'remarks': 'Released with signed logbook.'},
        )
        self.found_item.refresh_from_db()
        self.assertEqual(self.found_item.status, LostFoundItem.STATUS_RETURNED)
        self.assertEqual(self.found_item.verification_status, LostFoundItem.VERIFICATION_VERIFIED)
        self.assertEqual(AdminAuditLog.objects.count(), 3)

    def test_admin_claim_approve_and_reject_with_audit_log(self):
        self.client.force_login(self.admin)

        # Reject with remarks -> reverts item to UNCLAIMED
        self.client.post(
            reverse('admin_claim_action', args=[self.claim.pk]),
            {'action': 'reject', 'remarks': 'ID number did not match.'},
        )
        self.claim.refresh_from_db()
        self.lost_item.refresh_from_db()
        self.assertEqual(self.claim.status, ClaimRequest.STATUS_REJECTED)
        self.assertEqual(self.claim.admin_remarks, 'ID number did not match.')
        self.assertEqual(self.lost_item.status, LostFoundItem.STATUS_UNCLAIMED)

        # New claim approved -> marks item RETURNED & VERIFIED
        claim2 = ClaimRequest.objects.create(
            item=self.found_item,
            claimant=self.student,
            proof_description='Confirmed serial number and UA sticker.',
        )
        self.client.post(
            reverse('admin_claim_action', args=[claim2.pk]),
            {'action': 'approve', 'remarks': 'Verified at OSA desk.'},
        )
        claim2.refresh_from_db()
        self.found_item.refresh_from_db()
        self.assertEqual(claim2.status, ClaimRequest.STATUS_APPROVED)
        self.assertEqual(self.found_item.status, LostFoundItem.STATUS_RETURNED)
        self.assertEqual(self.found_item.verification_status, LostFoundItem.VERIFICATION_VERIFIED)
        self.assertTrue(
            AdminAuditLog.objects.filter(action=AdminAuditLog.ACTION_CLAIM_APPROVED).exists()
        )

    def test_admin_user_role_management_and_self_demotion_guard(self):
        self.client.force_login(self.admin)

        # Promote student1 to staff
        self.client.post(
            reverse('admin_user_role_update', args=[self.student.pk]),
            {'role': 'staff'},
        )
        self.student.refresh_from_db()
        self.assertTrue(self.student.is_staff)
        self.assertFalse(self.student.is_superuser)
        self.assertTrue(
            AdminAuditLog.objects.filter(
                action=AdminAuditLog.ACTION_USER_ROLE_UPDATED,
                target_label='student1',
            ).exists()
        )

        # Cannot self-demote
        self.client.post(
            reverse('admin_user_role_update', args=[self.admin.pk]),
            {'role': 'student'},
        )
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_staff)

    @override_settings(
        SUPABASE_URL='https://wboeabutwqahgahbtrmc.supabase.co',
        SUPABASE_BUCKET='item-evidence',
    )
    def test_supabase_evidence_url_helper(self):
        self.found_item.image.name = 'items/sample-evidence.jpg'
        self.assertEqual(
            self.found_item.get_evidence_url(),
            'https://wboeabutwqahgahbtrmc.supabase.co/storage/v1/object/public/item-evidence/items/sample-evidence.jpg',
        )


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class PasswordResetOTPTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(
            username='student1@ua.edu.ph',
            email='student1@ua.edu.ph',
            password='OldPassword@2026',
        )

    def test_login_page_has_forgot_password_link(self):
        resp = self.client.get(reverse('login'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'id="link-forgot-password"')
        self.assertContains(resp, reverse('forgot_password'))

    def test_step1_rejects_non_ua_email_and_hides_unregistered_ua_email(self):
        # Non-@ua.edu.ph rejected
        bad = self.client.post(reverse('forgot_password'), {'email': 'outsider@gmail.com'})
        self.assertEqual(bad.status_code, 200)
        self.assertContains(bad, 'Only official @ua.edu.ph email addresses are allowed.')
        self.assertEqual(len(mail.outbox), 0)

        # Unregistered @ua.edu.ph redirects neutrally without leaking account existence
        unreg = self.client.post(
            reverse('forgot_password'),
            {'email': 'nobody@ua.edu.ph'},
            follow=True,
        )
        self.assertRedirects(unreg, reverse('forgot_password_verify'))
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(PasswordResetOTP.objects.count(), 0)

    def test_full_three_step_otp_password_reset_flow(self):
        # Step 1: Request OTP
        r1 = self.client.post(
            reverse('forgot_password'),
            {'email': 'STUDENT1@UA.EDU.PH'},
            follow=True,
        )
        self.assertRedirects(r1, reverse('forgot_password_verify'))
        self.assertEqual(self.client.session.get('reset_email'), 'student1@ua.edu.ph')
        self.assertEqual(len(mail.outbox), 1)

        otp = PasswordResetOTP.objects.get(user=self.student, is_used=False)
        self.assertEqual(len(otp.code), 6)
        self.assertTrue(otp.code.isdigit())
        self.assertIn(otp.code, mail.outbox[0].body)

        # Step 2: Verify OTP
        r2 = self.client.post(
            reverse('forgot_password_verify'),
            {'code': otp.code},
            follow=True,
        )
        self.assertRedirects(r2, reverse('forgot_password_reset'))
        self.assertEqual(self.client.session.get('reset_verified_user_id'), self.student.pk)

        # Step 3: Set New Password (weak password rejected first)
        weak = self.client.post(
            reverse('forgot_password_reset'),
            {'new_password1': '123456', 'new_password2': '123456'},
        )
        self.assertEqual(weak.status_code, 200)
        self.assertContains(weak, 'alert-danger')

        # Valid new password completes reset
        r3 = self.client.post(
            reverse('forgot_password_reset'),
            {'new_password1': 'NewUaSecure@2026!', 'new_password2': 'NewUaSecure@2026!'},
            follow=True,
        )
        self.assertRedirects(r3, reverse('login'))
        self.assertContains(r3, 'Your password has been reset successfully.')

        otp.refresh_from_db()
        self.assertTrue(otp.is_used)
        self.assertIsNone(self.client.session.get('reset_verified_user_id'))
        self.assertIsNone(self.client.session.get('reset_email'))

        # Verify new password works on /login/
        login_resp = self.client.post(
            reverse('login'),
            {'email': 'student1@ua.edu.ph', 'password': 'NewUaSecure@2026!'},
            follow=True,
        )
        self.assertTrue(login_resp.wsgi_request.user.is_authenticated)

    def test_step3_blocks_direct_access_without_verification(self):
        resp = self.client.get(reverse('forgot_password_reset'), follow=True)
        self.assertRedirects(resp, reverse('forgot_password'))

    def test_otp_lockout_after_five_failed_attempts_and_expiry(self):
        self.client.post(reverse('forgot_password'), {'email': 'student1@ua.edu.ph'})
        otp = PasswordResetOTP.objects.get(user=self.student, is_used=False)
        wrong_code = '000000' if otp.code != '000000' else '999999'

        for _ in range(5):
            self.client.post(reverse('forgot_password_verify'), {'code': wrong_code})

        otp.refresh_from_db()
        self.assertEqual(otp.attempts, 5)
        self.assertTrue(otp.is_used)

        # Even correct code is now rejected
        locked = self.client.post(reverse('forgot_password_verify'), {'code': otp.code})
        self.assertEqual(locked.status_code, 200)
        self.assertIsNone(self.client.session.get('reset_verified_user_id'))

        # Expired OTP rejected
        expired_otp = PasswordResetOTP.objects.create(
            user=self.student,
            code='123456',
            expires_at=timezone.now() - timedelta(minutes=1),
        )
        exp_resp = self.client.post(reverse('forgot_password_verify'), {'code': '123456'})
        self.assertEqual(exp_resp.status_code, 200)
        expired_otp.refresh_from_db()
        self.assertTrue(expired_otp.is_used)

    def test_resend_cooldown_and_invalidation_of_previous_code(self):
        self.client.post(reverse('forgot_password'), {'email': 'student1@ua.edu.ph'})
        first_otp = PasswordResetOTP.objects.get(user=self.student, is_used=False)

        # Immediate resend blocked by 60s cooldown
        blocked = self.client.post(
            reverse('forgot_password_verify'),
            {'action': 'resend'},
            follow=True,
        )
        self.assertContains(blocked, 'Please wait')
        self.assertEqual(len(mail.outbox), 1)

        # Simulate elapsed cooldown (> 60s)
        session = self.client.session
        session['reset_last_sent_ts'] = int(timezone.now().timestamp()) - 65
        session.save()

        allowed = self.client.post(
            reverse('forgot_password_verify'),
            {'action': 'resend'},
            follow=True,
        )
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(len(mail.outbox), 2)
        first_otp.refresh_from_db()
        self.assertTrue(first_otp.is_used)
        self.assertEqual(PasswordResetOTP.objects.filter(user=self.student, is_used=False).count(), 1)
