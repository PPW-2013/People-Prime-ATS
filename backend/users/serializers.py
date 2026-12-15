from rest_framework import serializers
from rest_framework_simplejwt.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer, TokenRefreshSerializer
from rest_framework_simplejwt.settings import api_settings
from users.models import User, Role
from teams.models import Team

class TeamMinimalSerializer(serializers.ModelSerializer):
    class Meta:
        model = Team
        fields = ['id', 'name']

class UserMinimalSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['email', 'full_name', 'role']

class UserSerializer(serializers.ModelSerializer):
    reporting_to = UserMinimalSerializer(many=True, read_only=True)
    teams = TeamMinimalSerializer(many=True, read_only=True)
    reporting_to_ids = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(), source='reporting_to', many=True, write_only=True, required=False
    )
    team_ids = serializers.PrimaryKeyRelatedField(
        queryset=Team.objects.all(), source='teams', many=True, write_only=True, required=False
    )

    class Meta:
        model = User
        fields = [
            'email', 'full_name', 'role', 'reporting_to', 'teams',
            'reporting_to_ids', 'team_ids', 'date_of_joining',
            'must_change_password', 'is_active'
        ]
        read_only_fields = ['must_change_password']

class UserCreateSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, required=True, min_length=8)
    reporting_to_ids = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(), source='reporting_to', many=True, write_only=True, required=False
    )
    team_ids = serializers.PrimaryKeyRelatedField(
        queryset=Team.objects.all(), source='teams', many=True, write_only=True, required=False
    )

    class Meta:
        model = User
        fields = [
            'email', 'full_name', 'role', 'password', 'reporting_to_ids', 'team_ids', 'date_of_joining'
        ]

    def validate_email(self, value):
        if User.objects.filter(email=value).exists():
            raise serializers.ValidationError("An employee account with this email already exists.")
        return value

class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        # Add custom claims for React client to decrypt
        token['full_name'] = user.full_name
        token['email'] = user.email
        token['role'] = user.role
        token['must_change_password'] = user.must_change_password
        token['token_version'] = user.token_version
        return token


class CustomTokenRefreshSerializer(TokenRefreshSerializer):
    """Reject refresh tokens whose token_version no longer matches the user."""

    def validate(self, attrs):
        refresh = self.token_class(attrs['refresh'])
        user_id = refresh.payload.get(api_settings.USER_ID_CLAIM)
        user = None
        if user_id:
            user = User.objects.filter(**{api_settings.USER_ID_FIELD: user_id}).first()
        token_version = refresh.payload.get('token_version')
        if user is None or token_version is None or token_version != user.token_version:
            raise AuthenticationFailed(
                'Your session is no longer valid. Please sign in again.',
                code='token_not_valid',
            )
        return super().validate(attrs)

class ChangePasswordSerializer(serializers.Serializer):
    old_password = serializers.CharField(required=True)
    new_password = serializers.CharField(required=True, min_length=6)


class PasswordResetValidateSerializer(serializers.Serializer):
    uid = serializers.CharField(required=True)
    token = serializers.CharField(required=True)


class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField(required=True)
    token = serializers.CharField(required=True)
    new_password = serializers.CharField(required=True, write_only=True, min_length=8)
    confirm_password = serializers.CharField(required=True, write_only=True)

    def validate(self, attrs):
        if attrs['new_password'] != attrs['confirm_password']:
            raise serializers.ValidationError({'confirm_password': ['Passwords do not match.']})
        return attrs
