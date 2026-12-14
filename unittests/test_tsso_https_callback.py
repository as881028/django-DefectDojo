# Synthetic credentials belong only to this isolated test IdP.
# ruff: noqa: S106
"""
Full Dojo/PostgreSQL callback tests with a real loopback HTTPS test IdP.

Synthetic IdP only: this does not establish company Keycloak compatibility.
"""

import base64
import hashlib
import json
import ssl
import tempfile
import threading
import time
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import jwt
import requests
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from django.conf import settings
from django.test import Client, override_settings
from django.urls import include, path
from mozilla_django_oidc.views import OIDCAuthenticationRequestView

from dojo.models import Dojo_User, Product, Product_Type
from dojo.tsso.urls import CallbackView
from unittests.dojo_test_case import DojoTestCase

urlpatterns = [
    path("tsso/authenticate/", OIDCAuthenticationRequestView.as_view(), name="oidc_authentication_init"),
    path("tsso/callback/", CallbackView.as_view(), name="oidc_authentication_callback"),
    path("", include("dojo.urls")),
]


class TestTSSOHTTPSCallback(DojoTestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = Dojo_User.objects.create_user("synthetic-https-user", password="synthetic-password")
        cls.admin = Dojo_User.objects.create_superuser("synthetic-https-admin", password="synthetic-password")
        cls.kind = Product_Type.objects.create(name="synthetic-https-type")
        cls.product = Product.objects.create(name="synthetic-https-product", description="before", prod_type=cls.kind)
        cls.product.authorized_users.add(cls.user)

    def setUp(self):
        super().setUp()
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        self.jwk.update(kid="synthetic-key", alg="RS256")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(self.key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(datetime.now(UTC) - timedelta(minutes=1))
            .not_valid_after(datetime.now(UTC) + timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
            .sign(self.key, hashes.SHA256())
        )
        cert_path = Path(self.tmp.name) / "cert.pem"
        key_path = Path(self.tmp.name) / "key.pem"
        cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        key_path.write_bytes(
            self.key.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
            ),
        )
        owner = self
        self.codes = {}
        self.changes = {}
        self.exchanges = 0

        class IdP(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def send_json(self, value, status=200):
                body = json.dumps(value).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path.startswith("/auth?"):
                    params = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
                    code = str(len(owner.codes) + 1)
                    owner.codes[code] = params
                    self.send_response(302)
                    self.send_header("Location", params["redirect_uri"] + "?code=" + code + "&state=" + params["state"])
                    self.end_headers()
                elif self.path == "/certs":
                    self.send_json({"keys": [owner.jwk]})
                else:
                    self.send_json({}, 404)

            def do_POST(self):
                values = {
                    k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode()).items()
                }
                params = owner.codes.pop(values.get("code"), None)
                challenge = (
                    base64.urlsafe_b64encode(hashlib.sha256(values.get("code_verifier", "").encode()).digest())
                    .rstrip(b"=")
                    .decode()
                )
                if (
                    not params
                    or challenge != params["code_challenge"]
                    or values.get("client_secret") != "synthetic-secret"
                ):
                    self.send_json({"error": "invalid_grant"}, 400)
                    return
                owner.exchanges += 1
                claims = {
                    "iss": owner.issuer,
                    "aud": "synthetic-client",
                    "sub": "synthetic-sub",
                    "iat": int(time.time()),
                    "exp": int(time.time()) + 300,
                    "nonce": params["nonce"],
                    "groups": ["admin"],
                    "is_superuser": True,
                }
                claims.update(owner.changes)
                token = jwt.encode(claims, owner.key, algorithm="RS256", headers={"kid": "synthetic-key"})
                self.send_json({"id_token": token, "access_token": "synthetic-access"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), IdP)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert_path, key_path)
        self.server.socket = tls.wrap_socket(self.server.socket, server_side=True)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.issuer = f"https://localhost:{self.server.server_port}"
        self.cert_path = str(cert_path)
        self.override = override_settings(
            ROOT_URLCONF=__name__,
            TSSO_ENABLED=True,
            TSSO_ISSUER=self.issuer,
            TSSO_SUBJECT_USERS={"synthetic-sub": self.user.pk},
            AUTHENTICATION_BACKENDS=tuple(
                dict.fromkeys((*settings.AUTHENTICATION_BACKENDS, "dojo.tsso.backend.TSSOBackend")),
            ),
            LOGIN_EXEMPT_URLS=(*settings.LOGIN_EXEMPT_URLS, r"^tsso/(authenticate|callback)/$"),
            OIDC_RP_CLIENT_ID="synthetic-client",
            OIDC_RP_CLIENT_SECRET="synthetic-secret",
            OIDC_RP_SIGN_ALGO="RS256",
            OIDC_RP_SCOPES="openid",
            OIDC_USE_PKCE=True,
            OIDC_PKCE_CODE_CHALLENGE_METHOD="S256",
            OIDC_USE_NONCE=True,
            OIDC_OP_AUTHORIZATION_ENDPOINT=self.issuer + "/auth",
            OIDC_OP_TOKEN_ENDPOINT=self.issuer + "/token",
            OIDC_OP_JWKS_ENDPOINT=self.issuer + "/certs",
            OIDC_OP_USER_ENDPOINT=self.issuer + "/userinfo",
            OIDC_VERIFY_SSL=self.cert_path,
            OIDC_TIMEOUT=5,
            OIDC_CREATE_USER=False,
            LOGIN_REDIRECT_URL_FAILURE="/login",
            LOGIN_REDIRECT_URL="/",
        )
        self.override.enable()
        self.addCleanup(self.override.disable)

    def flow(self, changes=None):
        self.changes = changes or {}
        client = Client()
        response = client.get("/tsso/authenticate/")
        self.assertEqual(response.status_code, 302)
        auth = requests.get(response.url, verify=self.cert_path, allow_redirects=False, timeout=5)
        self.assertEqual(auth.status_code, 302)
        callback = urlsplit(auth.headers["Location"])
        response = client.get(callback.path + "?" + callback.query)
        return client, response

    def test_callback_real_https_preserves_privileges_and_membership(self):
        client, response = self.flow()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(client.session["_auth_user_id"], str(self.user.pk))
        self.assertEqual(self.exchanges, 1)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_staff)
        self.assertFalse(self.user.is_superuser)
        self.assertTrue(self.product.authorized_users.filter(pk=self.user.pk).exists())

    @override_settings(
        TSSO_AUTO_PROVISION=True,
        TSSO_AUTO_PROVISION_GROUP="",
        TSSO_AUTO_PROVISION_EMAIL_ALLOWLIST=frozenset({"first-login@example.invalid"}),
    )
    def test_auto_provisioned_login_cannot_see_unassigned_products(self):
        client, _ = self.flow(
            {
                "sub": "first-login",
                "email": "first-login@example.invalid",
                "preferred_username": "NT_First.Login",
                "email_verified": True,
            },
        )
        provisioned = Dojo_User.objects.get(pk=client.session["_auth_user_id"])
        self.assertEqual(provisioned.username, "nt_first.login")
        self.assertFalse(provisioned.has_usable_password())
        self.assertFalse(provisioned.is_staff)
        self.assertFalse(provisioned.is_superuser)
        response = client.get("/api/v2/products/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 0)
        self.assertEqual(client.get(f"/api/v2/products/{self.product.pk}/").status_code, 404)

    def test_bad_audience_nonce_and_unknown_subject_fail_closed(self):
        for changes in ({"aud": "wrong"}, {"nonce": "wrong"}, {"sub": "unknown"}):
            with self.subTest(changes=changes):
                client, response = self.flow(changes)
                self.assertNotIn("_auth_user_id", client.session)
                self.assertEqual(response.url, "/login")

    def test_original_local_login_user_and_admin(self):
        for user in (self.user, self.admin):
            client = Client()
            response = client.post("/login", {"username": user.username, "password": "synthetic-password"})
            self.assertEqual(response.status_code, 302)
            self.assertEqual(client.session["_auth_user_id"], str(user.pk))

    def test_login_primary_action_starts_oidc_and_local_fallback_remains(self):
        client = Client()
        response = client.get("/login")
        self.assertContains(response, 'action="/tsso/authenticate/"')
        self.assertContains(response, "<details")
        self.assertContains(response, 'name="password"')
        self.assertEqual(client.get("/tsso/authenticate/").status_code, 302)

    def test_disabled_oidc_login_has_no_sso_action(self):
        with override_settings(TSSO_ENABLED=False):
            response = Client().get("/login")
            self.assertNotContains(response, 'action="/tsso/authenticate/"')
            self.assertNotContains(response, "<details")
            self.assertContains(response, 'name="password"')
