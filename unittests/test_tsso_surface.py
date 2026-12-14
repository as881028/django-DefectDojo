"""Full Dojo model/scope tests; run with the repository Docker test wrapper."""

from django.test import Client, override_settings
from django.urls import include, path
from rest_framework.test import APIClient

from dojo.models import Dojo_User, Product, Product_Type
from dojo.tsso.rbac import product_description
from unittests.dojo_test_case import DojoTestCase

urlpatterns = [path("tsso-rbac/products/<int:product_id>/", product_description), path("", include("dojo.urls"))]


@override_settings(ROOT_URLCONF=__name__, TSSO_RBAC_POC_ENABLED=True, TSSO_WRITE_GUARD_ENABLED=False)
class TestTSSOProductSurface(DojoTestCase):
    @classmethod
    def setUpTestData(cls):
        cls.kind = Product_Type.objects.create(name="synthetic-tsso-type")
        cls.a = Product.objects.create(name="synthetic-tsso-a", description="before", prod_type=cls.kind)
        cls.b = Product.objects.create(name="synthetic-tsso-b", description="before", prod_type=cls.kind)
        cls.user = Dojo_User.objects.create(username="synthetic-tsso-user", is_active=True)
        cls.a.authorized_users.add(cls.user)

    def test_viewer_and_cross_product(self):
        self.client.force_login(self.user)
        with override_settings(
            TSSO_PRODUCT_ROLES={(self.user.pk, self.a.pk): "Viewer", (self.user.pk, self.b.pk): "Viewer"},
        ):
            self.assertEqual(self.client.get(f"/tsso-rbac/products/{self.a.pk}/").status_code, 200)
            self.assertEqual(
                self.client.post(f"/tsso-rbac/products/{self.a.pk}/", {"description": "bad"}).status_code,
                403,
            )
            self.assertEqual(self.client.get(f"/tsso-rbac/products/{self.b.pk}/").status_code, 404)
            self.a.refresh_from_db()
            self.assertEqual(self.a.description, "before")

    def test_editor_writes_existing_authorized_product(self):
        self.client.force_login(self.user)
        with override_settings(TSSO_PRODUCT_ROLES={(self.user.pk, self.a.pk): "Editor"}):
            self.assertEqual(
                self.client.post(f"/tsso-rbac/products/{self.a.pk}/", {"description": "after"}).status_code,
                200,
            )
            self.a.refresh_from_db()
            self.assertEqual(self.a.description, "after")
            self.assertTrue(self.a.authorized_users.filter(pk=self.user.pk).exists())

    def test_unassigned_denied(self):
        self.client.force_login(self.user)
        with override_settings(TSSO_PRODUCT_ROLES={}):
            self.assertEqual(self.client.get(f"/tsso-rbac/products/{self.a.pk}/").status_code, 403)

    def test_json_patch_viewer_editor_and_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        url = f"/tsso-rbac/products/{self.a.pk}/"
        with override_settings(TSSO_PRODUCT_ROLES={(self.user.pk, self.a.pk): "Editor"}):
            self.assertEqual(client.get(url).status_code, 200)
            self.assertEqual(
                client.patch(url, '{"description":"blocked"}', content_type="application/json").status_code, 403,
            )
            token = client.cookies["csrftoken"].value
            response = client.patch(
                url, '{"description":"synthetic-json"}', content_type="application/json", HTTP_X_CSRFTOKEN=token,
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["description"], "synthetic-json")
        with override_settings(TSSO_PRODUCT_ROLES={(self.user.pk, self.a.pk): "Viewer"}):
            response = client.patch(
                url, '{"description":"blocked"}', content_type="application/json", HTTP_X_CSRFTOKEN=token,
            )
            self.assertEqual(response.status_code, 403)
            self.a.refresh_from_db()
            self.assertEqual(self.a.description, "synthetic-json")

    def test_disabled_write_guard_preserves_legacy_api_behavior(self):
        # Compatibility: without opt-in enrollment, prototype roles do not restrict legacy API.
        client = APIClient()
        client.force_authenticate(self.user)
        with override_settings(TSSO_PRODUCT_ROLES={(self.user.pk, self.a.pk): "Viewer"}):
            response = client.patch(
                f"/api/v2/products/{self.a.pk}/", {"description": "legacy-write-still-allowed"}, format="json",
            )
            self.assertEqual(response.status_code, 200)
            self.a.refresh_from_db()
            self.assertEqual(self.a.description, "legacy-write-still-allowed")
            self.assertEqual(client.get(f"/api/v2/products/{self.b.pk}/").status_code, 404)
