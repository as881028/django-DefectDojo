"""OIDC authentication only; never derive authorization from IdP claims."""

import jwt
from django.conf import settings
from django.contrib.auth.backends import ModelBackend
from django.core.exceptions import SuspiciousOperation
from mozilla_django_oidc.auth import OIDCAuthenticationBackend
from requests.exceptions import RequestException


class TSSOBackend(OIDCAuthenticationBackend):
    def authenticate(self, request, **kwargs):
        if not getattr(settings, "TSSO_ENABLED", False):
            return None
        try:
            return super().authenticate(request, **kwargs)
        except (jwt.InvalidTokenError, RequestException, SuspiciousOperation, KeyError, TypeError, ValueError):
            # Do not log tokens, claims, endpoint responses or identity data.
            return None

    def get_payload_data(self, token, key):
        # The client default does not validate audience/issuer. Require both here.
        payload = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            audience=settings.OIDC_RP_CLIENT_ID,
            issuer=settings.TSSO_ISSUER,
            options={"require": ["iss", "aud", "exp", "iat", "sub", "nonce"]},
        )
        audience = payload["aud"]
        if (isinstance(audience, list) and len(audience) > 1) or "azp" in payload:
            if payload.get("azp") != settings.OIDC_RP_CLIENT_ID:
                msg = "Invalid authorized party"
                raise SuspiciousOperation(msg)
        if not isinstance(payload["sub"], str) or not payload["sub"]:
            msg = "Missing subject"
            raise SuspiciousOperation(msg)
        return payload

    def get_or_create_user(self, access_token, id_token, payload):
        # Use the verified ID token subject; no email linking or userinfo trust.
        user_id = settings.TSSO_SUBJECT_USERS.get(payload["sub"])
        if user_id is None:
            return None
        return self.UserModel.objects.filter(
            pk=user_id,
            is_active=True,
            is_staff=False,
            is_superuser=False,
        ).first()

    def get_user(self, user_id):
        # Respect deactivation, privilege changes and removed bindings on every request.
        if not getattr(settings, "TSSO_ENABLED", False):
            return None
        if user_id not in settings.TSSO_SUBJECT_USERS.values():
            return None
        user = ModelBackend.get_user(self, user_id)
        return user if user and not user.is_staff and not user.is_superuser else None
