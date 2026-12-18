from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from accounts.models import Role
from core.exceptions import ServiceError
from core.models import SiteSettings
from core.utils import format_ticket
from notifications.models import Notification
from tickets import services as tk
from tickets.models import BOOK_SIZE, Ticket, TicketStatus, book_of

from .helpers import BaseCase, HierarchyMixin


class CouponInitTests(TestCase):
    def test_default_total_generated_with_leading_zeros(self):
        tk.initialize_tickets()
        self.assertEqual(Ticket.objects.count(), 30000)
        self.assertEqual(tk.initialize_tickets(), 0)  # idempotent
        self.assertEqual(format_ticket(1), "00001")
        self.assertEqual(Ticket.objects.first().serial, "00001")

    def test_book_numbering(self):
        self.assertEqual(BOOK_SIZE, 50)
        self.assertEqual([book_of(n) for n in (1, 50, 51, 100, 101)], [1, 1, 2, 2, 3])
        self.assertEqual(tk.book_range(1), (1, 50))
        self.assertEqual(tk.book_range(2), (51, 100))
        tk.initialize_tickets()
        self.assertEqual(Ticket.objects.filter(book=1).count(), 50)
        self.assertEqual(tk.book_count(), 600)

    def test_non_positive_numbers_rejected_by_db(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Ticket.objects.create(number=0)


class ConfigureTotalTests(HierarchyMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.build_hierarchy()

    def test_forty_thousand_coupons_is_eight_hundred_books(self):
        created, removed = tk.set_total_coupons(self.super, 40000)
        self.assertEqual((created, removed), (10000, 0))
        self.assertEqual(SiteSettings.current_total(), 40000)
        self.assertEqual(Ticket.objects.count(), 40000)
        self.assertEqual(tk.book_count(), 800)
        self.assertEqual(Ticket.objects.filter(book=800).count(), 50)
        self.assertEqual(Ticket.objects.get(number=40000).book, 800)

    def test_admin_may_configure_but_coordinators_may_not(self):
        tk.set_total_coupons(self.admin1, 30050)
        self.assertEqual(Ticket.objects.count(), 30050)
        for user in (self.pc1a, self.u1a):
            with self.assertRaises(ServiceError):
                tk.set_total_coupons(user, 40000)

    def test_total_must_be_whole_books(self):
        for bad in (30025, 0, 10, "x", None):
            with self.assertRaises(ServiceError, msg=bad):
                tk.set_total_coupons(self.super, bad)

    def test_lowering_removes_only_unassigned_books(self):
        tk.set_total_coupons(self.super, 1000)
        self.assertEqual(Ticket.objects.count(), 1000)
        tk.assign_books(self.super, self.admin1.pk, [20])  # coupons 951-1000
        for lower in (500, 950):  # both would drop assigned book 20
            with self.assertRaises(ServiceError):
                tk.set_total_coupons(self.super, lower)
        self.assertEqual(Ticket.objects.count(), 1000)
        tk.release_books(self.super, self.admin1.pk)  # takes book 20 back
        created, removed = tk.set_total_coupons(self.super, 950)
        self.assertEqual((created, removed), (0, 50))

    def test_configure_view(self):
        self.client.login(username="admin1", password="pass1234")
        r = self.client.post(reverse("tickets:configure"), {"total_coupons": 31000})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Ticket.objects.count(), 31000)
        r = self.client.post(reverse("tickets:configure"), {"total_coupons": 31010})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Ticket.objects.count(), 31000)
        self.client.login(username="pc1a", password="pass1234")
        self.assertEqual(self.client.get(reverse("tickets:configure")).status_code, 403)


class BookAssignmentTests(HierarchyMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.build_hierarchy()

    def test_full_hierarchy_and_coupons_get_path(self):
        self.allocate_all()
        t = Ticket.objects.get(number=50)
        self.assertEqual((t.admin_id, t.panchayat_coordinator_id, t.unit_coordinator_id, t.panchayat_id),
                         (self.admin1.pk, self.pc1a.pk, self.u1a.pk, self.p1.pk))
        t = Ticket.objects.get(number=200)  # pc1a but not yet given to a unit
        self.assertEqual((t.admin_id, t.panchayat_coordinator_id, t.unit_coordinator_id), (self.admin1.pk, self.pc1a.pk, None))
        self.assertIsNone(Ticket.objects.get(number=25000).admin_id)
        self.assertEqual(Ticket.objects.get(number=15000).admin_id, self.admin2.pk)

    def test_assignment_creates_notification_with_books(self):
        tk.assign_books(self.super, self.admin1.pk, [1, 2, 3, 7])
        n = Notification.objects.get(recipient=self.admin1)
        self.assertEqual((n.books, n.coupon_count, n.is_read, n.sender_id), ("1–3, 7", 200, False, self.super.pk))
        self.assertEqual(n.count, 200)
        self.assertEqual(Ticket.objects.filter(admin=self.admin1).count(), 200)

    def test_no_book_goes_to_two_holders(self):
        tk.assign_books(self.super, self.admin1.pk, [1, 2])
        for books in ([2], [1, 3], [2, 3]):
            with self.assertRaises(ServiceError, msg=books):
                tk.assign_books(self.super, self.admin2.pk, books)
        self.assertFalse(Ticket.objects.filter(admin=self.admin2).exists())  # failed attempts change nothing
        self.assertFalse(Notification.objects.filter(recipient=self.admin2).exists())
        tk.assign_books(self.super, self.admin2.pk, [3])
        self.assertEqual(Ticket.objects.filter(admin=self.admin2).count(), 50)

    def test_additional_books_can_be_added_later(self):
        tk.assign_books(self.super, self.admin1.pk, [1])
        tk.assign_books(self.super, self.admin1.pk, [5])
        self.assertEqual(tk.held_book_numbers(self.admin1), [1, 5])

    def test_cannot_assign_books_not_held(self):
        tk.assign_books(self.super, self.admin1.pk, range(1, 21))
        for books in ([21], [19, 21], [900]):
            with self.assertRaises(ServiceError, msg=books):
                tk.assign_books(self.admin1, self.pc1a.pk, books)
        tk.assign_books(self.admin1, self.pc1a.pk, [19, 20])
        with self.assertRaises(ServiceError):
            tk.assign_books(self.admin1, self.pc1b.pk, [20])  # already handed to pc1a
        self.assertEqual(tk.assignable_books(self.admin1), list(range(1, 19)))

    def test_invalid_books(self):
        for books in ([], [0], [-1], [601], ["a"]):
            with self.assertRaises(ServiceError, msg=books):
                tk.assign_books(self.super, self.admin1.pk, books)

    def test_target_must_be_valid_subordinate_role_and_panchayat(self):
        tk.assign_books(self.super, self.admin1.pk, range(1, 21))
        tk.assign_books(self.admin1, self.pc1a.pk, range(1, 11))
        for allocator, target in ((self.admin1, self.u1a), (self.super, self.pc1a),
                                  (self.pc1a, self.u2), (self.pc1a, self.pc1b), (self.admin1, self.admin2)):
            with self.assertRaises(ServiceError, msg=f"{allocator}->{target}"):
                tk.assign_books(allocator, target.pk, [1])

    def test_admin_can_assign_to_any_area_coordinator_and_pc_to_same_panchayat_unit(self):
        tk.assign_books(self.super, self.admin1.pk, range(1, 6))
        tk.assign_books(self.super, self.admin2.pk, range(6, 11))
        # admin1 can assign to pc3 (created by admin2), and admin2 can assign to pc3 too
        tk.assign_books(self.admin1, self.pc3.pk, [1])
        tk.assign_books(self.admin2, self.pc3.pk, [6])
        self.assertEqual(Ticket.objects.filter(panchayat_coordinator=self.pc3).count(), 100)
        # admin1 releasing from pc3 only releases admin1's book (1), leaving admin2's book (6)
        _t, released_books, count = tk.release_books(self.admin1, self.pc3.pk)
        self.assertEqual((released_books, count), ([1], 50))
        self.assertEqual(Ticket.objects.filter(panchayat_coordinator=self.pc3).count(), 50)
        # pc1a can assign to u1b (same panchayat, created by pc1b)
        tk.assign_books(self.admin1, self.pc1a.pk, [2])
        tk.assign_books(self.pc1a, self.u1b.pk, [2])
        self.assertEqual(Ticket.objects.filter(unit_coordinator=self.u1b).count(), 50)

    def test_second_super_admin_can_assign_to_admin_created_by_another_super_admin(self):
        from .helpers import make_user
        super2 = make_user("super2", Role.SUPER_ADMIN)
        self.client.force_login(super2)
        allocate_url = reverse("tickets:allocate", args=[self.admin1.pk])
        self.assertContains(self.client.get(reverse("accounts:list")), allocate_url)
        self.assertContains(self.client.get(reverse("accounts:directory")), allocate_url)
        r = self.client.post(allocate_url, {"books": "1"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Ticket.objects.filter(admin=self.admin1).count(), 50)

    def test_unit_coordinator_cannot_assign(self):
        tk.assign_books(self.super, self.admin1.pk, range(1, 21))
        tk.assign_books(self.admin1, self.pc1a.pk, range(1, 11))
        tk.assign_books(self.pc1a, self.u1a.pk, [1, 2])
        with self.assertRaises(ServiceError):
            tk.assign_books(self.u1a, self.u1b.pk, [1])

    def test_subordinate_without_books_cannot_assign(self):
        with self.assertRaises(ServiceError):
            tk.assign_books(self.admin1, self.pc1a.pk, [1])

    def test_assign_all_pending_leaves_earlier_assignments_alone(self):
        # Super Admin: books 1-3 already with admin1; "all pending" must give admin2 only the rest.
        tk.assign_books(self.super, self.admin1.pk, [1, 2, 3])
        before = set(Ticket.objects.filter(admin=self.admin1).values_list("number", flat=True))
        books, count = tk.assign_books(self.super, self.admin2.pk, None)
        self.assertNotIn(1, books)
        self.assertEqual(count, (tk.book_count() - 3) * 50)
        self.assertEqual(set(Ticket.objects.filter(admin=self.admin1).values_list("number", flat=True)), before)
        self.assertEqual(Ticket.objects.filter(admin=self.admin2).count(), count)
        self.assertFalse(Ticket.objects.filter(admin__isnull=True).exists())
        n = Notification.objects.get(recipient=self.admin2)
        self.assertEqual(n.coupon_count, count)

    def test_assign_all_pending_for_normal_admin_keeps_passed_on_books(self):
        tk.assign_books(self.super, self.admin1.pk, range(1, 21))
        tk.assign_books(self.admin1, self.pc1a.pk, [1, 2])
        tk.assign_books(self.pc1a, self.u1a.pk, [1])
        given = set(Ticket.objects.filter(panchayat_coordinator=self.pc1a).values_list("number", flat=True))
        books, count = tk.assign_books(self.admin1, self.pc1b.pk, None)
        self.assertEqual(books, list(range(3, 21)))
        self.assertEqual(count, 18 * 50)
        self.assertEqual(set(Ticket.objects.filter(panchayat_coordinator=self.pc1a).values_list("number", flat=True)), given)
        self.assertEqual(Ticket.objects.filter(unit_coordinator=self.u1a).count(), 50)  # unit assignment untouched
        self.assertEqual(tk.allocation_summary(self.admin1)["free_count"], 0)
        # an Area Coordinator can do the same one level down
        books, count = tk.assign_books(self.pc1a, self.u1a.pk, None)
        self.assertEqual((books, count), ([2], 50))
        self.assertEqual(Ticket.objects.filter(unit_coordinator=self.u1a).count(), 100)

    def test_assign_all_pending_when_nothing_pending(self):
        with self.assertRaises(ServiceError):
            tk.assign_books(self.admin1, self.pc1a.pk, None)  # admin1 holds nothing
        tk.assign_books(self.super, self.admin1.pk, [1])
        tk.assign_books(self.admin1, self.pc1a.pk, None)
        with self.assertRaises(ServiceError):
            tk.assign_books(self.admin1, self.pc1b.pk, None)  # everything already passed on
        self.assertEqual(Ticket.objects.filter(panchayat_coordinator=self.pc1a).count(), 50)

    def test_release_books(self):
        tk.assign_books(self.super, self.admin1.pk, [1, 2])
        tk.assign_books(self.admin1, self.pc1a.pk, [1])
        with self.assertRaises(ServiceError):  # pc1a holds book 1 → downstream
            tk.release_books(self.super, self.admin1.pk)
        tk.release_books(self.admin1, self.pc1a.pk)
        self.assertFalse(tk.holds_coupons(self.pc1a))
        tk.release_books(self.super, self.admin1.pk)
        self.assertFalse(tk.holds_coupons(self.admin1))
        tk.assign_books(self.super, self.admin2.pk, [1, 2])  # free again

    def test_release_refused_after_unit_issued_coupon(self):
        self.allocate_all()
        self.entry(self.u1a)
        with self.assertRaises(ServiceError):
            tk.release_books(self.pc1a, self.u1a.pk)

    def test_coupon_path_constraints_in_db(self):
        tk.initialize_tickets()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Ticket.objects.filter(pk=1).update(unit_coordinator=self.u1a)  # unit without pc/admin
        with self.assertRaises(IntegrityError), transaction.atomic():
            Ticket.objects.filter(pk=1).update(status=TicketStatus.DISTRIBUTED)  # distributed without unit

    def test_summary(self):
        tk.assign_books(self.super, self.admin1.pk, [1, 2, 3, 4])
        tk.assign_books(self.admin1, self.pc1a.pk, [2])
        s = tk.allocation_summary(self.admin1)
        self.assertEqual((s["owned_count"], s["given_count"], s["free_count"]), (200, 50, 150))
        self.assertEqual(s["free_books"], [1, 3, 4])
        self.assertEqual(s["free_books_text"], "1, 3–4")


class AllocationViewTests(BaseCase):
    @classmethod
    def setUpTestData(cls):
        cls.build_hierarchy()
        tk.assign_books(cls.super, cls.admin1.pk, range(1, 21))

    def test_book_picker_page_and_submit(self):
        self.login(self.admin1)
        r = self.client.get(reverse("tickets:allocate", args=[self.pc1a.pk]))
        self.assertContains(r, "data-book-input")
        r = self.client.post(reverse("tickets:allocate", args=[self.pc1a.pk]), {"books": "1-5, 8"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Ticket.objects.filter(panchayat_coordinator=self.pc1a).count(), 6 * 50)
        # the same books cannot be assigned again to somebody else
        r = self.client.post(reverse("tickets:allocate", args=[self.pc1b.pk]), {"books": "5-9"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Ticket.objects.filter(panchayat_coordinator=self.pc1b).exists())

    def test_assign_pending_view(self):
        self.login(self.admin1)
        self.client.post(reverse("tickets:allocate", args=[self.pc1a.pk]), {"books": "1-5"})
        url = reverse("tickets:allocate_pending", args=[self.pc1b.pk])
        self.client.get(url)  # GET never assigns
        self.assertFalse(Ticket.objects.filter(panchayat_coordinator=self.pc1b).exists())
        r = self.client.post(url)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Ticket.objects.filter(panchayat_coordinator=self.pc1b).count(), 15 * 50)
        self.assertEqual(Ticket.objects.filter(panchayat_coordinator=self.pc1a).count(), 5 * 50)
        # nothing left: friendly error, no change
        r = self.client.post(reverse("tickets:allocate_pending", args=[self.pc1a.pk]), follow=True)
        self.assertContains(r, "no unassigned coupons")
        self.assertEqual(Ticket.objects.filter(panchayat_coordinator=self.pc1a).count(), 5 * 50)

    def test_assign_pending_view_scope_and_buttons(self):
        self.login(self.admin1)
        self.assertEqual(self.client.post(reverse("tickets:allocate_pending", args=[self.u1a.pk])).status_code, 404)
        self.assertFalse(Ticket.objects.filter(unit_coordinator=self.u1a).exists())
        self.assertContains(self.client.get(reverse("tickets:allocations")), "Assign all pending")
        self.assertContains(self.client.get(reverse("tickets:allocate", args=[self.pc1a.pk])), "Assign all pending")
        self.login(self.u1a)
        self.assertEqual(self.client.post(reverse("tickets:allocate_pending", args=[self.u1b.pk])).status_code, 403)
        self.login(self.super)
        r = self.client.post(reverse("tickets:allocate_pending", args=[self.admin2.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Ticket.objects.filter(admin=self.admin1).count(), 20 * 50)  # admin1's books untouched
        self.assertFalse(Ticket.objects.filter(admin__isnull=True).exists())

    def test_more_books_can_be_added(self):
        self.login(self.admin1)
        self.client.post(reverse("tickets:allocate", args=[self.pc1a.pk]), {"books": "1-5"})
        r = self.client.post(reverse("tickets:allocate", args=[self.pc1a.pk]), {"books": "6-7"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Ticket.objects.filter(panchayat_coordinator=self.pc1a).count(), 7 * 50)

    def test_invalid_input_shown(self):
        self.login(self.admin1)
        r = self.client.post(reverse("tickets:allocate", args=[self.pc1a.pk]), {"books": "abc"})
        self.assertEqual(r.status_code, 200)
        r = self.client.post(reverse("tickets:allocate", args=[self.pc1a.pk]), {"books": "500"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Ticket.objects.filter(panchayat_coordinator=self.pc1a).exists())

    def test_idor_on_allocate_url(self):
        self.login(self.admin1)
        self.assertEqual(self.client.get(reverse("tickets:allocate", args=[self.u1a.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("tickets:allocate", args=[self.u1a.pk]),
                                          {"books": "1"}).status_code, 404)
        self.assertEqual(self.client.get(reverse("tickets:allocate", args=[self.pc3.pk])).status_code, 200)
        self.login(self.pc1a)
        self.assertEqual(self.client.get(reverse("tickets:allocate", args=[self.pc1b.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("tickets:allocate", args=[self.u2.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("tickets:allocate", args=[self.u1b.pk])).status_code, 200)
        self.login(self.u1a)
        self.assertEqual(self.client.get(reverse("tickets:allocate", args=[self.u1b.pk])).status_code, 403)

    def test_notification_view_and_read_status(self):
        self.login(self.admin1)
        r = self.client.get(reverse("notifications:list"))
        self.assertContains(r, "1–20")
        n = Notification.objects.get(recipient=self.admin1)
        # another user cannot mark it read
        self.login(self.admin2)
        self.assertEqual(self.client.post(reverse("notifications:mark_read", args=[n.pk])).status_code, 404)
        self.login(self.admin1)
        self.client.post(reverse("notifications:mark_read", args=[n.pk]))
        n.refresh_from_db()
        self.assertTrue(n.is_read)

    def test_overview_and_books_pages(self):
        self.login(self.admin1)
        self.client.post(reverse("tickets:allocate", args=[self.pc1a.pk]), {"books": "1"})
        r = self.client.get(reverse("tickets:allocations"))
        self.assertContains(r, "Coupon")
        r = self.client.get(reverse("tickets:books"))
        self.assertEqual(r.status_code, 200)
        r = self.client.get(reverse("tickets:list") + "?book=1")
        self.assertContains(r, "00001")
        for user in (self.super, self.pc1a, self.u1a):
            self.login(user)
            self.assertEqual(self.client.get(reverse("tickets:books")).status_code, 200)
