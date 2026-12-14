from django.core import mail
from django.test import TestCase
from django.urls import NoReverseMatch, Resolver404, resolve, reverse
from rest_framework.test import APIClient

from users import serializers as users_serializers
from users import views as users_views
from users.models import Role, User


class ForgotPasswordDisabledTests(TestCase):
    """Ensure the unauthenticated forgot-password endpoint is disabled."""

    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            email='associate@people-prime.com',
            full_name='Test Associate',
            password='InitialStrongPassword123',
            role=Role.ASSOCIATE_ANALYST,
            must_change_password=False,
        )

    def test_forgot_password_route_and_view_removed(self):
        with self.assertRaises(NoReverseMatch):
            reverse('forgot_password')
        with self.assertRaises(Resolver404):
            resolve('/api/auth/forgot-password/')

        self.assertFalse(hasattr(users_views, 'ForgotPasswordView'))
        self.assertFalse(hasattr(users_serializers, 'ForgotPasswordSerializer'))

        # Existing auth routes remain intact
        self.assertEqual(reverse('token_obtain_pair'), '/api/auth/login/')
        self.assertEqual(reverse('token_refresh'), '/api/auth/token/refresh/')
        self.assertEqual(reverse('change_password'), '/api/auth/change-password/')

    def test_existing_login_and_change_password_routes_remain_functional(self):
        login_res = self.client.post(
            '/api/auth/login/',
            {'email': self.user.email, 'password': 'InitialStrongPassword123'},
            format='json',
        )
        self.assertEqual(login_res.status_code, 200)
        self.assertIn('access', login_res.data)
        self.assertEqual(len(mail.outbox), 0)
