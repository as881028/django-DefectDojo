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
    "INSTALLED_APPS": ["django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions"],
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
