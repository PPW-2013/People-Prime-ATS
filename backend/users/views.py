import logging
import secrets

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from rest_framework import generics, permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from users.authentication import revoke_user_tokens
from users.models import PasswordResetAudit, PasswordResetToken, Role, User
from users.permissions import IsAdmin
from users.serializers import (
    ChangePasswordSerializer,
    CustomTokenObtainPairSerializer,
    CustomTokenRefreshSerializer,
    UserCreateSerializer,
    UserSerializer,
)

logger = logging.getLogger(__name__)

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

    @action(detail=True, methods=['post'], url_path='admin-reset-password')
    def admin_reset_password(self, request, pk=None):
        target = self.get_object()
        temporary_password = secrets.token_urlsafe(24)

        with transaction.atomic():
            user = User.objects.select_for_update().get(pk=target.pk)
            user.set_password(temporary_password)
            user.must_change_password = True
            revoke_user_tokens(user, save_user=False)
            user.save(update_fields=['password', 'must_change_password', 'token_version'])
            PasswordResetToken.objects.filter(user=user, used_at__isnull=True).update(
                used_at=timezone.now(),
            )

            try:
                sent = send_mail(
                    'Password Reset Requested - People Prime ATS',
                    f'Hello {user.full_name},\n\n'
                    'We received a request to reset your password. '
                    f'Your new temporary password is: {temporary_password}\n\n'
                    'Please sign in using this password and update it immediately.',
                    settings.DEFAULT_FROM_EMAIL,
                    [user.email],
                    fail_silently=False,
                )
            except Exception:
                sent = 0

            if not sent:
                transaction.set_rollback(True)

        if not sent:
            _record_reset_audit(
                action_type=PasswordResetAudit.ACTION_INITIATED,
                outcome='EMAIL_FAILED',
                target_email=user.email,
                target_user=user,
                initiated_by=request.user,
            )
            return Response(
                {'detail': "Failed to send the temporary password. The associate's password was not changed."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        _record_reset_audit(
            action_type=PasswordResetAudit.ACTION_INITIATED,
            outcome='EMAIL_SENT',
            target_email=user.email,
            target_user=user,
            initiated_by=request.user,
        )
        return Response({'status': 'Temporary password emailed.', 'email': user.email})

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
