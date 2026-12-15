from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import AuthenticationFailed
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken


class TokenVersionJWTAuthentication(JWTAuthentication):
    """Reject JWT access tokens whose token_version no longer matches the user."""

    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        token_version = validated_token.get('token_version')
        if token_version is None or token_version != user.token_version:
            raise AuthenticationFailed(
                'Your session is no longer valid. Please sign in again.',
                code='token_not_valid',
            )
        return user


def revoke_user_tokens(user, *, save_user: bool = True) -> None:
    """Increment user.token_version and blacklist all outstanding refresh tokens."""
    user.token_version = (user.token_version or 0) + 1
    if save_user:
        user.save(update_fields=['token_version'])

    for outstanding in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=outstanding)
