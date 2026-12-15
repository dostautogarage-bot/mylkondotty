import json

from django.test import TestCase
from django.urls import reverse


class PwaTests(TestCase):
    def test_manifest_is_public_valid_json(self):
        r = self.client.get(reverse("core:manifest"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/manifest+json")
        data = json.loads(r.content)
        self.assertEqual(data["display"], "standalone")
        self.assertTrue(any(i["purpose"] == "maskable" for i in data["icons"]))
        self.assertTrue(any(i["sizes"] == "512x512" for i in data["icons"]))

    def test_service_worker_scope_and_content_type(self):
        r = self.client.get(reverse("core:service_worker"))
        self.assertEqual(r.status_code, 200)
        self.assertIn("javascript", r["Content-Type"])
        self.assertEqual(r["Service-Worker-Allowed"], "/")
        self.assertIn(b"addEventListener", r.content)

    def test_offline_page_public(self):
        self.assertEqual(self.client.get(reverse("core:offline")).status_code, 200)

    def test_pages_link_manifest(self):
        r = self.client.get(reverse("accounts:login"))
        self.assertContains(r, 'rel="manifest"')
        self.assertContains(r, "app-wrapper")
