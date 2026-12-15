from django.urls import path
from users.views import (
    CustomTokenObtainPairView,
    CustomTokenRefreshView,
    ChangePasswordView,
    ValidatePasswordResetTokenView,
    ConfirmPasswordResetView,
)

urlpatterns = [
    path('login/', CustomTokenObtainPairView.as_view(), name='token_obtain_pair'),
    path('token/refresh/', CustomTokenRefreshView.as_view(), name='token_refresh'),
    path('change-password/', ChangePasswordView.as_view(), name='change_password'),
    path('reset-password/validate/', ValidatePasswordResetTokenView.as_view(), name='validate_password_reset_token'),
    path('reset-password/confirm/', ConfirmPasswordResetView.as_view(), name='confirm_password_reset'),
]
