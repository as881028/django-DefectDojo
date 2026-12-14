"""Build explicitly enabled Keycloak OIDC settings, without network discovery."""

import re
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.validators import DomainNameValidator, validate_email


def normalize_preferred_username(value):
    if not isinstance(value, str) or not value.isascii():
        return None
    value = value.lower()
    return value if re.fullmatch(r"[a-z0-9._-]{1,64}", value) else None


def normalize_email(value):
    if not isinstance(value, str):
        return None
    value = value.strip().lower()
    if len(value) > 254:
        return None
    try:
        validate_email(value)
    except ValidationError:
        return None
    return value


def email_matches_domain(email, domain):
    return email is not None and email.rpartition("@")[2] == domain


def configure(namespace, environ):
    enabled = environ.get("DD_TSSO_ENABLED", "false").lower() == "true"
    namespace["TSSO_ENABLED"] = enabled
    if not enabled:
        return
    namespace["TSSO_DEBUG"] = environ.get("DD_TSSO_DEBUG", "false").strip().lower() == "true"
    issuer = environ.get("DD_TSSO_ISSUER", "").rstrip("/")
    parsed = urlsplit(issuer)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        msg = "TSSO requires an explicit HTTPS issuer"
        raise ImproperlyConfigured(msg)
    client_id = environ.get("DD_TSSO_CLIENT_ID", "")
    secret = environ.get("DD_TSSO_CLIENT_SECRET", "")
    if not client_id or not secret:
        msg = "TSSO requires client ID and secret"
        raise ImproperlyConfigured(msg)
    auto_provision = environ.get("DD_TSSO_AUTO_PROVISION", "false").lower() == "true"
    auto_provision_group = environ.get("DD_TSSO_AUTO_PROVISION_GROUP", "").strip()
    email_allowlist_raw = environ.get("DD_TSSO_AUTO_PROVISION_EMAIL_ALLOWLIST", "").strip()
    email_allowlist = frozenset()
    email_domain = environ.get("DD_TSSO_AUTO_PROVISION_EMAIL_DOMAIN", "").strip().lower()
    require_email_verified = environ.get("DD_TSSO_REQUIRE_EMAIL_VERIFIED", "true").strip().lower()
    if require_email_verified not in {"true", "false"}:
        msg = "DD_TSSO_REQUIRE_EMAIL_VERIFIED must be true or false"
        raise ImproperlyConfigured(msg)
    if email_domain:
        if not auto_provision:
            msg = "TSSO email domain requires auto-provisioning"
            raise ImproperlyConfigured(msg)
        try:
            if email_domain.endswith("."):
                raise ValidationError("Trailing dot not allowed")
            DomainNameValidator(accept_idna=False)(email_domain)
        except ValidationError as exc:
            msg = "TSSO email domain must be a single fully qualified ASCII domain"
            raise ImproperlyConfigured(msg) from exc
    if auto_provision:
        if sum(map(bool, (auto_provision_group, email_allowlist_raw, email_domain))) != 1:
            msg = "TSSO auto-provisioning requires exactly one of group, email allowlist or email domain"
            raise ImproperlyConfigured(msg)
        if email_allowlist_raw:
            addresses = [normalize_email(value) for value in email_allowlist_raw.split(",")]
            if any(address is None or "*" in address for address in addresses):
                msg = "TSSO email allowlist requires exact comma-separated email addresses"
                raise ImproperlyConfigured(msg)
            email_allowlist = frozenset(addresses)
    scopes = "openid email" if auto_provision else "openid"
    if environ.get("DD_TSSO_REQUEST_PROFILE_SCOPE", "false").strip().lower() == "true":
        scopes += " profile"
    namespace.update(
        TSSO_AUTO_PROVISION=auto_provision,
        TSSO_AUTO_PROVISION_GROUP=auto_provision_group,
        TSSO_AUTO_PROVISION_EMAIL_ALLOWLIST=email_allowlist,
        TSSO_AUTO_PROVISION_EMAIL_DOMAIN=email_domain,
        TSSO_REQUIRE_EMAIL_VERIFIED=require_email_verified == "true",
        TSSO_ISSUER=issuer,
        # Explicit subject -> existing numeric user PK bindings go in local_settings.
        TSSO_SUBJECT_USERS={},
        OIDC_RP_CLIENT_ID=client_id,
        OIDC_RP_CLIENT_SECRET=secret,
        OIDC_RP_SIGN_ALGO="RS256",
        OIDC_RP_SCOPES=scopes,
        OIDC_OP_AUTHORIZATION_ENDPOINT=issuer + "/protocol/openid-connect/auth",
        OIDC_OP_TOKEN_ENDPOINT=issuer + "/protocol/openid-connect/token",
        OIDC_OP_JWKS_ENDPOINT=issuer + "/protocol/openid-connect/certs",
        OIDC_OP_USER_ENDPOINT=issuer + "/protocol/openid-connect/userinfo",
        OIDC_USE_PKCE=True,
        OIDC_PKCE_CODE_CHALLENGE_METHOD="S256",
        OIDC_USE_NONCE=True,
        OIDC_VERIFY_SSL=True,
        OIDC_TIMEOUT=10,
        OIDC_CREATE_USER=False,
        OIDC_STORE_ACCESS_TOKEN=False,
        OIDC_STORE_ID_TOKEN=False,
        OIDC_ALLOW_UNSECURED_JWT=False,
        LOGIN_REDIRECT_URL_FAILURE=namespace["LOGIN_URL"],
    )
    namespace["AUTHENTICATION_BACKENDS"] = (
        *namespace["AUTHENTICATION_BACKENDS"],
        "dojo.tsso.backend.TSSOBackend",
    )
    prefix = namespace.get("URL_PREFIX", "")
    namespace["LOGIN_EXEMPT_URLS"] += (rf"^{prefix}tsso/(authenticate|callback)/$",)
