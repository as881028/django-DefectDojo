"""Standalone synthetic Django harness; NOT the full DefectDojo integration suite."""

# Synthetic credentials and delayed imports are intentional in this standalone harness.
# ruff: noqa: E402 S106 PLC0415
import json
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from types import ModuleType

# Load the actual PoC modules without booting unrelated Dojo Celery/app imports.
# This explicitly does NOT simulate or validate the full Dojo app.
dojo_package = ModuleType("dojo")
dojo_package.__path__ = [str(Path(__file__).resolve().parents[1] / "dojo")]
sys.modules["dojo"] = dojo_package
from django.conf import settings

from dojo.tsso.config import configure

configuration = {
    "SECRET_KEY": "synthetic-test-only",
    "ALLOWED_HOSTS": ["testserver"],
    "ROOT_URLCONF": __name__,
    "LOGIN_URL": "/login",
    "LOGIN_REDIRECT_URL": "/",
    "AUTHENTICATION_BACKENDS": ("django.contrib.auth.backends.ModelBackend",),
    "LOGIN_EXEMPT_URLS": (),
    "INSTALLED_APPS": ["django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions", "dojo.tsso"],
    "DATABASES": {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}},
    "MIDDLEWARE": [
        "django.contrib.sessions.middleware.SessionMiddleware",
        "django.contrib.auth.middleware.AuthenticationMiddleware",
        "django.middleware.csrf.CsrfViewMiddleware",
    ],
    "PASSWORD_HASHERS": ["django.contrib.auth.hashers.PBKDF2PasswordHasher"],
    "TEMPLATES": [{"BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True}],
    "USE_TZ": True,
}
configure(
    configuration,
    {
        "DD_TSSO_ENABLED": "true",
        "DD_TSSO_ISSUER": "https://idp.example.invalid/realms/poc",
        "DD_TSSO_CLIENT_ID": "poc",
        "DD_TSSO_CLIENT_SECRET": "synthetic-secret",
    },
)
settings.configure(**configuration)
import django

django.setup()
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth import get_user_model
from django.contrib.auth.views import LoginView
from django.core.management import call_command
from django.http import HttpResponse
from django.test import Client, override_settings
from django.urls import include, path

from dojo.tsso.rbac import product_description

urlpatterns = [
    path("tsso/", include("dojo.tsso.urls")),
    path("login", LoginView.as_view()),
    path("", lambda _request: HttpResponse("home")),
    path("tsso-rbac/products/<int:product_id>/", product_description),
]
call_command("migrate", verbosity=0)
User = get_user_model()
user = User.objects.create_user("synthetic-user", password="synthetic-local-password")
admin = User.objects.create_superuser("synthetic-admin", password="synthetic-admin-password")
settings.TSSO_SUBJECT_USERS = {"subject-1": user.pk, "admin-subject": admin.pk}
key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
jwk.update(kid="test-key", alg="RS256")


class OIDCFlow(unittest.TestCase):
    def start(self):
        client = Client()
        response = client.get("/tsso/authenticate/", {"next": "https://evil.example.invalid/"})
        self.assertEqual(response.status_code, 302)
        params = {k: v[0] for k, v in parse_qs(urlsplit(response.url).query).items()}
        self.assertEqual(params["code_challenge_method"], "S256")
        self.assertIsNone(client.session["oidc_login_next"])
        return client, params

    def finish(self, changes=None, signing_key=None):
        client, params = self.start()
        claims = {
            "iss": settings.TSSO_ISSUER,
            "aud": "poc",
            "sub": "subject-1",
            "iat": int(time.time()),
            "exp": int(time.time()) + 300,
            "nonce": params["nonce"],
            "groups": ["admin"],
            "is_superuser": True,
        }
        claims.update(changes or {})
        if "preferred_username" not in (changes or {}):
            claims["preferred_username"] = claims["sub"]
        elif claims["preferred_username"] is None:
            claims.pop("preferred_username")
        if claims.get("groups") is None:
            claims.pop("groups", None)
        token = jwt.encode(claims, signing_key or key, algorithm="RS256", headers={"kid": "test-key"})
        with (
            patch(
                "mozilla_django_oidc.auth.requests.post",
                return_value=Mock(status_code=200, json=lambda: {"id_token": token, "access_token": "synthetic-access"}),
            ) as post,
            patch("mozilla_django_oidc.auth.requests.get", return_value=Mock(json=lambda: {"keys": [jwk]})),
        ):
            response = client.get("/tsso/callback/", {"state": params["state"], "code": "synthetic-code"})
        if settings.TSSO_ENABLED:
            self.assertIn("code_verifier", post.call_args.kwargs["data"])
        return client, response, params

    @override_settings(TSSO_AUTO_PROVISION=True, TSSO_AUTO_PROVISION_GROUP="/dojo-users")
    def test_provision_signed_identity_once_and_keep_it_unprivileged(self):
        claims = {
            "sub": "new-subject",
            "groups": ["/dojo-users", "admin"],
            "email": "new-user@example.invalid",
            "email_verified": True,
        }
        client, _, _ = self.finish(claims)
        user_pk = client.session["_auth_user_id"]
        provisioned = User.objects.get(pk=user_pk)
        self.addCleanup(provisioned.delete)
        self.assertFalse(provisioned.has_usable_password())
        self.assertFalse(provisioned.is_staff)
        self.assertFalse(provisioned.is_superuser)
        self.assertFalse(provisioned.groups.exists())
        self.assertFalse(provisioned.user_permissions.exists())
        self.assertEqual(client.get("/").wsgi_request.user.pk, provisioned.pk)

        again, _, _ = self.finish(dict(claims, email="renamed@example.invalid"))
        self.assertEqual(again.session["_auth_user_id"], user_pk)
        self.assertEqual(User.objects.filter(email=claims["email"]).count(), 1)

        for change in (
            {"groups": ["/other"]},
            {"sub": "different-subject"},
            {"sub": "other", "email": "other@example.invalid", "email_verified": False},
        ):
            with self.subTest(change=change):
                denied, _, _ = self.finish(dict(claims, **change))
                self.assertNotIn("_auth_user_id", denied.session)

        with override_settings(TSSO_AUTO_PROVISION=False):
            self.assertFalse(client.get("/").wsgi_request.user.is_authenticated)

    @override_settings(
        TSSO_AUTO_PROVISION=True,
        TSSO_AUTO_PROVISION_GROUP="",
        TSSO_AUTO_PROVISION_EMAIL_ALLOWLIST=frozenset({"email-pilot@example.invalid", "second@example.invalid"}),
    )
    def test_verified_allowlist_without_groups(self):
        claims = {
            "sub": "email-pilot",
            "groups": None,
            "email": " Email-Pilot@Example.Invalid ",
            "email_verified": True,
        }
        for change in (
            {"email": "other@example.invalid"},
            {"email": "email-pilot@example.invalid.evil.invalid"},
            {"email_verified": False},
            {"email_verified": "true"},
            {"email_verified": None},
        ):
            with self.subTest(change=change):
                denied, _, _ = self.finish(dict(claims, **change))
                self.assertNotIn("_auth_user_id", denied.session)
        self.assertFalse(User.objects.filter(email__iexact="email-pilot@example.invalid").exists())

        client, _, _ = self.finish(claims)
        pk = client.session["_auth_user_id"]
        provisioned = User.objects.get(pk=pk)
        self.addCleanup(provisioned.delete)
        self.assertEqual(provisioned.email, "email-pilot@example.invalid")
        self.assertFalse(provisioned.has_usable_password())
        self.assertFalse(provisioned.is_staff or provisioned.is_superuser)
        self.assertFalse(provisioned.groups.exists() or provisioned.user_permissions.exists())
        repeat, _, _ = self.finish(claims)
        self.assertEqual(repeat.session["_auth_user_id"], pk)

        for change in (
            {"sub": "different-person"},
            {"email": "second@example.invalid"},
            {"email_verified": False},
        ):
            with self.subTest(change=change):
                denied, _, _ = self.finish(dict(claims, **change))
                self.assertNotIn("_auth_user_id", denied.session)

        with override_settings(TSSO_AUTO_PROVISION_EMAIL_ALLOWLIST=frozenset({"second@example.invalid"})):
            self.assertFalse(client.get("/").wsgi_request.user.is_authenticated)
            legacy, _, _ = self.finish({"groups": None})
            self.assertEqual(legacy.session["_auth_user_id"], str(user.pk))

    def test_allowlist_configuration_is_explicit_and_fails_closed(self):
        from django.core.exceptions import ImproperlyConfigured

        namespace = {"LOGIN_URL": "/login", "AUTHENTICATION_BACKENDS": (), "LOGIN_EXEMPT_URLS": ()}
        environ = {
            "DD_TSSO_ENABLED": "true",
            "DD_TSSO_ISSUER": "https://idp.example.invalid/realms/poc",
            "DD_TSSO_CLIENT_ID": "poc",
            "DD_TSSO_CLIENT_SECRET": "synthetic-secret",
            "DD_TSSO_AUTO_PROVISION": "true",
        }
        raw = " pilot@Example.Invalid, second@example.invalid "
        target = namespace.copy()
        configure(target, dict(environ, DD_TSSO_AUTO_PROVISION_EMAIL_ALLOWLIST=raw))
        self.assertEqual(
            target["TSSO_AUTO_PROVISION_EMAIL_ALLOWLIST"],
            frozenset({"pilot@example.invalid", "second@example.invalid"}),
        )
        for invalid in (
            {},
            {"DD_TSSO_AUTO_PROVISION_EMAIL_ALLOWLIST": " "},
            {"DD_TSSO_AUTO_PROVISION_EMAIL_ALLOWLIST": "*@example.invalid"},
            {"DD_TSSO_AUTO_PROVISION_EMAIL_ALLOWLIST": "pilot@example.invalid,"},
            {"DD_TSSO_AUTO_PROVISION_EMAIL_ALLOWLIST": raw, "DD_TSSO_AUTO_PROVISION_GROUP": "/dojo"},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ImproperlyConfigured):
                configure(namespace.copy(), dict(environ, **invalid))

    @override_settings(
        TSSO_AUTO_PROVISION=True,
        TSSO_AUTO_PROVISION_GROUP="",
        TSSO_AUTO_PROVISION_EMAIL_ALLOWLIST=frozenset({"optional@example.invalid"}),
    )
    def test_optional_verification_and_non_sensitive_failure_codes(self):
        claims = {"sub": "optional-pilot", "email": "optional@example.invalid", "groups": None}
        with self.assertLogs("dojo.tsso", level="WARNING") as logged:
            denied, _, _ = self.finish(claims)
        self.assertNotIn("_auth_user_id", denied.session)
        self.assertIn("TSSO_EMAIL_UNVERIFIED", " ".join(logged.output))
        self.assertNotIn("optional@example.invalid", " ".join(logged.output))
        with override_settings(TSSO_REQUIRE_EMAIL_VERIFIED=False):
            accepted, _, _ = self.finish(claims)
            account = User.objects.get(pk=accepted.session["_auth_user_id"])
            self.addCleanup(account.delete)
            with self.assertLogs("dojo.tsso", level="WARNING") as logged:
                denied, _, _ = self.finish(dict(claims, sub="different", email="outside@example.invalid"))
            self.assertNotIn("_auth_user_id", denied.session)
            self.assertIn("TSSO_EMAIL_NOT_ALLOWED", " ".join(logged.output))
            self.assertNotIn("outside@example.invalid", " ".join(logged.output))

    def test_domain_policy_configuration_fails_closed(self):
        from django.core.exceptions import ImproperlyConfigured

        target = {"LOGIN_URL": "/login", "AUTHENTICATION_BACKENDS": (), "LOGIN_EXEMPT_URLS": ()}
        environ = {
            "DD_TSSO_ENABLED": "true",
            "DD_TSSO_ISSUER": "https://idp.example.invalid/realms/poc",
            "DD_TSSO_CLIENT_ID": "poc",
            "DD_TSSO_CLIENT_SECRET": "synthetic-secret",
            "DD_TSSO_AUTO_PROVISION": "true",
            "DD_TSSO_AUTO_PROVISION_EMAIL_DOMAIN": " Company.Example ",
        }
        configure(target, environ)
        self.assertEqual(target["TSSO_AUTO_PROVISION_EMAIL_DOMAIN"], "company.example")
        for changes in (
            {"DD_TSSO_AUTO_PROVISION_EMAIL_DOMAIN": ""},
            {"DD_TSSO_AUTO_PROVISION_EMAIL_DOMAIN": "*.company.example"},
            {"DD_TSSO_AUTO_PROVISION_EMAIL_DOMAIN": "company.example."},
            {"DD_TSSO_AUTO_PROVISION_EMAIL_DOMAIN": "company.example,other.example"},
            {"DD_TSSO_AUTO_PROVISION_EMAIL_ALLOWLIST": "test@company.example"},
            {"DD_TSSO_AUTO_PROVISION_GROUP": "/team"},
            {"DD_TSSO_REQUIRE_EMAIL_VERIFIED": "invalid"},
        ):
            with self.subTest(changes=changes), self.assertRaises(ImproperlyConfigured):
                configure(dict(target), dict(environ, **changes))

    @override_settings(TSSO_AUTO_PROVISION=True, TSSO_AUTO_PROVISION_EMAIL_DOMAIN="company.example", TSSO_DEBUG=True)
    def test_exact_domain_login_without_groups(self):
        claims = {"sub": "domain-pilot", "email": "New@Company.Example", "email_verified": True, "groups": None}
        with self.assertLogs("dojo.tsso.backend", level="INFO") as logs:
            client, _, _ = self.finish(claims)
        summary = json.loads(logs.output[0].partition("TSSO_DEBUG_CLAIMS ")[2])
        self.assertIs(summary["email_domain_matches"], True)
        self.assertNotIn("company.example", " ".join(logs.output))
        provisioned = User.objects.get(pk=client.session["_auth_user_id"])
        self.addCleanup(provisioned.delete)
        self.assertFalse(provisioned.is_staff or provisioned.is_superuser)
        self.assertFalse(provisioned.groups.exists() or provisioned.user_permissions.exists())
        self.assertFalse(provisioned.has_usable_password())
        for index, (changes, reason) in enumerate((
            ({"email": "new@sub.company.example"}, "TSSO_EMAIL_DOMAIN_NOT_ALLOWED"),
            ({"email": "new@company.example.test"}, "TSSO_EMAIL_DOMAIN_NOT_ALLOWED"),
            ({"email": "new@notcompany.example"}, "TSSO_EMAIL_DOMAIN_NOT_ALLOWED"),
            ({"email_verified": False}, "TSSO_EMAIL_UNVERIFIED"),
            ({"email_verified": None}, "TSSO_EMAIL_UNVERIFIED"),
            ({"email": None}, "TSSO_EMAIL_INVALID"),
            ({"email": "new@company.example"}, "TSSO_ACCOUNT_CONFLICT"),
        )):
            with self.subTest(changes=changes), self.assertLogs("dojo.tsso.backend", level="WARNING") as denied_logs:
                denied, _, _ = self.finish(dict(claims, sub=f"domain-denied-{index}", **changes))
                self.assertNotIn("_auth_user_id", denied.session)
                self.assertIn(reason, denied_logs.output[-1])
        with override_settings(TSSO_AUTO_PROVISION_EMAIL_DOMAIN="changed.example"):
            self.assertFalse(client.get("/").wsgi_request.user.is_authenticated)

    @override_settings(TSSO_AUTO_PROVISION=True, TSSO_AUTO_PROVISION_EMAIL_DOMAIN="company.example")
    def test_manual_mapping_does_not_override_domain_policy(self):
        denied, _, _ = self.finish({"email": "manual@outside.example", "email_verified": True})
        self.assertNotIn("_auth_user_id", denied.session)
        manual = User.objects.create_user("manual-domain", email="manual@company.example")
        self.addCleanup(manual.delete)
        with override_settings(TSSO_SUBJECT_USERS={"subject-1": manual.pk}):
            client, _, _ = self.finish({"email": manual.email, "email_verified": True, "groups": None})
            self.assertEqual(client.get("/").wsgi_request.user.pk, manual.pk)
            with override_settings(TSSO_AUTO_PROVISION_EMAIL_DOMAIN="changed.example"):
                self.assertFalse(client.get("/").wsgi_request.user.is_authenticated)

    def test_domain_mode_can_disable_email_verified_without_disabling_domain(self):
        target = {"LOGIN_URL": "/login", "AUTHENTICATION_BACKENDS": (), "LOGIN_EXEMPT_URLS": ()}
        configure(target, {
            "DD_TSSO_ENABLED": "true",
            "DD_TSSO_ISSUER": settings.TSSO_ISSUER,
            "DD_TSSO_CLIENT_ID": "poc",
            "DD_TSSO_CLIENT_SECRET": "synthetic-secret",
            "DD_TSSO_AUTO_PROVISION": "true",
            "DD_TSSO_AUTO_PROVISION_EMAIL_DOMAIN": "company.example",
            "DD_TSSO_REQUIRE_EMAIL_VERIFIED": "false",
        })
        self.assertIs(target["TSSO_REQUIRE_EMAIL_VERIFIED"], False)
        with override_settings(**target):
            for index, verification in enumerate(({}, {"email_verified": False})):
                claims = {"sub": f"optional-domain-{index}", "email": f"optional-{index}@company.example", "groups": None}
                client, _, _ = self.finish(dict(claims, **verification))
                account = User.objects.get(pk=client.session["_auth_user_id"])
                self.addCleanup(account.delete)
                self.assertEqual(client.get("/").wsgi_request.user.pk, account.pk)
                self.assertFalse(account.is_staff or account.is_superuser or account.groups.exists())
            for changes, reason in (
                ({"email": "new@other.example"}, "TSSO_EMAIL_DOMAIN_NOT_ALLOWED"),
                ({"email": "new@sub.company.example"}, "TSSO_EMAIL_DOMAIN_NOT_ALLOWED"),
                ({"email": None}, "TSSO_EMAIL_INVALID"),
            ):
                with self.subTest(changes=changes), self.assertLogs("dojo.tsso.backend", level="WARNING") as denied_logs:
                    denied, _, _ = self.finish(dict(claims, **changes))
                    self.assertNotIn("_auth_user_id", denied.session)
                    self.assertIn(reason, denied_logs.output[-1])

    def test_nt_username_ascii_and_length_boundaries(self):
        from dojo.tsso.config import normalize_preferred_username

        self.assertEqual(normalize_preferred_username("A"), "a")
        self.assertEqual(normalize_preferred_username("A" * 64), "a" * 64)
        self.assertIsNone(normalize_preferred_username("A" * 65))
        self.assertIsNone(normalize_preferred_username(chr(0x212A)))
        self.assertIsNone(normalize_preferred_username("a\\n"))

    def test_profile_scope_flag(self):
        base = {"LOGIN_URL": "/login", "AUTHENTICATION_BACKENDS": (), "LOGIN_EXEMPT_URLS": ()}
        environ = {
            "DD_TSSO_ENABLED": "true",
            "DD_TSSO_ISSUER": settings.TSSO_ISSUER,
            "DD_TSSO_CLIENT_ID": "poc",
            "DD_TSSO_CLIENT_SECRET": "synthetic-secret",
            "DD_TSSO_AUTO_PROVISION": "true",
            "DD_TSSO_AUTO_PROVISION_EMAIL_DOMAIN": "company.example",
        }
        configure(base, environ)
        self.assertEqual(base["OIDC_RP_SCOPES"], "openid email")
        configure(base, dict(environ, DD_TSSO_REQUEST_PROFILE_SCOPE="true"))
        with override_settings(**base):
            _, params = self.start()
            self.assertEqual(params["scope"], "openid email profile")

    @override_settings(TSSO_AUTO_PROVISION=True, TSSO_AUTO_PROVISION_EMAIL_DOMAIN="company.example", TSSO_DEBUG=True)
    def test_new_username_is_nt_claim_without_linking_existing_users(self):
        from dojo.tsso.models import TSSOIdentity

        claims = {
            "sub": "human-username-subject",
            "email": "Jane.Doe+Lab@Company.Example",
            "email_verified": True,
            "groups": None,
            "preferred_username": "Jane.Doe_Lab-01",
        }
        with self.assertLogs("dojo.tsso.backend", level="INFO") as valid_logs:
            client, _, _ = self.finish(claims)
        summary = json.loads(valid_logs.output[0].partition("TSSO_DEBUG_CLAIMS ")[2])
        self.assertEqual(summary["preferred_username"], "present")
        self.assertNotIn("jane.doe_lab-01", " ".join(valid_logs.output).lower())
        new_user = User.objects.get(pk=client.session["_auth_user_id"])
        self.addCleanup(new_user.delete)
        self.assertEqual(new_user.username, "jane.doe_lab-01")
        self.assertFalse(new_user.is_staff or new_user.is_superuser or new_user.has_usable_password())
        returning, _, _ = self.finish(claims)
        self.assertEqual(returning.session["_auth_user_id"], str(new_user.pk))

        existing = User.objects.create_user("Occupied", email="existing@other.example")
        self.addCleanup(existing.delete)
        with self.assertLogs("dojo.tsso.backend", level="WARNING") as logs:
            denied, _, _ = self.finish(dict(claims, sub="occupied-subject", preferred_username="OCCUPIED", email="other@company.example"))
        self.assertNotIn("_auth_user_id", denied.session)
        self.assertIn("TSSO_ACCOUNT_CONFLICT", logs.output[-1])
        self.assertFalse(TSSOIdentity.objects.filter(user=existing).exists())
        self.assertFalse(User.objects.filter(email="other@company.example").exists())

        legacy = User.objects.create_user("tsso-legacy-hash", email="legacy@company.example")
        self.addCleanup(legacy.delete)
        TSSOIdentity.objects.create(user=legacy, subject="legacy-subject", issuer=settings.TSSO_ISSUER)
        old, _, _ = self.finish(dict(claims, sub="legacy-subject", email=legacy.email, preferred_username=None))
        self.assertEqual(old.session["_auth_user_id"], str(legacy.pk))
        legacy.refresh_from_db()
        self.assertEqual(legacy.username, "tsso-legacy-hash")

        for value in (None, "", "x+y", "corp\\\\jane", " jane", "jane@example.com", "x" * 65, 123):
            with self.subTest(value=value), self.assertLogs("dojo.tsso.backend", level="INFO") as logs:
                denied, _, _ = self.finish(dict(claims, sub="invalid-name", email="valid@company.example",
                                                preferred_username=value))
                self.assertNotIn("_auth_user_id", denied.session)
                self.assertIn("TSSO_USERNAME_INVALID", logs.output[-1])
                summary = json.loads(logs.output[0].partition("TSSO_DEBUG_CLAIMS ")[2])
                self.assertEqual(summary["preferred_username"], "missing" if value is None else "invalid")
        self.assertFalse(User.objects.filter(email="valid@company.example").exists())

    def test_debug_claim_summary_is_opt_in_and_does_not_log_values(self):
        claims = {
            "email": "private-pilot@example.invalid",
            "email_verified": "true",
            "groups": ["/private-team"],
            "preferred_username": "private-username",
            "custom-private-field": "custom-private-value",
        }
        with self.assertNoLogs("dojo.tsso.backend", level="INFO"):
            self.finish(claims)

        with override_settings(TSSO_DEBUG=True), self.assertLogs("dojo.tsso.backend", level="INFO") as captured:
            client, _, _ = self.finish(claims)
        self.assertEqual(client.session["_auth_user_id"], str(user.pk))
        summaries = [line.partition("TSSO_DEBUG_CLAIMS ")[2] for line in captured.output]
        self.assertEqual(len(summaries), 1)
        summary = json.loads(summaries[0])
        self.assertEqual(summary["source"], "id_token")
        self.assertEqual(summary["email"], "present")
        self.assertEqual(summary["groups"], "present")
        self.assertEqual(summary["email_verified"], "invalid_type")
        for private in (
            "private-pilot", "private-team", "private-username", "subject-1",
            "custom-private-field", "custom-private-value", "synthetic-access",
        ):
            self.assertNotIn(private, summaries[0])

        with override_settings(TSSO_DEBUG=True), self.assertLogs("dojo.tsso.backend", level="INFO") as invalid:
            denied, _, _ = self.finish(dict(claims, nonce="wrong"))
        self.assertNotIn("_auth_user_id", denied.session)
        self.assertNotIn("TSSO_DEBUG_CLAIMS", " ".join(invalid.output))

        with override_settings(TSSO_DEBUG=True), self.assertLogs("dojo.tsso.backend", level="INFO") as missing:
            self.finish({"groups": None})
        summary = json.loads(missing.output[0].partition("TSSO_DEBUG_CLAIMS ")[2])
        self.assertEqual(summary["groups"], "missing")
        self.assertEqual(summary["email"], "missing")
        self.assertEqual(summary["email_verified"], "missing")

    def test_signed_callback_login_preserves_identity_and_privileges(self):
        client, response, _ = self.finish()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(client.session["_auth_user_id"], str(user.pk))
        self.assertGreaterEqual(client.session.get_expiry_age(), 895)
        self.assertLessEqual(client.session.get_expiry_age(), 900)
        user.refresh_from_db()
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertEqual(User.objects.count(), 2)
        self.assertNotIn("oidc_access_token", client.session)
        self.assertNotIn("oidc_id_token", client.session)

    def test_invalid_claims_denied(self):
        for changes in (
            {"iss": "https://wrong.invalid"},
            {"aud": "wrong"},
            {"exp": 1},
            {"nonce": "wrong"},
            {"sub": "unknown"},
            {"sub": "admin-subject"},
            {"aud": ["poc", "other"]},
            {"azp": "other"},
            {"sub": ""},
        ):
            with self.subTest(changes=changes):
                client, response, _ = self.finish(changes)
                self.assertNotIn("_auth_user_id", client.session)
                self.assertEqual(response.url, "/login")

    def test_invalid_signature_denied(self):
        client, _, _ = self.finish(signing_key=rsa.generate_private_key(public_exponent=65537, key_size=2048))
        self.assertNotIn("_auth_user_id", client.session)

    def test_missing_required_claim_denied(self):
        from dojo.tsso.backend import TSSOBackend

        with self.assertRaises(jwt.MissingRequiredClaimError):
            TSSOBackend().get_payload_data(
                jwt.encode({"iss": settings.TSSO_ISSUER}, key, algorithm="RS256"), key.public_key(),
            )

    def test_wrong_state_and_replay_denied(self):
        client, params = self.start()
        self.assertEqual(client.get("/tsso/callback/", {"state": "wrong", "code": "code"}).status_code, 400)
        client, _, params = self.finish()
        self.assertEqual(client.get("/tsso/callback/", {"state": params["state"], "code": "code"}).status_code, 400)

    def test_expired_state_denied(self):
        client, params = self.start()
        session = client.session
        session["oidc_states"][params["state"]]["added_on"] = 1
        session.save()
        self.assertEqual(client.get("/tsso/callback/", {"state": params["state"], "code": "code"}).url, "/login")
        self.assertNotIn("_auth_user_id", client.session)

    def test_idp_error_and_timeout_denied(self):
        from requests.exceptions import Timeout

        client, params = self.start()
        self.assertEqual(
            client.get("/tsso/callback/", {"error": "access_denied", "state": params["state"]}).url, "/login",
        )
        client, params = self.start()
        with patch("mozilla_django_oidc.auth.requests.post", side_effect=Timeout):
            self.assertEqual(client.get("/tsso/callback/", {"code": "code", "state": params["state"]}).url, "/login")
        self.assertNotIn("_auth_user_id", client.session)

    def test_disabled_and_inactive_denied(self):
        with override_settings(TSSO_ENABLED=False):
            client, _, _ = self.finish()
            self.assertNotIn("_auth_user_id", client.session)

    def test_local_user_and_admin_login_http(self):
        for name, password in [
            ("synthetic-user", "synthetic-local-password"),
            ("synthetic-admin", "synthetic-admin-password"),
        ]:
            client = Client()
            response = client.post("/login", {"username": name, "password": password})
            self.assertEqual(response.status_code, 302)
            self.assertIn("_auth_user_id", client.session)

    def test_removed_binding_and_inactive_session_revoked(self):
        client, _, _ = self.finish()
        with override_settings(TSSO_SUBJECT_USERS={}):
            self.assertFalse(client.get("/").wsgi_request.user.is_authenticated)
        user.is_active = False
        user.save(update_fields=["is_active"])
        try:
            client, _, _ = self.finish()
            self.assertNotIn("_auth_user_id", client.session)
        finally:
            user.is_active = True
            user.save(update_fields=["is_active"])

    def test_invalid_configuration_denied(self):
        from django.core.exceptions import ImproperlyConfigured

        for issuer in ("", "http://idp.invalid", "https://user:pass@idp.invalid", "https://idp.invalid?x=1"):
            with self.assertRaises(ImproperlyConfigured):
                configure({}, {"DD_TSSO_ENABLED": "true", "DD_TSSO_ISSUER": issuer})

    def test_existing_groups_and_permissions_preserved(self):
        from django.contrib.auth.models import Group, Permission

        group = Group.objects.create(name="synthetic-manual-group")
        permission = Permission.objects.first()
        user.groups.add(group)
        user.user_permissions.add(permission)
        before = (
            set(user.groups.values_list("pk", flat=True)),
            set(user.user_permissions.values_list("pk", flat=True)),
        )
        self.finish()
        self.assertEqual(
            before,
            (set(user.groups.values_list("pk", flat=True)), set(user.user_permissions.values_list("pk", flat=True))),
        )

    def test_default_off_configuration(self):
        config = {}
        configure(config, {})
        self.assertEqual(config, {"TSSO_ENABLED": False})


class SyntheticProduct:
    pk = 101
    description = "synthetic description"

    def save(self, **kwargs):
        self.saved = True


class ProductSurface(unittest.TestCase):
    def setUp(self):
        self.product = SyntheticProduct()
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(user, backend="django.contrib.auth.backends.ModelBackend")
        self.scope = patch("dojo.tsso.rbac.scoped_products")
        factory = self.scope.start()
        self.query = Mock(spec=["get", "model"])
        factory.return_value = self.query
        self.query.get.return_value = self.product
        self.addCleanup(self.scope.stop)
        self.options = override_settings(TSSO_RBAC_POC_ENABLED=True, TSSO_PRODUCT_ROLES={(user.pk, 101): "Viewer"})
        self.options.enable()
        self.addCleanup(self.options.disable)

    def test_viewer_ui_and_api_read_but_no_write(self):
        self.assertContainsText(self.client.get("/tsso-rbac/products/101/"), b"Viewer")
        response = self.client.get("/tsso-rbac/products/101/", HTTP_ACCEPT="application/json")
        self.assertEqual(response.json()["description"], self.product.description)
        csrf = self.client.cookies["csrftoken"].value
        for method in ("post", "patch"):
            response = getattr(self.client, method)(
                "/tsso-rbac/products/101/",
                data=json.dumps({"description": "changed"}),
                content_type="application/json",
                HTTP_X_CSRFTOKEN=csrf,
            )
            self.assertEqual(response.status_code, 403)
        self.assertFalse(hasattr(self.product, "saved"))

    def assertContainsText(self, response, text):
        self.assertEqual(response.status_code, 200)
        self.assertIn(text, response.content)

    def test_unassigned_cross_product_and_removed_role_denied(self):
        self.assertEqual(self.client.get("/tsso-rbac/products/202/").status_code, 403)
        with override_settings(TSSO_PRODUCT_ROLES={}):
            self.assertEqual(self.client.get("/tsso-rbac/products/101/").status_code, 403)
        self.query.get.assert_not_called()

    def test_editor_ui_and_api_write_require_csrf(self):
        with override_settings(TSSO_PRODUCT_ROLES={(user.pk, 101): "Editor"}):
            self.assertContainsText(self.client.get("/tsso-rbac/products/101/"), b"textarea")
            csrf = self.client.cookies["csrftoken"].value
            self.assertEqual(
                self.client.patch(
                    "/tsso-rbac/products/101/", data='{"description":"bad"}', content_type="application/json",
                ).status_code,
                403,
            )
            self.assertEqual(
                self.client.post(
                    "/tsso-rbac/products/101/", {"description": "from UI"}, HTTP_X_CSRFTOKEN=csrf,
                ).status_code,
                200,
            )
            response = self.client.patch(
                "/tsso-rbac/products/101/",
                data='{"description":"from API"}',
                content_type="application/json",
                HTTP_X_CSRFTOKEN=csrf,
            )
            self.assertEqual(response.json()["description"], "from API")

    def test_scope_still_required_even_with_role(self):
        class MissingError(Exception):
            pass

        self.query.model.DoesNotExist = MissingError
        self.query.get.side_effect = MissingError
        self.assertEqual(self.client.get("/tsso-rbac/products/101/").status_code, 404)

    def test_disabled_and_anonymous_denied(self):
        with override_settings(TSSO_RBAC_POC_ENABLED=False):
            self.assertEqual(self.client.get("/tsso-rbac/products/101/").status_code, 404)
        self.assertEqual(Client().get("/tsso-rbac/products/101/").status_code, 403)


if __name__ == "__main__":
    unittest.main(verbosity=2)
