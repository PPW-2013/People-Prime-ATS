from datetime import timedelta
import re
import threading
from urllib.parse import parse_qs, urlparse
from unittest.mock import patch

from django.core import mail
from django.db import connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import NoReverseMatch, Resolver404, resolve, reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from users import serializers as users_serializers
from users import views as users_views
from users.models import PasswordResetAudit, PasswordResetToken, Role, User


@override_settings(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    FRONTEND_URL='https://ats.people-prime.com',
    PASSWORD_RESET_LINK_TIMEOUT_SECONDS=1800,
)
class PasswordResetSecurityTests(TestCase):
    """Verify disabled forgot-password route and admin-initiated single-use reset link flow."""

    def setUp(self):
        self.client = APIClient()
        self.admin = User.objects.create_user(
            email='admin.tester@people-prime.com',
            full_name='Admin Tester',
            password='AdminInitialPassword!2026',
            role=Role.ADMIN,
            must_change_password=False,
        )
        self.associate = User.objects.create_user(
            email='associate.tester@people-prime.com',
            full_name='Associate Tester',
            password='AssociateInitialPassword!2026',
            role=Role.ASSOCIATE_ANALYST,
            must_change_password=True,
        )
        self.team_lead = User.objects.create_user(
            email='lead.tester@people-prime.com',
            full_name='Lead Tester',
            password='LeadInitialPassword!2026',
            role=Role.TEAM_LEAD,
            must_change_password=False,
        )
        self.reporting_user = User.objects.create_user(
            email='reporting.tester@people-prime.com',
            full_name='Reporting Tester',
            password='ReportingInitialPassword!2026',
            role=Role.REPORTING_TEAM,
            must_change_password=False,
        )

    def _extract_reset_params(self, email_body: str):
        match = re.search(r'https://ats\.people-prime\.com/reset-password#([^\s]+)', email_body)
        self.assertIsNotNone(match, 'Fragment reset link URL was not found in email body')
        parsed = urlparse(match.group(0))
        self.assertEqual(parsed.query, '', 'Reset parameters must not appear in URL query string')
        params = parse_qs(parsed.fragment)
        return params['uid'][0], params['token'][0]

    def test_forgot_password_route_remains_removed_and_returns_404(self):
        with self.assertRaises(NoReverseMatch):
            reverse('forgot_password')
        with self.assertRaises(Resolver404):
            resolve('/api/auth/forgot-password/')

        self.assertFalse(hasattr(users_views, 'ForgotPasswordView'))
        self.assertFalse(hasattr(users_serializers, 'ForgotPasswordSerializer'))

        with override_settings(DEBUG=False):
            response = self.client.post(
                '/api/auth/forgot-password/',
                {'email': self.associate.email},
                format='json',
            )

        self.assertEqual(response.status_code, 404)
        self.associate.refresh_from_db()
        self.assertTrue(self.associate.check_password('AssociateInitialPassword!2026'))
        self.assertEqual(len(mail.outbox), 0)

    def test_anonymous_and_non_admin_cannot_initiate_password_reset(self):
        endpoint = f'/api/users/{self.associate.email}/admin-reset-password/'

        # Anonymous caller receives 401 (not 500)
        anon_res = self.client.post(endpoint, {}, format='json')
        self.assertEqual(anon_res.status_code, 401)

        # Authenticated non-admin roles receive 403
        for non_admin in (self.associate, self.team_lead, self.reporting_user):
            self.client.force_authenticate(user=non_admin)
            res = self.client.post(endpoint, {}, format='json')
            self.assertEqual(res.status_code, 403)

        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(PasswordResetToken.objects.count(), 0)
        self.associate.refresh_from_db()
        self.assertTrue(self.associate.check_password('AssociateInitialPassword!2026'))

    def test_authorized_admin_reset_link_flow_and_single_use_enforcement(self):
        self.client.force_authenticate(user=self.admin)

        with self.assertLogs('users.views', level='INFO') as log_ctx:
            init_res = self.client.post(
                f'/api/users/{self.associate.email}/admin-reset-password/',
                {},
                format='json',
            )

        self.assertEqual(init_res.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        sent_email = mail.outbox[0]
        self.assertEqual(sent_email.to, [self.associate.email])
        self.assertNotIn('Password!2026', sent_email.body)
        self.assertNotIn('temporary password', sent_email.body.lower())

        uid, raw_token = self._extract_reset_params(sent_email.body)
        self.assertNotIn(raw_token, '\n'.join(log_ctx.output))
        self.assertNotIn(raw_token, str(init_res.data))

        # Audit recorded who initiated, target, and outcome
        init_audit = PasswordResetAudit.objects.get(
            action=PasswordResetAudit.ACTION_INITIATED,
            target_user=self.associate,
        )
        self.assertEqual(init_audit.initiated_by, self.admin)
        self.assertEqual(init_audit.outcome, 'EMAIL_SENT')

        # Associate's current password remains usable until they redeem the link
        self.client.force_authenticate(user=None)
        old_login_res = self.client.post(
            '/api/auth/login/',
            {'email': self.associate.email, 'password': 'AssociateInitialPassword!2026'},
            format='json',
        )
        self.assertEqual(old_login_res.status_code, 200)

        # Validate endpoint confirms link without consuming it
        validate_res = self.client.post(
            '/api/auth/reset-password/validate/',
            {'uid': uid, 'token': raw_token},
            format='json',
        )
        self.assertEqual(validate_res.status_code, 200)
        self.assertEqual(validate_res.data['email'], self.associate.email)

        # Redeem link to set a new password
        new_password = 'AssociateUpdatedPassword!2026'
        with self.assertLogs('users.views', level='INFO') as redeem_logs:
            confirm_res = self.client.post(
                '/api/auth/reset-password/confirm/',
                {
                    'uid': uid,
                    'token': raw_token,
                    'new_password': new_password,
                    'confirm_password': new_password,
                },
                format='json',
            )
        self.assertEqual(confirm_res.status_code, 200)
        self.assertNotIn(new_password, '\n'.join(redeem_logs.output))

        # Old password is now rejected; new password succeeds
        self.assertEqual(
            self.client.post(
                '/api/auth/login/',
                {'email': self.associate.email, 'password': 'AssociateInitialPassword!2026'},
                format='json',
            ).status_code,
            401,
        )
        self.assertEqual(
            self.client.post(
                '/api/auth/login/',
                {'email': self.associate.email, 'password': new_password},
                format='json',
            ).status_code,
            200,
        )

        # Previously used link is rejected
        reuse_res = self.client.post(
            '/api/auth/reset-password/confirm/',
            {
                'uid': uid,
                'token': raw_token,
                'new_password': 'AnotherPassword!2026',
                'confirm_password': 'AnotherPassword!2026',
            },
            format='json',
        )
        self.assertEqual(reuse_res.status_code, 400)
        self.assertTrue(
            PasswordResetAudit.objects.filter(
                action=PasswordResetAudit.ACTION_REJECTED,
                outcome='TOKEN_ALREADY_USED',
                target_user=self.associate,
            ).exists()
        )

    def test_expired_and_tampered_reset_links_are_rejected(self):
        self.client.force_authenticate(user=self.admin)
        self.client.post(
            f'/api/users/{self.associate.email}/admin-reset-password/',
            {},
            format='json',
        )
        uid, raw_token = self._extract_reset_params(mail.outbox[0].body)
        self.client.force_authenticate(user=None)

        # Tampered token rejected
        tampered_res = self.client.post(
            '/api/auth/reset-password/confirm/',
            {
                'uid': uid,
                'token': raw_token + 'tampered',
                'new_password': 'AssociateUpdatedPassword!2026',
                'confirm_password': 'AssociateUpdatedPassword!2026',
            },
            format='json',
        )
        self.assertEqual(tampered_res.status_code, 400)

        # Tampered uid rejected
        tampered_uid_res = self.client.post(
            '/api/auth/reset-password/validate/',
            {'uid': 'invalid-uid', 'token': raw_token},
            format='json',
        )
        self.assertEqual(tampered_uid_res.status_code, 400)

        # Expired token rejected
        token_obj = PasswordResetToken.objects.get(user=self.associate)
        token_obj.expires_at = timezone.now() - timedelta(seconds=1)
        token_obj.save(update_fields=['expires_at'])

        expired_validate = self.client.post(
            '/api/auth/reset-password/validate/',
            {'uid': uid, 'token': raw_token},
            format='json',
        )
        self.assertEqual(expired_validate.status_code, 400)

        expired_confirm = self.client.post(
            '/api/auth/reset-password/confirm/',
            {
                'uid': uid,
                'token': raw_token,
                'new_password': 'AssociateUpdatedPassword!2026',
                'confirm_password': 'AssociateUpdatedPassword!2026',
            },
            format='json',
        )
        self.assertEqual(expired_confirm.status_code, 400)
        self.assertTrue(
            PasswordResetAudit.objects.filter(
                action=PasswordResetAudit.ACTION_REJECTED,
                outcome='TOKEN_EXPIRED',
                target_user=self.associate,
            ).exists()
        )

        # Current password remains usable after rejected attempts
        self.associate.refresh_from_db()
        self.assertTrue(self.associate.check_password('AssociateInitialPassword!2026'))

    def test_email_failure_reports_error_and_leaves_current_password_usable(self):
        login_res = self.client.post(
            '/api/auth/login/',
            {'email': self.associate.email, 'password': 'AssociateInitialPassword!2026'},
            format='json',
        )
        self.assertEqual(login_res.status_code, 200)
        pre_access = login_res.data['access']
        pre_refresh = login_res.data['refresh']

        self.client.force_authenticate(user=self.admin)
        with patch('users.views.send_mail', side_effect=RuntimeError('SMTP connection refused')):
            res = self.client.post(
                f'/api/users/{self.associate.email}/admin-reset-password/',
                {},
                format='json',
            )

        self.assertEqual(res.status_code, 502)
        self.assertIn('detail', res.data)
        self.assertEqual(PasswordResetToken.objects.filter(user=self.associate).count(), 0)

        audit = PasswordResetAudit.objects.get(
            action=PasswordResetAudit.ACTION_INITIATED,
            target_user=self.associate,
        )
        self.assertEqual(audit.initiated_by, self.admin)
        self.assertEqual(audit.outcome, 'EMAIL_FAILED')

        # Associate's current password, access token, and refresh token remain usable
        self.client.force_authenticate(user=None)
        self.assertEqual(
            self.client.post(
                '/api/auth/login/',
                {'email': self.associate.email, 'password': 'AssociateInitialPassword!2026'},
                format='json',
            ).status_code,
            200,
        )
        access_client = APIClient()
        access_client.credentials(HTTP_AUTHORIZATION=f'Bearer {pre_access}')
        self.assertEqual(access_client.get('/api/users/').status_code, 200)
        self.assertEqual(
            self.client.post('/api/auth/token/refresh/', {'refresh': pre_refresh}, format='json').status_code,
            200,
        )

    def test_wrong_account_uid_with_valid_token_is_rejected(self):
        self.client.force_authenticate(user=self.admin)
        self.client.post(
            f'/api/users/{self.associate.email}/admin-reset-password/',
            {},
            format='json',
        )
        _, raw_token = self._extract_reset_params(mail.outbox[0].body)
        wrong_uid = urlsafe_base64_encode(force_bytes(self.team_lead.pk))
        self.client.force_authenticate(user=None)

        validate_res = self.client.post(
            '/api/auth/reset-password/validate/',
            {'uid': wrong_uid, 'token': raw_token},
            format='json',
        )
        self.assertEqual(validate_res.status_code, 400)

        confirm_res = self.client.post(
            '/api/auth/reset-password/confirm/',
            {
                'uid': wrong_uid,
                'token': raw_token,
                'new_password': 'WrongAccountUpdated!2026',
                'confirm_password': 'WrongAccountUpdated!2026',
            },
            format='json',
        )
        self.assertEqual(confirm_res.status_code, 400)
        self.team_lead.refresh_from_db()
        self.assertTrue(self.team_lead.check_password('LeadInitialPassword!2026'))

    def test_new_reset_request_invalidates_previous_unused_link(self):
        self.client.force_authenticate(user=self.admin)
        res1 = self.client.post(
            f'/api/users/{self.associate.email}/admin-reset-password/',
            {},
            format='json',
        )
        self.assertEqual(res1.status_code, 200)
        uid1, token1 = self._extract_reset_params(mail.outbox[0].body)

        res2 = self.client.post(
            f'/api/users/{self.associate.email}/admin-reset-password/',
            {},
            format='json',
        )
        self.assertEqual(res2.status_code, 200)
        uid2, token2 = self._extract_reset_params(mail.outbox[1].body)
        self.client.force_authenticate(user=None)

        # Previous unused link is rejected
        old_link_validate = self.client.post(
            '/api/auth/reset-password/validate/',
            {'uid': uid1, 'token': token1},
            format='json',
        )
        self.assertEqual(old_link_validate.status_code, 400)

        old_link_confirm = self.client.post(
            '/api/auth/reset-password/confirm/',
            {
                'uid': uid1,
                'token': token1,
                'new_password': 'FirstLinkPassword!2026',
                'confirm_password': 'FirstLinkPassword!2026',
            },
            format='json',
        )
        self.assertEqual(old_link_confirm.status_code, 400)

        # New link succeeds
        new_link_confirm = self.client.post(
            '/api/auth/reset-password/confirm/',
            {
                'uid': uid2,
                'token': token2,
                'new_password': 'SecondLinkPassword!2026',
                'confirm_password': 'SecondLinkPassword!2026',
            },
            format='json',
        )
        self.assertEqual(new_link_confirm.status_code, 200)

    def test_existing_access_and_refresh_tokens_revoked_after_reset(self):
        # Obtain active access and refresh tokens + Django session before reset
        login_res = self.client.post(
            '/api/auth/login/',
            {'email': self.associate.email, 'password': 'AssociateInitialPassword!2026'},
            format='json',
        )
        self.assertEqual(login_res.status_code, 200)
        old_access = login_res.data['access']
        old_refresh = login_res.data['refresh']
        token_obj = AccessToken(old_access)
        remaining_seconds = int(token_obj['exp'] - timezone.now().timestamp())
        self.assertGreater(remaining_seconds, 0)

        from django.contrib.auth import get_user
        from django.test import Client

        session_client = Client()
        self.assertTrue(
            session_client.login(
                username=self.associate.email,
                password='AssociateInitialPassword!2026',
            )
        )
        self.assertTrue(get_user(session_client).is_authenticated)

        # Initiating reset leaves pre-reset access, refresh, and session usable
        self.client.force_authenticate(user=self.admin)
        self.client.post(
            f'/api/users/{self.associate.email}/admin-reset-password/',
            {},
            format='json',
        )
        uid, raw_token = self._extract_reset_params(mail.outbox[0].body)
        self.client.force_authenticate(user=None)

        pre_access_client = APIClient()
        pre_access_client.credentials(HTTP_AUTHORIZATION=f'Bearer {old_access}')
        self.assertEqual(pre_access_client.get('/api/users/').status_code, 200)
        self.assertEqual(
            self.client.post('/api/auth/token/refresh/', {'refresh': old_refresh}, format='json').status_code,
            200,
        )
        self.assertTrue(get_user(session_client).is_authenticated)

        # Redeem reset link
        new_password = 'AssociateUpdatedPassword!2026'
        confirm_res = self.client.post(
            '/api/auth/reset-password/confirm/',
            {
                'uid': uid,
                'token': raw_token,
                'new_password': new_password,
                'confirm_password': new_password,
            },
            format='json',
        )
        self.assertEqual(confirm_res.status_code, 200)

        # Old access token, old refresh token, and old Django session are all invalidated
        protected_res = pre_access_client.get('/api/users/')
        refresh_res = self.client.post(
            '/api/auth/token/refresh/',
            {'refresh': old_refresh},
            format='json',
        )
        self.assertEqual((protected_res.status_code, refresh_res.status_code), (401, 401))
        self.assertFalse(get_user(session_client).is_authenticated)

        # Legacy token without token_version (pre-rollout format) is rejected at rollout
        legacy_refresh = RefreshToken.for_user(self.associate)
        legacy_refresh.payload.pop('token_version', None)
        legacy_access = legacy_refresh.access_token
        legacy_access.payload.pop('token_version', None)
        legacy_client = APIClient()
        legacy_client.credentials(HTTP_AUTHORIZATION=f'Bearer {str(legacy_access)}')
        self.assertEqual(legacy_client.get('/api/users/').status_code, 401)
        self.assertEqual(
            self.client.post('/api/auth/token/refresh/', {'refresh': str(legacy_refresh)}, format='json').status_code,
            401,
        )

        # Fresh login and refresh with new password succeed
        fresh_login = self.client.post(
            '/api/auth/login/',
            {'email': self.associate.email, 'password': new_password},
            format='json',
        )
        self.assertEqual(fresh_login.status_code, 200)
        fresh_access_client = APIClient()
        fresh_access_client.credentials(HTTP_AUTHORIZATION=f"Bearer {fresh_login.data['access']}")
        self.assertEqual(fresh_access_client.get('/api/users/').status_code, 200)

        fresh_refresh = self.client.post(
            '/api/auth/token/refresh/',
            {'refresh': fresh_login.data['refresh']},
            format='json',
        )
        self.assertEqual(fresh_refresh.status_code, 200)
        refreshed_client = APIClient()
        refreshed_client.credentials(HTTP_AUTHORIZATION=f"Bearer {fresh_refresh.data['access']}")
        self.assertEqual(refreshed_client.get('/api/users/').status_code, 200)


@override_settings(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    FRONTEND_URL='https://ats.people-prime.com',
    PASSWORD_RESET_LINK_TIMEOUT_SECONDS=1800,
)
class PasswordResetConcurrencyTests(TransactionTestCase):
    """Verify atomic single-use enforcement across concurrent PostgreSQL connections."""

    def setUp(self):
        self.admin = User.objects.create_user(
            email='concurrent.admin@people-prime.com',
            full_name='Concurrent Admin',
            password='AdminInitialPassword!2026',
            role=Role.ADMIN,
            must_change_password=False,
        )
        self.associate = User.objects.create_user(
            email='concurrent.associate@people-prime.com',
            full_name='Concurrent Associate',
            password='AssociateInitialPassword!2026',
            role=Role.ASSOCIATE_ANALYST,
            must_change_password=True,
        )

    def test_concurrent_redemption_allows_only_one_winner_and_blocks_overwrite(self):
        client = APIClient()
        client.force_authenticate(user=self.admin)
        init_res = client.post(
            f'/api/users/{self.associate.email}/admin-reset-password/',
            {},
            format='json',
        )
        self.assertEqual(init_res.status_code, 200)
        match = re.search(r'https://ats\.people-prime\.com/reset-password#([^\s]+)', mail.outbox[0].body)
        self.assertIsNotNone(match)
        params = parse_qs(urlparse(match.group(0)).fragment)
        uid, raw_token = params['uid'][0], params['token'][0]

        passwords = ['ConcurrentWinner!2026', 'ConcurrentLoser!2026']
        results = []
        results_lock = threading.Lock()
        barrier = threading.Barrier(2)

        def redeem(new_password: str):
            connections.close_all()
            try:
                thread_client = APIClient()
                barrier.wait(timeout=10)
                res = thread_client.post(
                    '/api/auth/reset-password/confirm/',
                    {
                        'uid': uid,
                        'token': raw_token,
                        'new_password': new_password,
                        'confirm_password': new_password,
                    },
                    format='json',
                )
                with results_lock:
                    results.append((new_password, res.status_code))
            finally:
                connections.close_all()

        t1 = threading.Thread(target=redeem, args=(passwords[0],))
        t2 = threading.Thread(target=redeem, args=(passwords[1],))
        t1.start()
        t2.start()
        t1.join(timeout=15)
        t2.join(timeout=15)

        self.assertEqual(len(results), 2)
        successes = [pwd for pwd, code in results if code == 200]
        failures = [pwd for pwd, code in results if code == 400]
        self.assertEqual(len(successes), 1, f'Expected 1 success, got {results}')
        self.assertEqual(len(failures), 1, f'Expected 1 rejection, got {results}')

        winning_password = successes[0]
        losing_password = failures[0]
        self.associate.refresh_from_db()
        self.assertTrue(self.associate.check_password(winning_password))
        self.assertFalse(self.associate.check_password(losing_password))

        token_obj = PasswordResetToken.objects.get(user=self.associate)
        self.assertIsNotNone(token_obj.used_at)
        self.assertEqual(
            PasswordResetAudit.objects.filter(
                target_user=self.associate,
                action=PasswordResetAudit.ACTION_REDEEMED,
                outcome='PASSWORD_UPDATED',
            ).count(),
            1,
        )
        self.assertEqual(
            PasswordResetAudit.objects.filter(
                target_user=self.associate,
                action=PasswordResetAudit.ACTION_REJECTED,
                outcome='TOKEN_ALREADY_USED',
            ).count(),
            1,
        )
