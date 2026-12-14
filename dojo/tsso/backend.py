"""OIDC authentication only; never derive authorization from IdP claims."""

import json
import logging

import jwt
from django.conf import settings
from django.contrib.auth.backends import ModelBackend
from django.core.exceptions import SuspiciousOperation
from mozilla_django_oidc.auth import OIDCAuthenticationBackend
from requests.exceptions import RequestException

from dojo.tsso.config import email_matches_domain, normalize_email, normalize_preferred_username
from dojo.tsso.models import TSSOIdentity
from dojo.tsso.provision import TSSODenied, domain_claimed_email, get_provisioned_user

logger = logging.getLogger(__name__)


def _debug_claim_summary(payload):
    """Report only fixed, non-PII diagnostics from a verified ID token."""
    email = normalize_email(payload.get("email"))
    groups = payload.get("groups")
    verified = payload.get("email_verified")
    preferred_username = normalize_preferred_username(payload.get("preferred_username"))
    allowlist = settings.TSSO_AUTO_PROVISION_EMAIL_ALLOWLIST
    domain = getattr(settings, "TSSO_AUTO_PROVISION_EMAIL_DOMAIN", "")
    required_group = settings.TSSO_AUTO_PROVISION_GROUP
    if "groups" not in payload:
        group_status = "missing"
    elif not isinstance(groups, list) or any(not isinstance(value, str) for value in groups):
        group_status = "invalid_type"
    else:
        group_status = "present" if groups else "empty"
    if "email_verified" not in payload:
        verified_status = "missing"
    elif isinstance(verified, bool):
        verified_status = "true" if verified else "false"
    else:
        verified_status = "invalid_type"
    summary = {
        "source": "id_token",
        "preferred_username": (
            "present" if preferred_username else "invalid" if "preferred_username" in payload else "missing"
        ),
        "email": "present" if email else ("invalid" if "email" in payload else "missing"),
        "email_verified": verified_status,
        "groups": group_status,
        "group_matches": isinstance(groups, list) and required_group in groups if required_group else None,
        "email_allowlist_matches": email in allowlist if allowlist else None,
        "email_domain_matches": email_matches_domain(email, domain) if domain else None,
        "memberOf_present": "memberOf" in payload,
        "realm_access_present": "realm_access" in payload,
        "resource_access_present": "resource_access" in payload,
    }
    logger.info("TSSO_DEBUG_CLAIMS %s", json.dumps(summary, sort_keys=True))


class TSSOBackend(OIDCAuthenticationBackend):
    def authenticate(self, request, **kwargs):
        if not getattr(settings, "TSSO_ENABLED", False):
            return None
        # Django also calls this backend for local-password login attempts.
        if request is None or "code" not in request.GET or "state" not in request.GET:
            return None
        try:
            user = super().authenticate(request, **kwargs)
        except TSSODenied as exc:
            reason = exc.args[0]
        except jwt.InvalidTokenError:
            reason = "TSSO_TOKEN_INVALID"
        except RequestException:
            reason = "TSSO_IDP_UNAVAILABLE"
        except (SuspiciousOperation, KeyError, TypeError, ValueError):
            reason = "TSSO_CLAIMS_INVALID"
        else:
            if user is not None:
                return user
            reason = "TSSO_AUTH_FAILED"
        # Fixed reason codes only, no tokens, claims, endpoint responses or identity data.
        logger.warning("TSSO login denied: %s", reason)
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
        if getattr(settings, "TSSO_DEBUG", False):
            _debug_claim_summary(payload)
        # Manual mappings never establish identity from an email address.
        subject = payload["sub"]
        if subject in settings.TSSO_SUBJECT_USERS:
            user = self.UserModel.objects.filter(pk=settings.TSSO_SUBJECT_USERS[subject]).first()
            domain = getattr(settings, "TSSO_AUTO_PROVISION_EMAIL_DOMAIN", "")
            if domain and user is not None and normalize_email(user.email) != domain_claimed_email(payload, domain):
                raise TSSODenied("TSSO_EMAIL_CHANGED")
        elif getattr(settings, "TSSO_AUTO_PROVISION", False):
            user = get_provisioned_user(self.UserModel, payload)
        else:
            raise TSSODenied("TSSO_ACCOUNT_NOT_LINKED")
        if self._active_nonprivileged(user) is None:
            raise TSSODenied("TSSO_ACCOUNT_NOT_ELIGIBLE")
        return user

    @staticmethod
    def _active_nonprivileged(user):
        return user if user and user.is_active and not user.is_staff and not user.is_superuser else None

    def get_user(self, user_id):
        # Respect deactivation, privilege changes and removed bindings on every request.
        if not getattr(settings, "TSSO_ENABLED", False):
            return None
        domain = getattr(settings, "TSSO_AUTO_PROVISION_EMAIL_DOMAIN", "")
        if user_id in settings.TSSO_SUBJECT_USERS.values():
            user = self._active_nonprivileged(ModelBackend.get_user(self, user_id))
            if domain and user and not email_matches_domain(normalize_email(user.email), domain):
                return None
            return user
        if not getattr(settings, "TSSO_AUTO_PROVISION", False):
            return None
        binding = TSSOIdentity.objects.select_related("user").filter(issuer=settings.TSSO_ISSUER, user_id=user_id).first()
        if binding is None or binding.subject in settings.TSSO_SUBJECT_USERS:
            return None
        allowlist = settings.TSSO_AUTO_PROVISION_EMAIL_ALLOWLIST
        email = normalize_email(binding.user.email)
        if (domain and not email_matches_domain(email, domain)) or (allowlist and email not in allowlist):
            return None
        return self._active_nonprivileged(binding.user)
