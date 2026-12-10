"""Synthetic role acceptance at the real bulk, review and import routes."""
import datetime as dt
import json

from crum import impersonate
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from dojo.finding.queries import get_authorized_findings
from dojo.models import Development_Environment, Dojo_User, Engagement, Finding, Product, Product_Type, Test, Test_Type
from dojo.product.queries import get_authorized_products
from unittests.dojo_test_case import DojoTestCase


@override_settings(TSSO_WRITE_GUARD_ENABLED=True)
class TestManagedWriteEntrypoints(DojoTestCase):
    def setUp(self):
        super().setUp()
        self.user = Dojo_User.objects.create_user("synthetic-entry-user")
        self.admin = Dojo_User.objects.create_user("synthetic-entry-admin", is_staff=True, is_superuser=True)
        kind = Product_Type.objects.create(name="synthetic-entry-type")
        self.products = []
        self.findings = []
        for suffix in ("a", "b"):
            product = Product.objects.create(name=f"synthetic-entry-{suffix}", prod_type=kind, description="synthetic")
            product.authorized_users.add(self.user)
            engagement = Engagement.objects.create(name="synthetic", product=product, target_start=dt.date.today(), target_end=dt.date.today())
            test = Test.objects.create(engagement=engagement, test_type=Test_Type.objects.get_or_create(name="Generic Findings Import")[0], target_start=dt.datetime.now(dt.UTC), target_end=dt.datetime.now(dt.UTC))
            finding = Finding.objects.create(title=f"synthetic-{suffix}", test=test, severity="High", reporter=self.user, active=True, verified=False)
            self.products.append(product)
            self.findings.append(finding)
        Development_Environment.objects.get_or_create(name="Development")
        self.policy = override_settings(TSSO_WRITE_GUARD_USERS=frozenset({self.user.pk}), TSSO_PRODUCT_ROLES={(self.user.pk, self.products[0].pk): "Viewer"})
        self.policy.enable()
        self.addCleanup(self.policy.disable)
        self.client.force_login(self.user)
        self.api = APIClient()
        self.api.force_authenticate(self.user)

    def bulk(self):
        response = self.client.post(reverse("finding_bulk_update_all"), {"finding_to_update": [f.pk for f in self.findings], "severity": "Low"})
        self.assertEqual(response.status_code, 302)
        for finding in self.findings:
            finding.refresh_from_db()
        return [f.severity for f in self.findings]

    def test_viewer_bulk_changes_nothing(self):
        self.assertEqual(self.bulk(), ["High", "High"])

    def test_editor_bulk_changes_only_assigned_product(self):
        with override_settings(TSSO_PRODUCT_ROLES={(self.user.pk, self.products[0].pk): "Editor"}):
            self.assertEqual(self.bulk(), ["Low", "High"])

    def test_disabled_bulk_preserves_legacy(self):
        with override_settings(TSSO_WRITE_GUARD_ENABLED=False):
            self.assertEqual(self.bulk(), ["Low", "Low"])

    def test_admin_bulk_preserved(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.bulk(), ["Low", "Low"])

    def review(self, finding):
        return self.client.post(reverse("request_finding_review", args=[finding.pk]), {"entry": "synthetic review", "reviewers": [self.admin.pk]})

    def test_viewer_review_does_not_change_finding_or_notes(self):
        finding = self.findings[0]
        self.assertIn(self.review(finding).status_code, (400, 403))
        finding.refresh_from_db()
        self.assertFalse(finding.under_review)
        self.assertFalse(finding.notes.exists())

    def test_editor_review_only_assigned_product(self):
        with override_settings(TSSO_PRODUCT_ROLES={(self.user.pk, self.products[0].pk): "Editor"}):
            self.assertEqual(self.review(self.findings[0]).status_code, 302)
            self.assertIn(self.review(self.findings[1]).status_code, (400, 403))
        self.findings[0].refresh_from_db()
        self.assertTrue(self.findings[0].under_review)
        self.assertEqual(self.findings[0].notes.count(), 1)
        self.assertFalse(self.findings[1].notes.exists())

    def test_write_querysets_match_roles_and_read_stays_available(self):
        with impersonate(self.user):
            self.assertEqual(get_authorized_products("view").count(), 2)
            self.assertFalse(get_authorized_products("edit").exists())
            self.assertFalse(get_authorized_findings("unknown").exists())
            with override_settings(TSSO_PRODUCT_ROLES={(self.user.pk, self.products[0].pk): "Editor"}):
                self.assertEqual(list(get_authorized_products("import")), [self.products[0]])
                self.assertEqual(list(get_authorized_findings("edit")), [self.findings[0]])

    def import_report(self, index, *, reimport=False):
        test = self.findings[index].test
        data = {"scan_type": "Generic Findings Import", "file": SimpleUploadedFile("synthetic.json", json.dumps({"findings": [{"title": "synthetic imported", "severity": "Low", "description": "synthetic"}]}).encode()), "deduplication_execution_mode": "sync"}
        data["test" if reimport else "engagement"] = test.pk if reimport else test.engagement_id
        return self.api.post("/api/v2/reimport-scan/" if reimport else "/api/v2/import-scan/", data, format="multipart")

    def test_import_and_reimport_use_product_policy(self):
        before = Finding.objects.count()
        for reimport in (False, True):
            self.assertEqual(self.import_report(0, reimport=reimport).status_code, 403)
        self.assertEqual(Finding.objects.count(), before)
        with override_settings(TSSO_PRODUCT_ROLES={(self.user.pk, self.products[0].pk): "Editor"}):
            for reimport in (False, True):
                self.assertEqual(self.import_report(1, reimport=reimport).status_code, 403)
                response = self.import_report(0, reimport=reimport)
                self.assertIn(response.status_code, (200, 201), response.data)
        self.assertTrue(Finding.objects.filter(title__iexact="synthetic imported", test__engagement__product=self.products[0]).exists())
        self.assertFalse(Finding.objects.filter(title__iexact="synthetic imported", test__engagement__product=self.products[1]).exists())

    def test_import_ui_obeys_product_scope(self):
        routes = [("import_scan_results", self.findings[0].test.engagement_id), ("re_import_scan_results", self.findings[0].test_id)]
        for name, target in routes:
            self.assertIn(self.client.get(reverse(name, args=[target])).status_code, (400, 403))
        with override_settings(TSSO_PRODUCT_ROLES={(self.user.pk, self.products[0].pk): "Editor"}):
            for name, target in routes:
                self.assertEqual(self.client.get(reverse(name, args=[target])).status_code, 200)
            self.assertIn(self.client.get(reverse("import_scan_results", args=[self.findings[1].test.engagement_id])).status_code, (400, 403))
