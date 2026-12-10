"""Build explicitly enabled Keycloak OIDC settings, without network discovery."""

from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured


def configure(namespace, environ):
    enabled = environ.get("DD_TSSO_ENABLED", "false").lower() == "true"
    namespace["TSSO_ENABLED"] = enabled
    if not enabled:
        return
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
    namespace.update(
        TSSO_ISSUER=issuer,
        # Explicit subject -> existing numeric user PK bindings go in local_settings.
        TSSO_SUBJECT_USERS={},
        OIDC_RP_CLIENT_ID=client_id,
        OIDC_RP_CLIENT_SECRET=secret,
        OIDC_RP_SIGN_ALGO="RS256",
        OIDC_RP_SCOPES="openid",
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
