import io
from decimal import Decimal

from django.urls import reverse
from openpyxl import load_workbook

from reports import services as rep

from .helpers import BaseCase


class ReportTests(BaseCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.entry(cls.u1a, "Alice", quantity=2)
        cls.entry(cls.u1b, "Bob")
        cls.entry(cls.u2, "Carol")
        cls.entry(cls.u3, "Dave")

    def workbook(self, user):
        self.login(user)
        r = self.client.get(reverse("reports:excel"))
        self.assertEqual(r.status_code, 200)
        self.assertIn("spreadsheetml", r["Content-Type"])
        self.assertIn("attachment", r["Content-Disposition"])
        return load_workbook(io.BytesIO(r.content))

    @staticmethod
    def cell_text(wb):
        out = []
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                out.extend(str(v) for v in row if v is not None)
        return "\n".join(out)

    def test_excel_super_admin_is_complete(self):
        wb = self.workbook(self.super)
        text = self.cell_text(wb)
        for expected in ("Alice", "Bob", "Carol", "Dave", "00001", "Admin-wise coupon assignment"):
            self.assertIn(expected, text)
        self.assertIn("Summary", wb.sheetnames)
        summary = {r[0]: r[1] for r in wb["Summary"].iter_rows(min_row=5, values_only=True) if r[0]}
        self.assertEqual(summary["Total coupons"], 30000)
        self.assertEqual(summary["Distributed"], 5)
        self.assertEqual(summary["Total collection (₹)"], 500)

    def test_excel_ticket_numbers_keep_leading_zeros(self):
        wb = self.workbook(self.super)
        ws = [s for s in wb.worksheets if s.title.startswith("Coupon-level")][0]
        tickets = [r[0] for r in ws.iter_rows(min_row=5, values_only=True)]
        self.assertIn("00001", tickets)
        self.assertTrue(all(isinstance(t, str) and len(t) == 5 for t in tickets))

    def test_excel_admin_covers_all_tickets(self):
        # Admins are not part of any panchayat, so their report spans every branch.
        text = self.cell_text(self.workbook(self.admin1))
        for expected in ("Alice", "Bob", "Carol", "Dave", "Vazhayoor", "Admin2"):
            self.assertIn(expected, text)

    def test_excel_panchayat_coordinator_restricted_to_panchayat_including_peers(self):
        for pc in (self.pc1a, self.pc1b):
            text = self.cell_text(self.workbook(pc))
            self.assertIn("Alice", text)
            self.assertIn("Bob", text)   # peer coordinator's unit
            self.assertNotIn("Carol", text)
            self.assertNotIn("Dave", text)
            self.assertIn("Pc1B", text)
            self.assertIn("Pc1A", text)
            self.assertNotIn("Pulikkal", text)

    def test_pdf_exports(self):
        for user in (self.super, self.admin1, self.pc1a):
            self.login(user)
            r = self.client.get(reverse("reports:pdf"))
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r["Content-Type"], "application/pdf")
            self.assertTrue(r.content.startswith(b"%PDF"))
            self.assertGreater(len(r.content), 1500)

    def test_pdf_with_malayalam_content(self):
        self.entry(self.u1a, "മുഹമ്മദ്")
        self.login(self.pc1a)
        r = self.client.get(reverse("reports:pdf"))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.content.startswith(b"%PDF"))

    def test_unit_coordinator_cannot_download_or_see_reports(self):
        self.login(self.u1a)
        for name in ("reports:index", "reports:excel", "reports:pdf"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403)
        self.assertNotContains(self.client.get(reverse("dashboard:home")), "/reports/")

    def test_anonymous_cannot_download(self):
        for name in ("reports:excel", "reports:pdf"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 302)

    def test_report_data_scoped_function(self):
        sections = rep.build_report(self.pc1a)
        details = [s for s in sections if s["title"] == "Coupon-level collection details"][0]
        names = {row[2] for row in details["rows"]}
        self.assertEqual(names, {"Alice", "Bob"})


class DashboardTests(BaseCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.entry(cls.u1a, "Alice", quantity=4)
        cls.entry(cls.u1b, "Bob", quantity=1)
        cls.entry(cls.u2, "Carol", quantity=2)
        cls.entry(cls.u3, "Dave", quantity=3)

    def ctx(self, user):
        self.login(user)
        r = self.client.get(reverse("dashboard:home"))
        self.assertEqual(r.status_code, 200)
        return r.context

    def test_super_admin_numbers_come_from_db(self):
        c = self.ctx(self.super)
        self.assertEqual(c["total"], 30000)
        self.assertEqual(c["allocated_to_admins"], 20000)
        self.assertEqual(c["unallocated"], 10000)
        self.assertEqual(c["distributed"], 10)
        self.assertEqual(c["undistributed"], 29990)
        self.assertEqual(c["amount"], Decimal("1000.00"))
        self.assertEqual(c["percent"], round(10 * 100 / 30000, 1))
        self.assertEqual({r["obj"].username: r["distributed"] for r in c["admin_rows"]}, {"admin1": 7, "admin2": 3})
        self.assertEqual(len(c["unit_rows"]), 4)
        self.assertEqual(len(c["pc_rows"]), 4)
        self.assertEqual({r["obj"].name for r in c["panchayat_rows"]}, {"Kondotty", "Pulikkal", "Vazhayoor"})

    def test_dashboard_updates_live(self):
        before = self.ctx(self.super)["distributed"]
        self.entry(self.u1a, "More")
        self.assertEqual(self.ctx(self.super)["distributed"], before + 1)

    def test_admin_dashboard_shows_all_tickets(self):
        # Same numbers as the Super Admin: Admins are not tied to any panchayat.
        for admin in (self.admin1, self.admin2):
            c = self.ctx(admin)
            self.assertEqual((c["total"], c["allocated_to_admins"], c["distributed"]), (30000, 20000, 10))
            self.assertEqual(c["amount"], Decimal("1000.00"))
            self.assertEqual({r["obj"].username: r["distributed"] for r in c["admin_rows"]}, {"admin1": 7, "admin2": 3})
            self.assertEqual({r["obj"].username for r in c["pc_rows"]}, {"pc1a", "pc1b", "pc2", "pc3"})
            self.assertEqual({r["obj"].username for r in c["unit_rows"]}, {"u1a", "u1b", "u2", "u3"})
            self.assertEqual(c["unassigned_to_pc"], 20000 - 3000 - 3000 - 2000 - 2000)

    def test_panchayat_dashboard_same_for_peers(self):
        a, b = self.ctx(self.pc1a), self.ctx(self.pc1b)
        for c in (a, b):
            self.assertEqual((c["allocated"], c["distributed"], c["amount"]), (6000, 5, Decimal("500.00")))
            self.assertEqual({r["obj"].username for r in c["unit_rows"]}, {"u1a", "u1b"})
            self.assertEqual({r["obj"].username for r in c["pc_rows"]}, {"pc1a", "pc1b"})
        self.assertEqual({x.recipient.name for x in a["recent_recipients"]}, {"Alice", "Bob"})

    def test_alerts_listed(self):
        c = self.ctx(self.pc1a)
        self.assertTrue(any(r["obj"].username == "u1a" and r["remaining"] == 96 for r in c["alerts"]["units"]))
        self.assertTrue(any(r["obj"].username == "pc1a" and r["unassigned"] == 2900 for r in c["alerts"]["unassigned_pc"]))

    def test_unit_dashboard_only_own_data(self):
        c = self.ctx(self.u1a)
        self.assertEqual((c["allocated"], c["distributed"], c["remaining"], c["amount"]), (100, 4, 96, Decimal("400.00")))
        self.assertEqual({x.recipient.name for x in c["recent_collections"]}, {"Alice"})
        self.assertEqual({x.name for x in c["recent_recipients"]}, {"Alice"})
        self.assertNotIn("unit_rows", c)
        self.assertIn("top_units", c)
        self.assertIn("top_panchayats", c)
        self.assertEqual(len(c["top_units"]), 4)
        self.assertEqual(len(c["top_panchayats"]), 3)
        r = self.client.get(reverse("dashboard:home"))
        self.assertContains(r, "Top 10 Unit Coordinators")
        self.assertContains(r, "Top 10 Panchayats / Municipalities")

    def test_dashboard_pages_render_for_empty_database_states(self):
        from collection.models import Collection
        Collection.objects.all().delete()
        for user in (self.super, self.admin1, self.pc1a, self.u1a):
            self.login(user)
            self.assertEqual(self.client.get(reverse("dashboard:home")).status_code, 200)

    def test_ticket_list_scopes_and_statuses(self):
        self.login(self.u1a)
        r = self.client.get(reverse("tickets:list"))
        self.assertContains(r, "1–2")
        r = self.client.get(reverse("tickets:list"), {"status": "distributed"})
        self.assertEqual(r.context["tickets"].paginator.count, 4)
        r = self.client.get(reverse("tickets:list"), {"status": "available"})
        self.assertEqual(r.context["tickets"].paginator.count, 96)
        self.login(self.pc1a)
        self.assertEqual(self.client.get(reverse("tickets:list")).context["tickets"].paginator.count, 6000)


class ClubTests(BaseCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        from accounts.models import Role
        from collection.models import Collection, Recipient
        from core.models import SiteSettings
        from tickets import services as tk
        from .helpers import make_user

        # Give u1a..u3 and two more unit coordinators exact amounts across all 5 club tiers + below 10k.
        cls.u4 = make_user("u4", Role.UNIT, cls.pc1a, cls.p1, "Unit 4")
        cls.u5 = make_user("u5", Role.UNIT, cls.pc2, cls.p2, "Unit 5")
        cls.u6 = make_user("u6", Role.UNIT, cls.pc3, cls.p3, "Unit 6")
        tk.assign_books(cls.pc1a, cls.u4.pk, [3])
        tk.assign_books(cls.pc2, cls.u5.pk, [123])
        tk.assign_books(cls.pc3, cls.u6.pk, [203])

        SiteSettings.objects.update_or_create(pk=1, defaults={"ticket_price": Decimal("5000.00")})
        # u1a: 30,000 -> Diamond
        cls.entry(cls.u1a, "D1", quantity=6)
        # u1b: 25,000 -> Platinum
        cls.entry(cls.u1b, "P1", quantity=5)
        # u2: 20,000 -> Ruby
        cls.entry(cls.u2, "R1", quantity=4)
        # u3: 15,000 -> Gold
        cls.entry(cls.u3, "G1", quantity=3)
        # u4: 10,000 -> Silver
        cls.entry(cls.u4, "S1", quantity=2)
        # u5: 5,000 -> Not in any club
        cls.entry(cls.u5, "N1", quantity=1)

    def test_unit_clubs_tier_assignment(self):
        from dashboard.services import unit_clubs

        data = unit_clubs(self.u4)
        by_key = {t["key"]: [m["obj"].username for m in t["members"]] for t in data["tiers"]}
        self.assertEqual(by_key["diamond"], ["u1a"])
        self.assertEqual(by_key["platinum"], ["u1b"])
        self.assertEqual(by_key["ruby"], ["u2"])
        self.assertEqual(by_key["gold"], ["u3"])
        self.assertEqual(by_key["silver"], ["u4"])
        self.assertEqual(data["total_members"], 5)
        self.assertEqual(data["my_club"]["tier"]["key"], "silver")
        self.assertEqual(data["my_club"]["next_tier"]["key"], "gold")
        self.assertEqual(data["my_club"]["needed"], Decimal("5000.00"))

        below = unit_clubs(self.u5)
        self.assertIsNone(below["my_club"]["tier"])
        self.assertEqual(below["my_club"]["next_tier"]["key"], "silver")
        self.assertEqual(below["my_club"]["needed"], Decimal("5000.00"))

    def test_all_users_see_clubs_on_dashboard_and_clubs_page(self):
        for user in (self.super, self.admin1, self.pc1a, self.u1a, self.u5):
            self.login(user)
            for url_name in ("dashboard:home", "dashboard:clubs"):
                r = self.client.get(reverse(url_name))
                self.assertEqual(r.status_code, 200)
                for text in ("Diamond Club", "Platinum Club", "Ruby Club", "Gold Club", "Silver Club",
                             "U1A", "U1B", "U2", "U3", "U4"):
                    self.assertContains(r, text)
                if url_name == "dashboard:clubs" and user != self.u5:
                    self.assertNotContains(r, "U5")
                self.assertEqual(r.context["clubs"]["total_members"], 5)

    def test_anonymous_redirected_from_clubs(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("dashboard:clubs")).status_code, 302)

    def test_clubs_malayalam_translation(self):
        self.login(self.u4)
        self.client.post("/language/", {"language": "ml", "next": reverse("dashboard:clubs")})
        r = self.client.get(reverse("dashboard:clubs"))
        self.assertEqual(r.status_code, 200)
        for text in ("യൂണിറ്റ് കോർഡിനേറ്റർ ക്ലബ്ബുകൾ", "ഡയമണ്ട് ക്ലബ്", "സിൽവർ ക്ലബ്", "ക്ലബ്ബുകൾ"):
            self.assertContains(r, text)


class AdminSubordinateCountsTests(BaseCase):
    def test_admin_sees_subordinates_and_total_coordinator_counts(self):
        self.login(self.admin1)
        r = self.client.get(reverse("dashboard:home"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["my_pc_count"], 3)
        self.assertEqual(r.context["my_unit_count"], 3)
        self.assertEqual(r.context["my_subordinates_count"], 6)
        self.assertEqual(r.context["total_pc_count"], 4)
        self.assertEqual(r.context["total_unit_count"], 4)
        self.assertContains(r, "My subordinates")
        self.assertContains(r, "Area Coordinators: 3 · Unit Coordinators: 3")
        self.assertContains(r, "Total Area Coordinators")
        self.assertContains(r, "Total Unit Coordinators")

        self.login(self.super)
        rs = self.client.get(reverse("dashboard:home"))
        self.assertEqual(rs.status_code, 200)
        self.assertEqual(rs.context["total_pc_count"], 4)
        self.assertEqual(rs.context["total_unit_count"], 4)

    def test_area_coordinator_sees_unit_coordinators_under_them(self):
        self.login(self.pc1a)
        r = self.client.get(reverse("dashboard:home"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["my_unit_count"], 1)
        self.assertEqual(r.context["panchayat_unit_count"], 2)
        self.assertContains(r, "My Unit Coordinators")
        self.assertContains(r, "In panchayat: 2")
