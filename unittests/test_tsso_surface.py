"""Full Dojo model/scope tests; run with the repository Docker test wrapper."""

from django.test import override_settings
from django.urls import path

from dojo.models import Dojo_User, Product, Product_Type
from dojo.tsso.rbac import product_description
from unittests.dojo_test_case import DojoTestCase

urlpatterns = [path("tsso-rbac/products/<int:product_id>/", product_description)]


@override_settings(ROOT_URLCONF=__name__, TSSO_RBAC_POC_ENABLED=True)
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
                self.client.post(f"/tsso-rbac/products/{self.a.pk}/", {"description": "bad"}).status_code, 403,
            )
            self.assertEqual(self.client.get(f"/tsso-rbac/products/{self.b.pk}/").status_code, 404)
            self.a.refresh_from_db()
            self.assertEqual(self.a.description, "before")

    def test_editor_writes_existing_authorized_product(self):
        self.client.force_login(self.user)
        with override_settings(TSSO_PRODUCT_ROLES={(self.user.pk, self.a.pk): "Editor"}):
            self.assertEqual(
                self.client.post(f"/tsso-rbac/products/{self.a.pk}/", {"description": "after"}).status_code, 200,
            )
            self.a.refresh_from_db()
            self.assertEqual(self.a.description, "after")
            self.assertTrue(self.a.authorized_users.filter(pk=self.user.pk).exists())

    def test_unassigned_denied(self):
        self.client.force_login(self.user)
        with override_settings(TSSO_PRODUCT_ROLES={}):
            self.assertEqual(self.client.get(f"/tsso-rbac/products/{self.a.pk}/").status_code, 403)
