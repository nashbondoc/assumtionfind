from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.models import User

ALLOWED_EMAIL_DOMAIN = '@ua.edu.ph'


def is_allowed_ua_email(email: str) -> bool:
    """Return True only for valid, non-empty @ua.edu.ph email addresses."""
    if not email:
        return False
    normalized = email.strip().lower()
    if normalized.count('@') != 1:
        return False
    local_part, domain = normalized.split('@', 1)
    return bool(local_part) and f'@{domain}' == ALLOWED_EMAIL_DOMAIN


class UAEmailAuthBackend(ModelBackend):
    """Authenticate strictly by @ua.edu.ph email address (never by plain username)."""

    def authenticate(self, request, username=None, password=None, email=None, **kwargs):
        candidate_email = (email or username or '').strip().lower()
        if not password or not is_allowed_ua_email(candidate_email):
            return None

        users = User.objects.filter(email__iexact=candidate_email).order_by('-is_superuser', '-is_staff', 'id')
        for user in users:
            if user.check_password(password) and self.user_can_authenticate(user):
                return user
        return None

