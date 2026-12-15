import re
from unittest.mock import patch

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import NoReverseMatch, Resolver404, resolve, reverse
from rest_framework.test import APIClient

from users import serializers as users_serializers
from users import views as users_views
from users.models import PasswordResetAudit, PasswordResetToken, Role, User


@override_settings(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
)
class PasswordResetSecurityTests(TestCase):
    """Verify disabled forgot-password route and admin-initiated temporary passwords."""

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

    def test_admin_emails_new_temporary_password_and_revokes_existing_tokens(self):
        endpoint = f'/api/users/{self.associate.email}/admin-reset-password/'
        old_password = 'AssociateInitialPassword!2026'
        login_path = '/api/auth/login/'
        login = self.client.post(login_path, {'email': self.associate.email, 'password': old_password})
        self.assertEqual(login.status_code, 200)
        old_tokens = login.data
        self.associate.must_change_password = False
        self.associate.save(update_fields=['must_change_password'])

        self.client.force_authenticate(user=self.admin)
        with self.assertLogs('users.views', level='INFO') as audit_logs:
            response = self.client.post(endpoint, {}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        self.assertEqual(email.subject, 'Password Reset Requested - People Prime ATS')
        self.assertEqual(email.to, [self.associate.email])
        match = re.search(r'Your new temporary password is: (\S+)', email.body)
        self.assertIsNotNone(match)
        temporary_password = match.group(1)
        self.assertNotIn(temporary_password, str(response.data))
        self.assertNotIn(temporary_password, '\n'.join(audit_logs.output))
        self.assertNotIn('/reset-password', email.body)
        self.associate.refresh_from_db()
        self.assertTrue(self.associate.must_change_password)
        audit = PasswordResetAudit.objects.get(outcome='EMAIL_SENT')
        self.assertEqual(audit.initiated_by, self.admin)
        self.assertEqual(audit.target_user, self.associate)

        self.client.force_authenticate(user=None)
        auth_client = APIClient()
        auth_client.credentials(HTTP_AUTHORIZATION=f'Bearer {old_tokens["access"]}')
        self.assertEqual(auth_client.get('/api/users/').status_code, 401)
        refresh = self.client.post('/api/auth/token/refresh/', {'refresh': old_tokens['refresh']})
        self.assertEqual(refresh.status_code, 401)
        self.assertEqual(self.client.post(login_path, {'email': self.associate.email, 'password': old_password}).status_code, 401)
        self.assertEqual(self.client.post(login_path, {'email': self.associate.email, 'password': temporary_password}).status_code, 200)

        self.client.force_authenticate(user=self.admin)
        self.assertEqual(self.client.post(endpoint, {}, format='json').status_code, 200)
        self.associate.refresh_from_db()
        self.assertFalse(self.associate.check_password(temporary_password))

    def test_email_failure_rolls_back_password_and_token_revocation(self):
        endpoint = f'/api/users/{self.associate.email}/admin-reset-password/'
        self.client.force_authenticate(user=self.admin)
        old_version = self.associate.token_version
        for failure in (OSError('SMTP unavailable'), 0):
            with self.subTest(failure=type(failure).__name__):
                mail_result = {'side_effect': failure} if isinstance(failure, OSError) else {'return_value': failure}
                with patch('users.views.send_mail', **mail_result):
                    response = self.client.post(endpoint, {}, format='json')
                self.assertEqual(response.status_code, 502)
                self.associate.refresh_from_db()
                self.assertTrue(self.associate.check_password('AssociateInitialPassword!2026'))
                self.assertEqual(self.associate.token_version, old_version)
        self.assertEqual(PasswordResetAudit.objects.filter(outcome='EMAIL_FAILED').count(), 2)

    def test_old_reset_link_endpoints_are_retired(self):
        for action in ('validate', 'confirm'):
            with self.subTest(action=action):
                response = self.client.post(f'/api/auth/reset-password/{action}/', {}, format='json')
                self.assertEqual(response.status_code, 404)
