"""First-login provisioning for a verified OIDC ID token."""

from hashlib import sha256

from django.conf import settings
from django.db import IntegrityError, connection, transaction

from dojo.tsso.config import email_matches_domain, normalize_email, normalize_preferred_username
from dojo.tsso.models import TSSOIdentity


class TSSODenied(Exception):
    """Expected denial carrying a fixed, non-sensitive reason code."""


def claimed_email(payload):
    if settings.TSSO_REQUIRE_EMAIL_VERIFIED and payload.get("email_verified") is not True:
        raise TSSODenied("TSSO_EMAIL_UNVERIFIED")
    email = normalize_email(payload.get("email"))
    if email is None:
        raise TSSODenied("TSSO_EMAIL_INVALID")
    return email


def domain_claimed_email(payload, domain):
    email = claimed_email(payload)
    if not email_matches_domain(email, domain):
        raise TSSODenied("TSSO_EMAIL_DOMAIN_NOT_ALLOWED")
    return email


def get_provisioned_user(user_model, payload):
    allowlist = settings.TSSO_AUTO_PROVISION_EMAIL_ALLOWLIST
    domain = getattr(settings, "TSSO_AUTO_PROVISION_EMAIL_DOMAIN", "")
    if domain:
        email = domain_claimed_email(payload, domain)
    elif allowlist:
        email = claimed_email(payload)
        if email not in allowlist:
            raise TSSODenied("TSSO_EMAIL_NOT_ALLOWED")
    else:
        required_group = settings.TSSO_AUTO_PROVISION_GROUP
        groups = payload.get("groups")
        if not isinstance(groups, list):
            raise TSSODenied("TSSO_GROUPS_MISSING")
        if not required_group or required_group not in groups:
            raise TSSODenied("TSSO_GROUP_NOT_ALLOWED")
        email = None

    issuer = settings.TSSO_ISSUER
    subject = payload["sub"]
    if len(issuer) > 512 or len(subject) > 255 or not subject.isascii():
        raise TSSODenied("TSSO_IDENTITY_INVALID")
    identity = {"issuer": issuer, "subject": subject}
    expected_email = email
    binding = TSSOIdentity.objects.select_related("user").filter(**identity).first()
    if binding is not None:
        return _bound_user(binding, expected_email)

    email = email or claimed_email(payload)

    username = normalize_preferred_username(payload.get("preferred_username"))
    if username is None:
        raise TSSODenied("TSSO_USERNAME_INVALID")
    try:
        with transaction.atomic():
            # Different NT usernames can now carry the same email. Serialize first-login
            # creation by normalized email on PostgreSQL, where User.email is not unique.
            if connection.vendor == "postgresql":
                lock_id = int.from_bytes(sha256(b"dojo.tsso.email:" + email.encode()).digest()[:8], "big", signed=True)
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_advisory_xact_lock(%s)", [lock_id])
            binding = TSSOIdentity.objects.select_related("user").filter(**identity).first()
            if binding is not None:
                return _bound_user(binding, expected_email)
            if (user_model.objects.filter(email__iexact=email).exists()
                    or user_model.objects.filter(username__iexact=username).exists()):
                raise TSSODenied("TSSO_ACCOUNT_CONFLICT")
            user = user_model.objects.create_user(username=username, email=email)
            TSSOIdentity.objects.create(user=user, **identity)
    except IntegrityError:
        # Another request may have provisioned this identity. Only its binding can authenticate it.
        binding = TSSOIdentity.objects.select_related("user").filter(**identity).first()
        return _bound_user(binding, expected_email)
    return user


def _bound_user(binding, email):
    if binding is None:
        raise TSSODenied("TSSO_ACCOUNT_CONFLICT")
    if email is not None and normalize_email(binding.user.email) != email:
        raise TSSODenied("TSSO_EMAIL_CHANGED")
    return binding.user
