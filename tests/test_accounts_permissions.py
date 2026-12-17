from django.test import TestCase
from django.urls import reverse

from accounts import services as acc
from accounts.models import Panchayat, Role, User
from core.exceptions import ServiceError

from .helpers import PASSWORD, BaseCase, HierarchyMixin

CONTACT = {"designation": "Secretary", "phone": "9876543210", "address": "House 1, Kondotty"}


class AuthenticationTests(BaseCase):
    def test_login_page_is_common_and_public(self):
        r = self.client.get(reverse("accounts:login"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'name="username"')
        self.assertContains(r, 'name="password"')

    def test_login_failure(self):
        r = self.client.post(reverse("accounts:login"), {"username": "super", "password": "wrong"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Invalid username or password")

    def test_each_role_lands_on_its_own_dashboard(self):
        expected = {
            self.super: "Super Admin Dashboard",
            self.admin1: "Admin Dashboard",
            self.pc1a: "Panchayat Dashboard",
            self.u1a: "My Dashboard",
        }
        for user, heading in expected.items():
            self.client.logout()
            r = self.client.post(reverse("accounts:login"), {"username": user.username, "password": PASSWORD}, follow=True)
            self.assertEqual(r.status_code, 200)
            self.assertContains(r, heading)

    def test_anonymous_redirected_to_login(self):
        for name in ("dashboard:home", "collection:list", "tickets:allocations", "reports:index", "search:search"):
            r = self.client.get(reverse(name))
            self.assertEqual(r.status_code, 302, name)
            self.assertIn("/login/", r["Location"])

    def test_passwords_are_hashed(self):
        self.assertTrue(User.objects.get(username="super").password.startswith("pbkdf2_"))

    def test_multiple_device_sessions(self):
        from django.test import Client
        a, b = Client(), Client()
        self.assertTrue(a.login(username="u1a", password=PASSWORD))
        self.assertTrue(b.login(username="u1a", password=PASSWORD))
        self.assertEqual(a.get(reverse("dashboard:home")).status_code, 200)
        self.assertEqual(b.get(reverse("dashboard:home")).status_code, 200)

    def test_no_inactivity_logout_configured(self):
        from django.conf import settings
        self.assertGreaterEqual(settings.SESSION_COOKIE_AGE, 60 * 60 * 24 * 300)
        self.assertFalse(settings.SESSION_EXPIRE_AT_BROWSER_CLOSE)

    def test_logout_is_manual_post(self):
        self.login(self.u1a)
        self.client.get(reverse("accounts:logout"))  # GET does not log out
        self.assertEqual(self.client.get(reverse("dashboard:home")).status_code, 200)
        self.client.post(reverse("accounts:logout"))
        self.assertEqual(self.client.get(reverse("dashboard:home")).status_code, 302)

    def test_no_self_service_password_change_or_django_admin(self):
        self.login(self.u1a)
        for path in ("/password_change/", "/admin/", "/password_reset/"):
            self.assertEqual(self.client.get(path).status_code, 404)


class AccountCreationTests(BaseCase):
    def test_hierarchy_creation_rules(self):
        self.login(self.super)
        r = self.client.post(reverse("accounts:create"), {"full_name": "New Admin", "username": "newadmin", "password": "secret12", **CONTACT})
        self.assertEqual(r.status_code, 302)
        new = User.objects.get(username="newadmin")
        self.assertEqual((new.role, new.parent_id), (Role.ADMIN, self.super.pk))

    def test_admin_creates_pc_with_new_panchayat_and_existing(self):
        self.login(self.admin1)
        r = self.client.post(reverse("accounts:create"), {
            "full_name": "PC New", "username": "pcnew", "password": "secret12", "new_panchayat_name": "  Cheekkode ", **CONTACT})
        self.assertEqual(r.status_code, 302)
        pc = User.objects.get(username="pcnew")
        self.assertEqual(pc.role, Role.PANCHAYAT)
        self.assertEqual(pc.parent_id, self.admin1.pk)
        self.assertEqual(pc.panchayat.name, "Cheekkode")
        # second coordinator in the same, existing panchayat
        r = self.client.post(reverse("accounts:create"), {
            "full_name": "PC Two", "username": "pcnew2", "password": "secret12", "panchayat": pc.panchayat_id, **CONTACT})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(User.objects.get(username="pcnew2").panchayat_id, pc.panchayat_id)

    def test_duplicate_panchayat_prevented(self):
        self.login(self.admin1)
        r = self.client.post(reverse("accounts:create"), {
            "full_name": "Dup", "username": "dup", "password": "secret12", "new_panchayat_name": " kondotty  ", **CONTACT})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(User.objects.filter(username="dup").exists())
        self.assertEqual(Panchayat.objects.count(), 3)
        with self.assertRaises(ServiceError):
            acc.create_panchayat(self.admin1, "KONDOTTY")

    def test_admin_can_use_any_panchayat_for_coordinator(self):
        # Panchayats are not tied to an Admin: every Admin can map coordinators to any of them.
        self.login(self.admin1)
        r = self.client.post(reverse("accounts:create"), {
            "full_name": "X", "username": "x1", "password": "secret12", "panchayat": self.p3.pk, **CONTACT})
        self.assertEqual(r.status_code, 302)
        x = User.objects.get(username="x1")
        self.assertEqual((x.parent_id, x.panchayat_id), (self.admin1.pk, self.p3.pk))

    def test_both_or_neither_panchayat_option_rejected(self):
        self.login(self.admin1)
        for data in ({}, {"panchayat": self.p1.pk, "new_panchayat_name": "Other"}):
            r = self.client.post(reverse("accounts:create"), {"full_name": "X", "username": "zz", "password": "secret12", **CONTACT, **data})
            self.assertEqual(r.status_code, 200)
        self.assertFalse(User.objects.filter(username="zz").exists())

    def test_unit_coordinator_inherits_creator_panchayat(self):
        self.login(self.pc1a)
        r = self.client.post(reverse("accounts:create"), {
            "full_name": "Unit X", "username": "unitx", "password": "secret12", "new_unit_name": "Unit X",
            "panchayat": self.p1.pk, **CONTACT})
        self.assertEqual(r.status_code, 302)
        u = User.objects.get(username="unitx")
        self.assertEqual((u.role, u.parent_id, u.panchayat_id), (Role.UNIT, self.pc1a.pk, self.p1.pk))
        self.assertEqual((u.unit.name, u.unit.panchayat_id, u.unit_name), ("Unit X", self.p1.pk, "Unit X"))

    def test_contact_details_saved_and_normalised(self):
        self.login(self.pc1a)
        r = self.client.post(reverse("accounts:create"), {
            "full_name": "Unit Y", "username": "unity", "password": "secret12", "new_unit_name": "Unit Y",
            "panchayat": self.p1.pk, "designation": "  Ward   President ", "phone": "98765 43210",
            "address": "  Ward 3,\n Kondotty "})
        self.assertEqual(r.status_code, 302)
        u = User.objects.get(username="unity")
        self.assertEqual((u.designation, u.phone, u.address), ("Ward President", "+919876543210", "Ward 3, Kondotty"))
        self.assertEqual(u.whatsapp_url, "https://wa.me/919876543210")

    def test_contact_details_required_and_validated(self):
        self.login(self.pc1a)
        base = {"full_name": "Unit Z", "username": "unitz", "password": "secret12", "new_unit_name": "Unit Z",
                "panchayat": self.p1.pk, **CONTACT}
        for bad in ({"designation": "  "}, {"phone": ""}, {"phone": "123"}, {"address": "  "}):
            r = self.client.post(reverse("accounts:create"), {**base, **bad})
            self.assertEqual(r.status_code, 200, bad)
        self.assertFalse(User.objects.filter(username="unitz").exists())

    def test_new_municipality_created_with_coordinator(self):
        self.login(self.admin1)
        r = self.client.post(reverse("accounts:create"), {
            "full_name": "Town PC", "username": "townpc", "password": "secret12",
            "new_panchayat_name": "Town", "new_panchayat_kind": "municipality", **CONTACT})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(User.objects.get(username="townpc").panchayat.kind, "municipality")

    def test_phone_and_whatsapp_shown_in_user_lists(self):
        self.login(self.pc1a)
        self.client.post(reverse("accounts:create"), {
            "full_name": "Unit W", "username": "unitw", "password": "secret12", "new_unit_name": "Unit W",
            "panchayat": self.p1.pk, **CONTACT})
        r = self.client.get(reverse("accounts:list"))
        self.assertContains(r, "+919876543210")
        self.assertContains(r, "https://wa.me/919876543210")
        self.assertContains(r, "tel:+919876543210")
        self.login(self.super)
        r = self.client.get(reverse("accounts:directory"))
        self.assertContains(r, "https://wa.me/919876543210")
        self.assertEqual(self.client.get(reverse("accounts:directory"), {"q": "9876543210"}).status_code, 200)

    def test_unit_coordinator_cannot_create_accounts(self):
        self.login(self.u1a)
        self.assertEqual(self.client.get(reverse("accounts:create")).status_code, 403)
        self.assertEqual(self.client.post(reverse("accounts:create"), {"username": "h", "password": "secret12", "full_name": "H"}).status_code, 403)

    def test_username_unique_case_insensitive(self):
        self.login(self.super)
        r = self.client.post(reverse("accounts:create"), {"full_name": "A", "username": "ADMIN1", "password": "secret12", **CONTACT})
        self.assertEqual(r.status_code, 200)

    def test_only_admin_and_super_manage_panchayats(self):
        for user in (self.pc1a, self.u1a):
            self.login(user)
            self.assertEqual(self.client.get(reverse("accounts:panchayat_create")).status_code, 403)
        self.login(self.super)
        self.assertEqual(self.client.get(reverse("accounts:panchayat_create")).status_code, 200)
        self.login(self.admin1)
        self.assertEqual(self.client.get(reverse("accounts:panchayat_create")).status_code, 200)
        r = self.client.post(reverse("accounts:panchayat_create"), {"name": "Brand New", "kind": "panchayat"})
        self.assertEqual(r.status_code, 302)

    def test_admin_can_create_municipality(self):
        self.login(self.admin1)
        r = self.client.post(reverse("accounts:panchayat_create"), {"name": "Town Municipality", "kind": "municipality"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Panchayat.objects.get(name="Town Municipality").kind, "municipality")

    def test_admin_sees_all_panchayats(self):
        self.login(self.admin1)
        r = self.client.get(reverse("accounts:panchayats"))
        for p in (self.p1, self.p2, self.p3):
            self.assertContains(r, p.name)


class PasswordResetTests(BaseCase):
    def test_parent_can_reset_child_password(self):
        self.login(self.admin1)
        r = self.client.post(reverse("accounts:reset_password", args=[self.pc1a.pk]), {"new_password": "brandnew1"})
        self.assertEqual(r.status_code, 302)
        self.pc1a.refresh_from_db()
        self.assertTrue(self.pc1a.check_password("brandnew1"))

    def test_chain_of_reset(self):
        self.login(self.super)
        self.assertEqual(self.client.post(reverse("accounts:reset_password", args=[self.admin1.pk]), {"new_password": "brandnew1"}).status_code, 302)
        self.login(self.pc1a)
        self.assertEqual(self.client.post(reverse("accounts:reset_password", args=[self.u1a.pk]), {"new_password": "brandnew1"}).status_code, 302)

    def test_cannot_reset_non_children(self):
        cases = [
            (self.admin1, self.pc3),   # another branch
            (self.admin1, self.u1a),   # grandchild
            (self.admin1, self.super),
            (self.pc1a, self.u1b),     # same panchayat peer's unit
            (self.pc1a, self.pc1b),    # peer
        ]
        for actor, target in cases:
            self.login(actor)
            r = self.client.post(reverse("accounts:reset_password", args=[target.pk]), {"new_password": "hacked123"})
            self.assertEqual(r.status_code, 404, f"{actor} -> {target}")
            target.refresh_from_db()
            self.assertFalse(target.check_password("hacked123"))

    def test_unit_coordinator_cannot_reset(self):
        self.login(self.u1a)
        self.assertEqual(self.client.get(reverse("accounts:reset_password", args=[self.u1b.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("accounts:reset_password", args=[self.u1a.pk])).status_code, 403)

    def test_short_password_allowed_but_blank_rejected(self):
        self.login(self.admin1)
        r = self.client.post(reverse("accounts:reset_password", args=[self.pc1a.pk]), {"new_password": ""})
        self.assertEqual(r.status_code, 200)
        self.pc1a.refresh_from_db()
        self.assertTrue(self.pc1a.check_password(PASSWORD))
        r = self.client.post(reverse("accounts:reset_password", args=[self.pc1a.pk]), {"new_password": "123"})
        self.assertEqual(r.status_code, 302)
        self.pc1a.refresh_from_db()
        self.assertTrue(self.pc1a.check_password("123"))


class EditDeleteAccountTests(BaseCase):
    def test_parent_can_edit_child(self):
        self.login(self.pc1a)
        r = self.client.post(reverse("accounts:edit", args=[self.u1a.pk]),
                             {"full_name": "New Name", "username": "u1a_new", "new_unit_name": "New Unit",
                              "designation": "Convener"})
        self.assertEqual(r.status_code, 302)
        self.u1a.refresh_from_db()
        self.assertEqual((self.u1a.full_name, self.u1a.username, self.u1a.unit_name), ("New Name", "u1a_new", "New Unit"))

    def test_edit_rejects_taken_username(self):
        self.login(self.admin1)
        r = self.client.post(reverse("accounts:edit", args=[self.pc1a.pk]), {"full_name": "X", "username": "PC1B", "designation": "D"})
        self.assertEqual(r.status_code, 200)
        self.pc1a.refresh_from_db()
        self.assertEqual(self.pc1a.username, "pc1a")

    def test_cannot_edit_or_delete_non_children(self):
        self.login(self.admin1)
        for target in (self.pc3, self.u1a):
            self.assertEqual(self.client.post(reverse("accounts:edit", args=[target.pk]), {"full_name": "X", "username": "x"}).status_code, 404)
            self.assertEqual(self.client.post(reverse("accounts:delete", args=[target.pk])).status_code, 404)
            self.assertTrue(User.objects.filter(pk=target.pk).exists())

    def test_delete_blocked_when_tickets_allocated(self):
        self.login(self.pc1a)
        r = self.client.post(reverse("accounts:delete", args=[self.u1a.pk]), follow=True)
        self.assertTrue(User.objects.filter(pk=self.u1a.pk).exists())
        self.assertContains(r, "Release the books")

    def test_delete_blocked_when_children_exist(self):
        with self.assertRaises(ServiceError):
            acc.delete_account(self.admin1, self.pc1a.pk)
        self.assertTrue(User.objects.filter(pk=self.pc1a.pk).exists())

    def test_delete_unallocated_account(self):
        new = acc.create_subordinate(self.pc1a, username="u1new", password="pass12345", full_name="Fresh", new_unit_name="U")
        self.login(self.pc1a)
        r = self.client.post(reverse("accounts:delete", args=[new.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertFalse(User.objects.filter(pk=new.pk).exists())

    def test_delete_requires_post(self):
        self.login(self.pc1a)
        self.client.get(reverse("accounts:delete", args=[self.u1a.pk]))
        self.assertTrue(User.objects.filter(pk=self.u1a.pk).exists())



class RolePermissionTests(BaseCase):
    def test_url_access_matrix(self):
        matrix = {
            "accounts:list": {Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT},
            "tickets:allocations": {Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT},
            "reports:index": {Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT},
            "reports:excel": {Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT},
            "reports:pdf": {Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT},
            "core:settings": {Role.SUPER_ADMIN, Role.ADMIN},
            "collection:create": {Role.UNIT, Role.SUPER_ADMIN},
            "accounts:panchayat_create": {Role.ADMIN, Role.SUPER_ADMIN},
        }
        users = {Role.SUPER_ADMIN: self.super, Role.ADMIN: self.admin1, Role.PANCHAYAT: self.pc1a, Role.UNIT: self.u1a}
        for name, allowed in matrix.items():
            for role, user in users.items():
                self.login(user)
                status = self.client.get(reverse(name)).status_code
                if role in allowed:
                    self.assertEqual(status, 200, f"{name} as {role}")
                else:
                    self.assertEqual(status, 403, f"{name} as {role}")

    def test_admin_and_super_admin_can_update_settings(self):
        self.login(self.pc1a)
        self.assertEqual(self.client.post(reverse("core:settings"), {"ticket_price": "5"}).status_code, 403)
        self.login(self.admin1)
        self.assertEqual(self.client.post(reverse("core:settings"), {"ticket_price": "250", "payment_window_enabled": "on"}).status_code, 302)
        from core.models import SiteSettings
        self.assertEqual(str(SiteSettings.current_price()), "250.00")

    def test_super_admin_qr_code_and_payment_instructions(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from core.models import SiteSettings

        # Non-super admin cannot access settings
        self.login(self.u1a)
        self.assertEqual(self.client.get(reverse("core:settings")).status_code, 403)

        # Give admin a phone number and make an entry so u1a has requestable money
        self.admin1.phone = "+919876543210"
        self.admin1.save(update_fields=["phone"])
        self.entry(self.u1a, "Payer", quantity=1)

        # Super admin uploads QR code, sets account holder name, and payment instructions
        self.login(self.super)
        gif = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
        qr_file = SimpleUploadedFile("qr.gif", gif, content_type="image/gif")
        instructions = "1. Scan QR with GPay.\n2. Pay amount.\n3. Enter UTR reference."

        r = self.client.post(
            reverse("core:settings"),
            {
                "ticket_price": "100",
                "payment_window_enabled": "on",
                "account_holder_name": "Kondotty Youth League",
                "qr_code": qr_file,
                "payment_instructions": instructions,
            },
        )
        self.assertEqual(r.status_code, 302)

        site = SiteSettings.load()
        self.assertTrue(bool(site.qr_code))
        self.assertEqual(site.account_holder_name, "Kondotty Youth League")
        self.assertEqual(site.payment_instructions, instructions)

        # Unit Coordinator sees QR code, account holder name, and admin contact details on submit money page
        self.login(self.u1a)
        r = self.client.get(reverse("collection:submission_new"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, site.qr_code.url)
        self.assertContains(r, "Kondotty Youth League")
        self.assertContains(r, "Scan QR with GPay.")
        self.assertContains(r, self.admin1.phone)

        # Unit Coordinator sees QR info card on submissions list page
        r = self.client.get(reverse("collection:submissions"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, site.qr_code.url)

        # Unit Coordinator submits money with optional payment screenshot
        screenshot_file = SimpleUploadedFile("proof.gif", gif, content_type="image/gif")
        import uuid
        r = self.client.post(
            reverse("collection:submission_new"),
            {
                "amount": "100",
                "note": "Paid via UPI UTR 123456",
                "payment_screenshot": screenshot_file,
                "submission_key": str(uuid.uuid4()),
            },
        )
        self.assertEqual(r.status_code, 302)
        from collection.models import MoneySubmission
        sub = MoneySubmission.objects.filter(unit_coordinator=self.u1a).first()
        self.assertIsNotNone(sub)
        self.assertTrue(bool(sub.payment_screenshot))

        # Admin sees the submission and screenshot
        self.login(self.admin1)
        r = self.client.get(reverse("collection:submissions"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, sub.payment_screenshot.url)

        # Super Admin can remove the QR code
        self.login(self.super)
        r = self.client.post(
            reverse("core:settings"),
            {
                "ticket_price": "100",
                "payment_window_enabled": "on",
                "account_holder_name": "Kondotty Youth League",
                "clear_qr_code": "on",
                "payment_instructions": "Pay in cash only.",
            },
        )
        self.assertEqual(r.status_code, 302)
        site = SiteSettings.load()
        self.assertFalse(bool(site.qr_code))
        self.assertEqual(site.payment_instructions, "Pay in cash only.")

    def test_no_other_roles_exist(self):
        self.assertEqual({r.value for r in Role}, {"super_admin", "admin", "panchayat", "unit"})

    def test_area_coordinator_admin_readonly_privilege(self):
        # By default, area coordinator has_admin_readonly is False
        self.assertFalse(self.pc1a.has_admin_readonly)

        # Non-privileged area coordinator visiting home?view=admin gets normal panchayat dashboard
        self.login(self.pc1a)
        r = self.client.get(reverse("dashboard:home"), {"view": "admin"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Panchayat Dashboard")
        self.assertNotContains(r, "Admin Overview (Read-Only)")

        # Admin grants read-only Admin overview to pc1a via toggle
        self.login(self.admin1)
        r = self.client.post(reverse("accounts:toggle_admin_readonly", kwargs={"pk": self.pc1a.pk}))
        self.assertEqual(r.status_code, 302)
        self.pc1a.refresh_from_db()
        self.assertTrue(self.pc1a.has_admin_readonly)

        # Now pc1a visits dashboard home with view=admin and sees the Admin Overview (Read-Only)
        self.login(self.pc1a)
        r = self.client.get(reverse("dashboard:home"), {"view": "admin"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Admin Dashboard")
        self.assertContains(r, "Read-Only View")
        self.assertContains(r, "Admin Overview")
        self.assertContains(r, "Back to Area Dashboard")

        # pc1a visits reports and sees the option to download Admin Overview report
        r = self.client.get(reverse("reports:index"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Admin Overview Report")

        r_admin_rep = self.client.get(reverse("reports:index"), {"scope": "admin"})
        self.assertEqual(r_admin_rep.status_code, 200)
        self.assertContains(r_admin_rep, "All branches")

        r_excel = self.client.get(reverse("reports:excel"), {"scope": "admin"})
        self.assertEqual(r_excel.status_code, 200)

        r_pdf = self.client.get(reverse("reports:pdf"), {"scope": "admin"})
        self.assertEqual(r_pdf.status_code, 200)

        # But pc1a CANNOT perform Admin write operations
        # Cannot access Site Settings
        r = self.client.get(reverse("core:settings"))
        self.assertEqual(r.status_code, 403)

        # Cannot decide money submissions
        r = self.client.post(reverse("collection:submission_approve", kwargs={"pk": 1}))
        self.assertEqual(r.status_code, 403)

        # Admin can revoke the privilege via toggle
        self.login(self.admin1)
        r = self.client.post(reverse("accounts:toggle_admin_readonly", kwargs={"pk": self.pc1a.pk}))
        self.assertEqual(r.status_code, 302)
        self.pc1a.refresh_from_db()
        self.assertFalse(self.pc1a.has_admin_readonly)


class UserPhotoTests(BaseCase):
    def test_avatar_shown_when_no_photo(self):
        self.login(self.super)
        r = self.client.get(reverse("accounts:directory"))
        self.assertContains(r, "pf-avatar")
        self.assertContains(r, self.u1a.full_name[:1].upper())

    def test_upload_and_remove_photo(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.login(self.u1a)
        # 1x1 transparent GIF
        gif = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
        photo = SimpleUploadedFile("avatar.gif", gif, content_type="image/gif")
        r = self.client.post(reverse("accounts:upload_photo"), {"photo": photo})
        self.assertEqual(r.status_code, 302)
        self.u1a.refresh_from_db()
        self.assertTrue(bool(self.u1a.photo))

        # Photo visible in directory when viewed by super admin
        self.login(self.super)
        r = self.client.get(reverse("accounts:directory"))
        self.assertContains(r, self.u1a.photo.url)

        # Remove photo
        self.login(self.u1a)
        r = self.client.post(reverse("accounts:upload_photo"), {"remove_photo": "1"})
        self.assertEqual(r.status_code, 302)
        self.u1a.refresh_from_db()
        self.assertFalse(bool(self.u1a.photo))

    def test_upload_photo_size_limit(self):
        import io
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.login(self.u1a)
        buf = io.BytesIO()
        img = Image.new("RGB", (2000, 2000), color="green")
        img.save(buf, format="BMP")
        large_photo = SimpleUploadedFile("large.bmp", buf.getvalue(), content_type="image/bmp")
        r = self.client.post(reverse("accounts:upload_photo"), {"photo": large_photo})
        self.assertEqual(r.status_code, 302)
        self.u1a.refresh_from_db()
        self.assertFalse(bool(self.u1a.photo))


class VisibilityTests(BaseCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.c1a, _ = cls.entry(cls.u1a, "Alice")
        cls.c1b, _ = cls.entry(cls.u1b, "Bob")
        cls.c2, _ = cls.entry(cls.u2, "Carol")
        cls.c3, _ = cls.entry(cls.u3, "Dave")

    def names(self, response):
        return {n for n in ("Alice", "Bob", "Carol", "Dave") if n in response.content.decode()}

    def test_super_admin_sees_everything(self):
        self.login(self.super)
        self.assertEqual(self.names(self.client.get(reverse("collection:list"))), {"Alice", "Bob", "Carol", "Dave"})

    def test_admins_see_everything_across_branches(self):
        # Admins are not part of any panchayat: every Admin sees all tickets, collections and recipients.
        for admin in (self.admin1, self.admin2):
            self.login(admin)
            self.assertEqual(self.names(self.client.get(reverse("collection:list"))), {"Alice", "Bob", "Carol", "Dave"})
            self.assertEqual(self.client.get(reverse("collection:detail", args=[self.c3[0].pk])).status_code, 200)
            self.assertEqual(self.client.get(reverse("collection:detail", args=[self.c1a[0].pk])).status_code, 200)
            self.assertEqual(self.client.get(reverse("collection:recipient_detail", args=[self.c3[0].recipient_id])).status_code, 200)

    def test_admins_share_subordinate_details(self):
        self.login(self.admin1)
        r = self.client.get(reverse("accounts:list"))
        for pc in (self.pc1a, self.pc2, self.pc3):  # includes another Admin's Area Coordinator
            self.assertContains(r, pc.username)
        r = self.client.get(reverse("accounts:directory"))
        for u in (self.admin2, self.pc3, self.u3):
            self.assertContains(r, u.username)

    def test_same_panchayat_coordinators_see_each_other_fully(self):
        for pc in (self.pc1a, self.pc1b):
            self.login(pc)
            r = self.client.get(reverse("collection:list"))
            self.assertEqual(self.names(r), {"Alice", "Bob"})
            self.assertContains(r, "+919876543210")      # phone / whatsapp
            detail = self.client.get(reverse("collection:detail", args=[self.c1a[0].pk if pc == self.pc1b else self.c1b[0].pk]))
            self.assertEqual(detail.status_code, 200)
            r = self.client.get(reverse("collection:recipients"))
            self.assertEqual(self.names(r), {"Alice", "Bob"})

    def test_panchayat_coordinator_blocked_from_other_panchayat(self):
        self.login(self.pc1a)
        self.assertEqual(self.client.get(reverse("collection:detail", args=[self.c2[0].pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("collection:detail", args=[self.c3[0].pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("collection:recipient_detail", args=[self.c2[0].recipient_id])).status_code, 404)
        r = self.client.get(reverse("search:search"), {"q": "Carol"})
        self.assertEqual(r.context["results"].paginator.count, 0)
        self.assertIsNone(r.context["ticket"])

    def test_peer_panchayat_dashboard_shows_unit_rows_of_same_panchayat(self):
        self.login(self.pc1a)
        r = self.client.get(reverse("dashboard:home"))
        self.assertContains(r, "U1B")  # u1b's name (title-cased) visible
        self.assertContains(r, "Pc1B")
        self.assertNotContains(r, "U2")

    def test_unit_coordinator_isolation(self):
        self.login(self.u1a)
        self.assertEqual(self.names(self.client.get(reverse("collection:list"))), {"Alice"})
        self.assertEqual(self.names(self.client.get(reverse("collection:recipients"))), {"Alice"})
        self.assertEqual(self.client.get(reverse("search:search"), {"q": "o"}).context["results"].paginator.count, 0)
        self.assertEqual(self.client.get(reverse("search:search"), {"q": "Bob"}).context["results"].paginator.count, 0)
        self.assertEqual(self.client.get(reverse("search:search"), {"q": "Alice"}).context["results"].paginator.count, 1)
        self.assertEqual(self.client.get(reverse("collection:detail", args=[self.c1b[0].pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("collection:recipient_detail", args=[self.c1b[0].recipient_id])).status_code, 404)
        self.assertEqual(self.client.get(reverse("collection:add_ticket", args=[self.c1b[0].recipient_id])).status_code, 404)

    def test_unit_ticket_search_limited_to_own(self):
        self.login(self.u1a)
        r = self.client.get(reverse("search:search"), {"q": "00003"})  # u1b range (3001+)? no, 3 is u1a's
        self.assertContains(r, "00003")
        r = self.client.get(reverse("search:search"), {"q": "03001"})
        self.assertContains(r, "No coupon with this number")

    def test_ticket_search_shows_full_path(self):
        self.login(self.super)
        r = self.client.get(reverse("search:search"), {"q": self.c1a[0].ticket_id})
        self.assertContains(r, "Admin1")
        self.assertContains(r, "Pc1A")
        self.assertContains(r, "U1A")
        self.assertContains(r, "Alice")
        self.assertContains(r, "Distributed")

    def test_search_by_phone_whatsapp_name(self):
        self.login(self.admin1)
        for q in ("9876543210", "+919876543210", "Alice"):
            self.assertIn("Alice", self.client.get(reverse("search:search"), {"q": q}).content.decode(), q)
