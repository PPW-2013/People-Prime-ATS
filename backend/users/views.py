import hashlib
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from rest_framework import generics, permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from users.authentication import revoke_user_tokens
from users.models import PasswordResetAudit, PasswordResetToken, Role, User
from users.permissions import IsAdmin
from users.serializers import (
    ChangePasswordSerializer,
    CustomTokenObtainPairSerializer,
    CustomTokenRefreshSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetValidateSerializer,
    UserCreateSerializer,
    UserSerializer,
)

logger = logging.getLogger(__name__)

INVALID_RESET_LINK_MESSAGE = "This password reset link is invalid or has expired."


def _hash_reset_token(raw_token: str) -> str:
    """Return the SHA-256 hex digest of a raw password reset token."""
    return hashlib.sha256(raw_token.encode('utf-8')).hexdigest()


def _decode_reset_uid(uid: str):
    """Decode a URL-safe base64 user identifier into a User instance or None."""
    try:
        email = force_str(urlsafe_base64_decode(uid))
    except (TypeError, ValueError, OverflowError):
        return None
    if not email:
        return None
    return User.objects.filter(pk=email).first()


def _resolve_active_reset_token(uid: str, raw_token: str, *, lock: bool = False):
    """
    Look up and validate a reset token without mutating it.

    Returns (user, token_obj, failure_reason) where failure_reason is None when valid.
    """
    user = _decode_reset_uid(uid)
    if user is None or not raw_token:
        return user, None, 'INVALID_TOKEN'

    qs = PasswordResetToken.objects.filter(
        user=user,
        token_hash=_hash_reset_token(raw_token),
    )
    if lock:
        qs = qs.select_for_update()

    token_obj = qs.first()
    if token_obj is None:
        return user, None, 'INVALID_TOKEN'
    if token_obj.used_at is not None:
        return user, None, 'TOKEN_ALREADY_USED'
    if timezone.now() > token_obj.expires_at:
        return user, None, 'TOKEN_EXPIRED'
    return user, token_obj, None


def _record_reset_audit(
    *,
    action_type: str,
    outcome: str,
    target_email: str,
    target_user=None,
    initiated_by=None,
    detail: str = '',
) -> None:
    """Persist and log an audit entry for a password reset event without secrets."""
    initiator_email = getattr(initiated_by, 'email', '') or ''
    PasswordResetAudit.objects.create(
        initiated_by=initiated_by if getattr(initiated_by, 'is_authenticated', False) else None,
        initiated_by_email=initiator_email,
        target_user=target_user,
        target_email=target_email,
        action=action_type,
        outcome=outcome,
        detail=detail,
    )
    log_msg = (
        f"[PasswordResetAudit] action={action_type} outcome={outcome} "
        f"initiated_by={initiator_email or 'anonymous'} target={target_email}"
    )
    if outcome in ('EMAIL_FAILED',):
        logger.error(log_msg)
    elif action_type == PasswordResetAudit.ACTION_REJECTED:
        logger.warning(log_msg)
    else:
        logger.info(log_msg)


class CustomTokenObtainPairView(TokenObtainPairView):
    serializer_class = CustomTokenObtainPairSerializer


class CustomTokenRefreshView(TokenRefreshView):
    serializer_class = CustomTokenRefreshSerializer


class ChangePasswordView(generics.UpdateAPIView):
    serializer_class = ChangePasswordSerializer
    permission_classes = [permissions.IsAuthenticated]

    def update(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = request.user
        
        if not user.check_password(serializer.data.get("old_password")):
            return Response({"old_password": ["Wrong password."]}, status=status.HTTP_400_BAD_REQUEST)
        
        user.set_password(serializer.data.get("new_password"))
        user.must_change_password = False
        user.save()
        revoke_user_tokens(user)
        return Response({"status": "Password updated successfully."}, status=status.HTTP_200_OK)


class ValidatePasswordResetTokenView(APIView):
    """Verify whether a password reset link is currently valid without consuming it."""

    permission_classes = [permissions.AllowAny]

    def post(self, request):
        serializer = PasswordResetValidateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user, token_obj, reason = _resolve_active_reset_token(
            serializer.validated_data['uid'],
            serializer.validated_data['token'],
        )
        if token_obj is None:
            _record_reset_audit(
                action_type=PasswordResetAudit.ACTION_REJECTED,
                outcome=reason or 'INVALID_TOKEN',
                target_email=user.email if user else 'unknown',
                target_user=user,
                detail='Reset link validation failed.',
            )
            return Response({'detail': INVALID_RESET_LINK_MESSAGE}, status=status.HTTP_400_BAD_REQUEST)

        return Response({'valid': True, 'email': user.email}, status=status.HTTP_200_OK)


class ConfirmPasswordResetView(APIView):
    """Redeem a valid single-use reset link and set the associate's new password."""

    permission_classes = [permissions.AllowAny]

    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        uid = serializer.validated_data['uid']
        raw_token = serializer.validated_data['token']
        new_password = serializer.validated_data['new_password']

        with transaction.atomic():
            user, token_obj, reason = _resolve_active_reset_token(uid, raw_token, lock=True)
            if token_obj is None:
                _record_reset_audit(
                    action_type=PasswordResetAudit.ACTION_REJECTED,
                    outcome=reason or 'INVALID_TOKEN',
                    target_email=user.email if user else 'unknown',
                    target_user=user,
                    detail='Reset link redemption rejected.',
                )
                return Response({'detail': INVALID_RESET_LINK_MESSAGE}, status=status.HTTP_400_BAD_REQUEST)

            try:
                validate_password(new_password, user=user)
            except DjangoValidationError as exc:
                return Response({'new_password': list(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)

            now = timezone.now()
            token_obj.used_at = now
            token_obj.save(update_fields=['used_at'])

            user.set_password(new_password)
            user.must_change_password = False
            user.token_version = (user.token_version or 0) + 1
            user.save(update_fields=['password', 'must_change_password', 'token_version'])
            revoke_user_tokens(user, save_user=False)

            _record_reset_audit(
                action_type=PasswordResetAudit.ACTION_REDEEMED,
                outcome='PASSWORD_UPDATED',
                target_email=user.email,
                target_user=user,
                initiated_by=token_obj.initiated_by,
                detail='Associate redeemed single-use password reset link.',
            )

        return Response(
            {'status': 'Password has been reset successfully. You may now sign in.'},
            status=status.HTTP_200_OK,
        )


class UserViewSet(viewsets.ModelViewSet):
    queryset = User.objects.all().prefetch_related('reporting_to', 'teams')
    serializer_class = UserSerializer
    permission_classes = [permissions.IsAuthenticated]
    lookup_value_regex = '[^/]+'
    
    def get_serializer_class(self):
        if self.action == 'create':
            return UserCreateSerializer
        return UserSerializer

    def get_permissions(self):
        if self.action in ['create', 'destroy', 'toggle_active', 'admin_reset_password']:
            return [permissions.IsAuthenticated(), IsAdmin()]
        if self.request.method not in permissions.SAFE_METHODS:
            if not getattr(self.request.user, 'is_authenticated', False):
                return [permissions.IsAuthenticated()]
            if getattr(self.request.user, 'role', None) == Role.REPORTING_TEAM:
                class Deny(permissions.BasePermission):
                    def has_permission(self, request, view):
                        return False
                return [permissions.IsAuthenticated(), Deny()]
        return [permission() for permission in self.permission_classes]

    def perform_create(self, serializer):
        # Extract the admin-provided password before saving
        password = serializer.validated_data.pop('password')
        user = serializer.save()
        user.set_password(password)
        user.must_change_password = True
        user.save()

        # Send Welcome Email asynchronously with Celery
        try:
            from users.tasks import send_welcome_email_task
            send_welcome_email_task.delay(user.email, user.full_name, password)
            logger.info(f'[CELERY] Queued welcome email task for {user.email}')
        except Exception as e:
            logger.error(f'[CELERY] Failed to queue welcome email task for {user.email}: {e}')

    # Toggle active/deactive status
    @action(detail=True, methods=['post'], url_path='toggle-active')
    def toggle_active(self, request, pk=None):
        user = self.get_object()
        user.is_active = not user.is_active
        user.save()
        return Response({
            "status": "User status modified",
            "is_active": user.is_active
        }, status=status.HTTP_200_OK)

    # Admin reset password link dispatch (leaves current password intact until redeemed)
    @action(detail=True, methods=['post'], url_path='admin-reset-password')
    def admin_reset_password(self, request, pk=None):
        user = self.get_object()
        raw_token = secrets.token_urlsafe(32)
        token_hash = _hash_reset_token(raw_token)
        ttl_seconds = getattr(settings, 'PASSWORD_RESET_LINK_TIMEOUT_SECONDS', 1800)
        expires_at = timezone.now() + timedelta(seconds=ttl_seconds)

        token_obj = PasswordResetToken.objects.create(
            user=user,
            initiated_by=request.user,
            token_hash=token_hash,
            expires_at=expires_at,
        )

        uid = urlsafe_base64_encode(force_bytes(user.pk))
        frontend_base = getattr(settings, 'FRONTEND_URL', 'https://ats.people-prime.com').rstrip('/')
        reset_link = f"{frontend_base}/reset-password#uid={uid}&token={raw_token}"
        expiry_minutes = max(1, ttl_seconds // 60)

        try:
            send_mail(
                'Password Reset Link - People Prime ATS',
                f'Hello {user.full_name},\n\n'
                f'An administrator has initiated a password reset for your People Prime ATS account.\n'
                f'Use the single-use link below within {expiry_minutes} minutes to choose a new password:\n\n'
                f'{reset_link}\n\n'
                f'Your current password remains active until you complete this reset.\n'
                f'If you did not expect this email, please contact your administrator.',
                settings.DEFAULT_FROM_EMAIL,
                [user.email],
                fail_silently=False,
            )
        except Exception as exc:
            token_obj.delete()
            _record_reset_audit(
                action_type=PasswordResetAudit.ACTION_INITIATED,
                outcome='EMAIL_FAILED',
                target_email=user.email,
                target_user=user,
                initiated_by=request.user,
                detail=f'Email dispatch failed: {exc.__class__.__name__}',
            )
            return Response(
                {"detail": "Failed to send password reset email. The associate's current password was not changed."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        # Supersede any older unused reset links once the new email succeeds
        PasswordResetToken.objects.filter(
            user=user,
            used_at__isnull=True,
        ).exclude(pk=token_obj.pk).update(used_at=timezone.now())

        _record_reset_audit(
            action_type=PasswordResetAudit.ACTION_INITIATED,
            outcome='EMAIL_SENT',
            target_email=user.email,
            target_user=user,
            initiated_by=request.user,
            detail='Single-use password reset link emailed.',
        )
        return Response(
            {
                "status": f"Password reset link sent to {user.email}.",
                "email": user.email,
            },
            status=status.HTTP_200_OK,
        )

    # Visual tree mapping of reporting hierarchy
    @action(detail=False, methods=['get'], url_path='hierarchy')
    def hierarchy(self, request):
        all_users = User.objects.filter(is_active=True).exclude(role=Role.REPORTING_TEAM).select_related('team')
        
        # Map managers to their report lists
        users_by_manager = {}
        for u in all_users:
            mgr_id = u.reporting_to_id
            if mgr_id:
                if mgr_id not in users_by_manager:
                    users_by_manager[mgr_id] = []
                users_by_manager[mgr_id].append(u)
        
        # Start hierarchy from CEO levels (users with no manager or CEO role)
        top_levels = all_users.filter(reporting_to__isnull=True)
        
        def build_tree(node):
            children = users_by_manager.get(node.email, [])
            return {
                'id': node.email,
                'email': node.email,
                'full_name': node.full_name,
                'role': node.role,
                'team': node.team.name if node.team else None,
                'reports': [build_tree(child) for child in children]
            }

        hierarchy_data = [build_tree(ceo) for ceo in top_levels]
        return Response(hierarchy_data, status=status.HTTP_200_OK)
