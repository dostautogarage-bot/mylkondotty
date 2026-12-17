"""Money submission: Unit Coordinators request, the Admin above them approves."""
import uuid
from decimal import Decimal

from django.urls import reverse

from collection import services as col
from collection.models import MoneySubmission, SubmissionStatus
from core.exceptions import ServiceError
from dashboard import services as dash

from .helpers import BaseCase


class MoneySubmissionServiceTests(BaseCase):
    def setUp(self):
        self.entry(self.u1a, quantity=5)  # 5 x 100 = 500 collected

    def test_summary_and_request(self):
        m = col.money_summary(self.u1a)
        self.assertEqual((m["collected"], m["submitted"], m["pending"], m["requestable"]),
                         (Decimal("500"), Decimal("0"), Decimal("500"), Decimal("500")))
        sub, created = col.request_submission(self.u1a, amount="200")
        self.assertTrue(created)
        self.assertEqual((sub.status, sub.admin_id), (SubmissionStatus.PENDING, self.admin1.pk))
        m = col.money_summary(self.u1a)
        self.assertEqual((m["submitted"], m["awaiting"], m["pending"], m["requestable"]),
                         (Decimal("0"), Decimal("200"), Decimal("500"), Decimal("300")))

    def test_cannot_request_more_than_available(self):
        col.request_submission(self.u1a, amount="400")
        with self.assertRaises(ServiceError):
            col.request_submission(self.u1a, amount="101")
        for bad in ("0", "-5", "abc"):
            with self.assertRaises(ServiceError, msg=bad):
                col.request_submission(self.u1a, amount=bad)

    def test_only_unit_coordinators_request(self):
        for user in (self.super, self.admin1, self.pc1a):
            with self.assertRaises(ServiceError):
                col.request_submission(user, amount="10")

    def test_double_submit_is_idempotent(self):
        key = uuid.uuid4()
        a, c1 = col.request_submission(self.u1a, amount="50", submission_key=key)
        b, c2 = col.request_submission(self.u1a, amount="50", submission_key=key)
        self.assertEqual((a.pk, c1, c2), (b.pk, True, False))
        self.assertEqual(MoneySubmission.objects.count(), 1)

    def test_only_addressed_admin_decides(self):
        sub, _ = col.request_submission(self.u1a, amount="200")
        for actor in (self.super, self.admin2, self.pc1a, self.u1a):
            with self.assertRaises(ServiceError, msg=actor.username):
                col.decide_submission(actor, sub.pk, approve=True)
        sub.refresh_from_db()
        self.assertEqual(sub.status, SubmissionStatus.PENDING)
        col.decide_submission(self.admin1, sub.pk, approve=True)
        sub.refresh_from_db()
        self.assertEqual((sub.status, sub.decided_by_id), (SubmissionStatus.APPROVED, self.admin1.pk))
        with self.assertRaises(ServiceError):  # already decided
            col.decide_submission(self.admin1, sub.pk, approve=False)
        m = col.money_summary(self.u1a)
        self.assertEqual((m["submitted"], m["awaiting"], m["pending"]), (Decimal("200"), Decimal("0"), Decimal("300")))

    def test_rejected_money_can_be_requested_again(self):
        sub, _ = col.request_submission(self.u1a, amount="500")
        col.decide_submission(self.admin1, sub.pk, approve=False)
        m = col.money_summary(self.u1a)
        self.assertEqual((m["submitted"], m["pending"], m["requestable"]), (Decimal("0"), Decimal("500"), Decimal("500")))
        col.request_submission(self.u1a, amount="500")


class MoneyDashboardTests(BaseCase):
    def setUp(self):
        self.entry(self.u1a, quantity=5)
        self.entry(self.u2, quantity=2)
        sub, _ = col.request_submission(self.u1a, amount="300")
        col.decide_submission(self.admin1, sub.pk, approve=True)
        col.request_submission(self.u1a, amount="100")

    def test_totals_at_every_level(self):
        for user, collected, submitted, awaiting in (
            (self.super, 700, 300, 100), (self.admin1, 700, 300, 100),
            (self.pc1a, 500, 300, 100), (self.u1a, 500, 300, 100), (self.pc2, 200, 0, 0),
        ):
            ctx = dash.build_dashboard(user)
            self.assertEqual(
                (ctx["amount"], ctx["submitted"], ctx["awaiting"], ctx["pending_money"]),
                (Decimal(collected), Decimal(submitted), Decimal(awaiting), Decimal(collected - submitted)),
                user.username,
            )

    def test_rows_show_submitted_and_pending(self):
        ctx = dash.build_dashboard(self.admin1)
        unit = {r["obj"].pk: r for r in ctx["unit_rows"]}[self.u1a.pk]
        self.assertEqual((unit["submitted"], unit["pending_money"]), (Decimal("300"), Decimal("200")))
        pc = {r["obj"].pk: r for r in ctx["pc_rows"]}[self.pc1a.pk]
        self.assertEqual((pc["submitted"], pc["pending_money"]), (Decimal("300"), Decimal("200")))
        adm = {r["obj"].pk: r for r in ctx["admin_rows"]}[self.admin1.pk]
        self.assertEqual((adm["submitted"], adm["pending_money"]), (Decimal("300"), Decimal("400")))
        self.assertEqual(ctx["to_approve"], 1)


class MoneyViewTests(BaseCase):
    def setUp(self):
        self.entry(self.u1a, quantity=3)

    def test_unit_requests_via_form(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        gif = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
        proof = SimpleUploadedFile("receipt.gif", gif, content_type="image/gif")

        self.login(self.u1a)
        self.assertEqual(self.client.get(reverse("collection:submission_new")).status_code, 200)
        r = self.client.post(
            reverse("collection:submission_new"),
            {
                "amount": "150",
                "note": "UTR123456789",
                "payment_screenshot": proof,
                "submission_key": str(uuid.uuid4()),
            },
        )
        self.assertRedirects(r, reverse("collection:submissions"))
        self.assertEqual(MoneySubmission.objects.get().amount, Decimal("150.00"))

        proof2 = SimpleUploadedFile("receipt2.gif", gif, content_type="image/gif")
        r = self.client.post(
            reverse("collection:submission_new"),
            {
                "amount": "999",
                "note": "UTR999999",
                "payment_screenshot": proof2,
                "submission_key": str(uuid.uuid4()),
            },
        )
        self.assertContains(r, "You can submit at most")

    def test_payment_screenshot_size_limit(self):
        import io
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.login(self.u1a)
        buf = io.BytesIO()
        img = Image.new("RGB", (2000, 2000), color="blue")
        img.save(buf, format="BMP")
        large_screenshot = SimpleUploadedFile("large_receipt.bmp", buf.getvalue(), content_type="image/bmp")
        r = self.client.post(
            reverse("collection:submission_new"),
            {
                "amount": "100",
                "note": "UTR123456789",
                "payment_screenshot": large_screenshot,
                "submission_key": str(uuid.uuid4()),
            },
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Image file is too large")

    def test_nobody_else_can_open_the_form(self):
        for user in (self.super, self.admin1, self.pc1a):
            self.login(user)
            self.assertEqual(self.client.get(reverse("collection:submission_new")).status_code, 403, user.username)

    def test_admin_approves_and_reject_is_post_only(self):
        sub, _ = col.request_submission(self.u1a, amount="100")
        self.login(self.admin1)
        page = self.client.get(reverse("collection:submissions"))
        self.assertContains(page, "Approve")
        url = reverse("collection:submission_approve", args=[sub.pk])
        self.client.get(url)
        sub.refresh_from_db()
        self.assertEqual(sub.status, SubmissionStatus.PENDING)  # GET changes nothing
        self.client.post(url)
        sub.refresh_from_db()
        self.assertEqual(sub.status, SubmissionStatus.APPROVED)

    def test_reject(self):
        sub, _ = col.request_submission(self.u1a, amount="100")
        self.login(self.admin1)
        self.client.post(reverse("collection:submission_reject", args=[sub.pk]))
        sub.refresh_from_db()
        self.assertEqual(sub.status, SubmissionStatus.REJECTED)

    def test_super_admin_and_area_coordinator_cannot_decide(self):
        sub, _ = col.request_submission(self.u1a, amount="100")
        for user in (self.super, self.pc1a, self.u1a):
            self.login(user)
            self.client.post(reverse("collection:submission_approve", args=[sub.pk]))
        sub.refresh_from_db()
        self.assertEqual(sub.status, SubmissionStatus.PENDING)

    def test_other_admin_cannot_decide(self):
        sub, _ = col.request_submission(self.u1a, amount="100")
        self.login(self.admin2)
        self.client.post(reverse("collection:submission_approve", args=[sub.pk]))
        sub.refresh_from_db()
        self.assertEqual(sub.status, SubmissionStatus.PENDING)

    def test_list_visibility_and_buttons(self):
        sub, _ = col.request_submission(self.u1a, amount="100")
        col.request_submission(self.u1a, amount="50")
        url = reverse("collection:submissions")
        self.login(self.pc1a)
        page = self.client.get(url)
        self.assertEqual(page.context["submissions"].paginator.count, 2)
        self.assertNotContains(page, "submission_approve")
        self.assertNotContains(page, "/approve/")
        self.login(self.pc2)  # different panchayat: sees nothing
        self.assertEqual(self.client.get(url).context["submissions"].paginator.count, 0)
        self.login(self.super)
        page = self.client.get(url)
        self.assertEqual(page.context["submissions"].paginator.count, 2)
        self.assertNotContains(page, "/approve/")
        self.login(self.admin2)  # not addressed to admin2
        self.assertEqual(self.client.get(url).context["submissions"].paginator.count, 0)
        self.assertEqual(self.client.get(url + "?scope=all").context["submissions"].paginator.count, 2)
        self.assertNotContains(self.client.get(url + "?scope=all"), "/approve/")
        self.login(self.admin1)
        self.assertContains(self.client.get(url), f"/money/{sub.pk}/approve/")

    def test_dashboards_render_for_every_role(self):
        col.request_submission(self.u1a, amount="100")
        for user in (self.super, self.admin1, self.pc1a, self.u1a):
            self.login(user)
            page = self.client.get(reverse("dashboard:home"))
            self.assertContains(page, "Pending money", msg_prefix=user.username)
        self.login(self.admin1)
        self.assertContains(self.client.get(reverse("dashboard:home")), "Requests awaiting your approval")
        self.login(self.u1a)
        self.assertContains(self.client.get(reverse("dashboard:home")), reverse("collection:submission_new"))
