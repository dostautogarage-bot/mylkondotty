import io
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from core.models import HeroPoster
from tests.helpers import HierarchyMixin, PASSWORD


def _make_png_bytes():
    buf = io.BytesIO()
    Image.new("RGB", (10, 10), color=(0, 128, 0)).save(buf, format="PNG")
    return buf.getvalue()


PNG_BYTES = _make_png_bytes()


class HeroCarouselTests(HierarchyMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.build_hierarchy(init_tickets=False)

    def _upload(self, name="poster.png", title="Test Poster", order=1):
        img = SimpleUploadedFile(name, PNG_BYTES, content_type="image/png")
        return self.client.post(
            reverse("core:hero_poster_create"),
            {"image": img, "title": title, "display_order": order},
            follow=True,
        )

    def test_non_admin_cannot_manage_posters(self):
        with tempfile.TemporaryDirectory() as media_dir, override_settings(MEDIA_ROOT=media_dir):
            for user in (self.pc1a, self.u1a):
                self.client.login(username=user.username, password=PASSWORD)
                resp = self._upload()
                self.assertEqual(resp.status_code, 403)
                self.assertEqual(HeroPoster.objects.count(), 0)

    def test_admin_can_upload_toggle_and_delete_poster(self):
        with tempfile.TemporaryDirectory() as media_dir, override_settings(MEDIA_ROOT=media_dir):
            self.client.login(username=self.admin1.username, password=PASSWORD)
            resp = self._upload(title="Grand Finale", order=2)
            self.assertEqual(resp.status_code, 200)
            poster = HeroPoster.objects.get()
            self.assertEqual(poster.title, "Grand Finale")
            self.assertEqual(poster.display_order, 2)
            self.assertTrue(poster.is_active)
            self.assertEqual(poster.uploaded_by, self.admin1)

            # Toggle off
            resp = self.client.post(reverse("core:hero_poster_toggle", args=[poster.pk]), follow=True)
            self.assertEqual(resp.status_code, 200)
            poster.refresh_from_db()
            self.assertFalse(poster.is_active)

            # Toggle back on
            self.client.post(reverse("core:hero_poster_toggle", args=[poster.pk]))
            poster.refresh_from_db()
            self.assertTrue(poster.is_active)

            # Delete
            resp = self.client.post(reverse("core:hero_poster_delete", args=[poster.pk]), follow=True)
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(HeroPoster.objects.count(), 0)

    def test_super_admin_can_upload_poster(self):
        with tempfile.TemporaryDirectory() as media_dir, override_settings(MEDIA_ROOT=media_dir):
            self.client.login(username=self.super.username, password=PASSWORD)
            resp = self._upload(title="Super Poster", order=1)
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(HeroPoster.objects.count(), 1)

    def test_dashboard_carousel_keeps_flag_and_shows_only_active_posters(self):
        with tempfile.TemporaryDirectory() as media_dir, override_settings(MEDIA_ROOT=media_dir):
            p_active = HeroPoster.objects.create(
                title="Visible Banner",
                image=SimpleUploadedFile("a.png", PNG_BYTES, content_type="image/png"),
                display_order=1,
                is_active=True,
            )
            HeroPoster.objects.create(
                title="Hidden Banner",
                image=SimpleUploadedFile("b.png", PNG_BYTES, content_type="image/png"),
                display_order=2,
                is_active=False,
            )

            self.client.login(username=self.u1a.username, password=PASSWORD)
            resp = self.client.get(reverse("dashboard:home"))
            self.assertEqual(resp.status_code, 200)
            self.assertContains(resp, 'id="heroMediaCarousel"')
            self.assertContains(resp, "data-flag-stage")
            self.assertContains(resp, "iuml.jpg")
            self.assertContains(resp, p_active.image.url)
            self.assertContains(resp, "Visible Banner")
            self.assertNotContains(resp, "Hidden Banner")

    def test_dashboard_without_posters_still_renders_flag_without_controls(self):
        self.client.login(username=self.u1a.username, password=PASSWORD)
        resp = self.client.get(reverse("dashboard:home"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "data-flag-stage")
        self.assertContains(resp, "iuml.jpg")
        self.assertNotContains(resp, "carousel-control-next")
