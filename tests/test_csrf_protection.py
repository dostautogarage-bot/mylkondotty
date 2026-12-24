from django.test import Client, TestCase
from django.urls import reverse

from .helpers import BaseCase


class CsrfProtectionTests(BaseCase):
    def test_html_responses_send_no_store_cache_control(self):
        r = self.client.get(reverse("accounts:login"))
        self.assertEqual(r.status_code, 200)
        self.assertIn("no-store", r["Cache-Control"])

        self.login(self.admin1)
        r2 = self.client.get(reverse("dashboard:home"))
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2["Cache-Control"], "no-store, private")

    def test_csrf_failure_renders_friendly_page(self):
        csrf_client = Client(enforce_csrf_checks=True)
        r = csrf_client.post(reverse("accounts:login"), {"username": "admin1", "password": "wrong"})
        self.assertEqual(r.status_code, 403)
        self.assertContains(r, "Page Expired", status_code=403)
        self.assertContains(r, "Refresh page", status_code=403)
