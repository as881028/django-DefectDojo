"""Upgrade acceptance using real Dojo UI routes and token-authenticated REST APIs."""
import datetime

from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from dojo.models import Dojo_User, Engagement, Finding, Product, Product_Type, Test, Test_Type
from dojo.tsso.models import TSSOIdentity
from unittests.dojo_test_case import DojoTestCase


class TestTSSOUpgradeVisibility(DojoTestCase):
    def setUp(self):
        super().setUp()
        self.users = [Dojo_User.objects.create_user(f"upgrade-user-{i}") for i in range(3)]
        self.products = []
        self.findings = []
        kind = Product_Type.objects.create(name="upgrade-synthetic-type")
        now = datetime.datetime.now(datetime.UTC)
        for index, user in enumerate(self.users):
            TSSOIdentity.objects.create(issuer="https://idp.example.invalid", subject=f"synthetic-{index}", user=user)
            if index == 2:
                continue
            product = Product.objects.create(name=f"upgrade-asset-{index}", description="synthetic", prod_type=kind)
            product.authorized_users.add(user)
            engagement = Engagement.objects.create(name="upgrade", product=product, target_start=now.date(), target_end=now.date())
            test = Test.objects.create(engagement=engagement, test_type=Test_Type.objects.get_or_create(name="Generic Findings Import")[0], target_start=now, target_end=now)
            finding = Finding.objects.create(title=f"upgrade-finding-{index}", test=test, severity="Low", active=True, verified=True, reporter=user)
            self.products.append(product)
            self.findings.append(finding)

    def test_bound_users_are_isolated_in_real_ui_and_api(self):
        for index, user in enumerate(self.users):
            with self.subTest(user=index):
                self.client.force_login(user)
                api = APIClient()
                api.credentials(HTTP_AUTHORIZATION="Token " + Token.objects.get_or_create(user=user)[0].key)
                products = [self.products[index]] if index < 2 else []
                findings = [self.findings[index]] if index < 2 else []
                for url, expected in (("/api/v2/products/", products), ("/api/v2/assets/", products), ("/api/v2/findings/", findings)):
                    response = api.get(url)
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual({row["id"] for row in response.json()["results"]}, {obj.pk for obj in expected})
                for url, objects in (("/asset", self.products), ("/finding/open", self.findings)):
                    response = self.client.get(url, follow=True)
                    self.assertEqual(response.status_code, 200)
                    for pos, obj in enumerate(objects):
                        label = obj.name if isinstance(obj, Product) else obj.title
                        if pos == index:
                            self.assertContains(response, label)
                        else:
                            self.assertNotContains(response, label)
                for pos, product in enumerate(self.products):
                    self.assertEqual(api.get(f"/api/v2/products/{product.pk}/").status_code, 200 if pos == index else 404)
                    self.assertEqual(api.get(f"/api/v2/findings/{self.findings[pos].pk}/").status_code, 200 if pos == index else 404)
                    response = self.client.get(reverse("view_product", args=[product.pk]))
                    if pos == index:
                        self.assertEqual(response.status_code, 200)
                    else:
                        self.assertIn(response.status_code, (400, 403, 404))
                user.refresh_from_db()
                self.assertFalse(user.is_staff or user.is_superuser)
