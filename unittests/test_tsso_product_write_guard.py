"""Real product UI/API regression tests for opt-in managed product roles."""
from django.test import override_settings
from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from dojo.authorization.authorization import user_has_permission
from dojo.models import Dojo_User, Product, Product_Type
from unittests.dojo_test_case import DojoTestCase


@override_settings(TSSO_WRITE_GUARD_ENABLED=True)
class TestManagedProductWrites(DojoTestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = Dojo_User.objects.create_user("synthetic-managed")
        cls.legacy = Dojo_User.objects.create_user("synthetic-legacy")
        cls.staff = Dojo_User.objects.create_user("synthetic-staff", is_staff=True)
        cls.admin = Dojo_User.objects.create_user("synthetic-admin", is_superuser=True)
        cls.kind = Product_Type.objects.create(name="synthetic-guard-type")
        cls.other_kind = Product_Type.objects.create(name="synthetic-other-type")
        cls.a = Product.objects.create(name="synthetic-guard-a", description="before", prod_type=cls.kind)
        cls.b = Product.objects.create(name="synthetic-guard-b", description="before", prod_type=cls.kind)
        cls.c = Product.objects.create(name="synthetic-guard-c", description="before", prod_type=cls.other_kind)
        for product in (cls.a, cls.b):
            product.authorized_users.add(cls.user, cls.legacy)
        cls.other_kind.authorized_users.add(cls.user)
        cls.token = Token.objects.create(user=cls.user)

    def setUp(self):
        super().setUp()
        self.policy = override_settings(TSSO_WRITE_GUARD_USERS=frozenset({self.user.pk}), TSSO_PRODUCT_ROLES={(self.user.pk, self.a.pk): "Viewer"})
        self.policy.enable()
        self.addCleanup(self.policy.disable)
        self.api = APIClient()
        self.api.credentials(HTTP_AUTHORIZATION="Token " + self.token.key)
        self.client.force_login(self.user)

    def url(self, product):
        return f"/api/v2/products/{product.pk}/"

    def payload(self, product, description="after", kind=None):
        return {"name": product.name, "description": description, "prod_type": (kind or product.prod_type).pk, "sla_configuration": product.sla_configuration_id}

    def assert_unchanged(self, product):
        product.refresh_from_db()
        self.assertEqual(product.description, "before")

    def test_viewer_can_read_but_cannot_patch_put_delete(self):
        self.assertEqual(self.api.get(self.url(self.a)).status_code, 200)
        for method in ("patch", "put"):
            self.assertEqual(getattr(self.api, method)(self.url(self.a), self.payload(self.a), format="json").status_code, 403)
        self.assertEqual(self.api.delete(self.url(self.a)).status_code, 403)
        self.assert_unchanged(self.a)

    def test_viewer_form_get_and_post_denied(self):
        url = reverse("edit_product", args=[self.a.pk])
        self.assertIn(self.client.get(url).status_code, (400, 403))
        self.assertIn(self.client.post(url, self.payload(self.a)).status_code, (400, 403))
        self.assert_unchanged(self.a)

    def test_editor_only_writes_explicit_product_and_preserves_membership(self):
        with override_settings(TSSO_PRODUCT_ROLES={(self.user.pk, self.a.pk): "Editor"}):
            self.assertEqual(self.api.patch(self.url(self.a), {"description": "allowed"}, format="json").status_code, 200)
            self.assertEqual(self.api.patch(self.url(self.b), {"description": "denied"}, format="json").status_code, 403)
            self.assertTrue(self.a.authorized_users.filter(pk=self.user.pk).exists())
            self.assert_unchanged(self.b)

    def test_role_does_not_grant_membership(self):
        self.b.authorized_users.remove(self.user)
        with override_settings(TSSO_PRODUCT_ROLES={(self.user.pk, self.b.pk): "Editor"}):
            self.assertEqual(self.api.patch(self.url(self.b), {"description": "denied"}, format="json").status_code, 404)
            self.assert_unchanged(self.b)

    def test_role_removal_stays_managed(self):
        with override_settings(TSSO_PRODUCT_ROLES={}):
            self.assertEqual(self.api.patch(self.url(self.a), {"description": "denied"}, format="json").status_code, 403)
            self.assert_unchanged(self.a)

    def test_disabled_and_unmanaged_keep_legacy_behavior(self):
        with override_settings(TSSO_WRITE_GUARD_ENABLED=False):
            self.assertEqual(self.api.patch(self.url(self.a), {"description": "legacy"}, format="json").status_code, 200)
        self.api.force_authenticate(self.legacy)
        self.assertEqual(self.api.patch(self.url(self.b), {"description": "legacy"}, format="json").status_code, 200)

    def test_staff_and_superuser_unchanged_even_when_enrolled(self):
        for user in (self.staff, self.admin):
            with override_settings(TSSO_WRITE_GUARD_USERS={user.pk}, TSSO_PRODUCT_ROLES={}):
                self.api.force_authenticate(user)
                self.assertEqual(self.api.patch(self.url(self.c), {"description": "admin"}, format="json").status_code, 200)

    def test_editor_form_updates_but_cannot_move_organization(self):
        with override_settings(TSSO_PRODUCT_ROLES={(self.user.pk, self.a.pk): "Editor"}):
            url = reverse("edit_product", args=[self.a.pk])
            self.assertEqual(self.client.get(url).status_code, 200)
            self.assertEqual(self.client.post(url, self.payload(self.a)).status_code, 302)
            self.a.refresh_from_db()
            self.assertEqual(self.a.description, "after")
            self.client.post(url, self.payload(self.a, kind=self.other_kind))
            self.a.refresh_from_db()
            self.assertEqual(self.a.prod_type_id, self.kind.pk)
            self.assertEqual(self.api.patch(self.url(self.a), {"prod_type": self.other_kind.pk}, format="json").status_code, 403)

    def test_managed_cannot_create_product_or_manage_members(self):
        self.kind.authorized_users.add(self.user)
        payload = self.payload(self.a)
        payload["name"] = "synthetic-new-product"
        self.assertEqual(self.api.post("/api/v2/products/", payload, format="json").status_code, 403)
        with override_settings(TSSO_PRODUCT_ROLES={(self.user.pk, self.a.pk): "Editor"}):
            self.assertEqual(self.api.patch(self.url(self.a), {"authorized_users": [self.user.pk, self.admin.pk]}, format="json").status_code, 403)

    def test_asset_v2_and_v3_aliases_use_same_write_policy(self):
        for url in (f"/api/v2/assets/{self.a.pk}/", f"/api/v3/assets/{self.a.pk}"):
            with self.subTest(url=url):
                self.assertEqual(self.api.get(url).status_code, 200)
                self.assertEqual(self.api.patch(url, {"description": "denied"}, format="json").status_code, 403)
                with override_settings(TSSO_PRODUCT_ROLES={(self.user.pk, self.a.pk): "Editor"}):
                    self.assertEqual(self.api.patch(url, {"description": "alias-update"}, format="json").status_code, 200)

    def test_editor_form_on_other_product_denied(self):
        with override_settings(TSSO_PRODUCT_ROLES={(self.user.pk, self.a.pk): "Editor"}):
            url = reverse("edit_product", args=[self.b.pk])
            self.assertIn(self.client.post(url, self.payload(self.b)).status_code, (400, 403))
            self.assert_unchanged(self.b)

    def test_shared_and_unknown_permissions_fail_closed(self):
        with override_settings(TSSO_PRODUCT_ROLES={(self.user.pk, self.a.pk): "Editor"}):
            self.assertFalse(user_has_permission(self.user, self.a, None))
            self.assertFalse(user_has_permission(self.user, self.kind, "edit"))
            self.assertFalse(user_has_permission(self.user, self.a, "delete"))
