"""Shared test helpers: builds the standard hierarchy.

Branch layout used by most tests::

    super (Super Admin)
      admin1 -> panchayat P1: pc1a, pc1b (same panchayat) ; unit u1a (under pc1a), u1b (under pc1b)
             -> panchayat P2: pc2 ; unit u2
      admin2 -> panchayat P3: pc3 ; unit u3
"""
from datetime import date
from decimal import Decimal

from django.test import TestCase

from accounts.models import Panchayat, Role, Unit, User
from accounts import services as acc
from collection import services as col
from core.models import SiteSettings
from tickets import services as tk
from tickets.models import Ticket

PASSWORD = "pass1234"


def make_user(username, role, parent=None, panchayat=None, unit_name=""):
    unit = Unit.objects.get_or_create(panchayat=panchayat, name=unit_name)[0] if unit_name else None
    user = User(username=username, full_name=username.title(), role=role, parent=parent,
                panchayat=panchayat, unit=unit)
    user.set_password(PASSWORD)
    user.save()
    return user


class HierarchyMixin:
    @classmethod
    def build_hierarchy(cls, init_tickets=True):
        if init_tickets:
            tk.initialize_tickets()
        SiteSettings.objects.update_or_create(pk=1, defaults={"ticket_price": Decimal("100.00")})
        cls.super = make_user("super", Role.SUPER_ADMIN)
        cls.admin1 = make_user("admin1", Role.ADMIN, cls.super)
        cls.admin2 = make_user("admin2", Role.ADMIN, cls.super)
        cls.p1 = Panchayat.objects.create(name="Kondotty")
        cls.p2 = Panchayat.objects.create(name="Pulikkal")
        cls.p3 = Panchayat.objects.create(name="Vazhayoor")
        cls.pc1a = make_user("pc1a", Role.PANCHAYAT, cls.admin1, cls.p1)
        cls.pc1b = make_user("pc1b", Role.PANCHAYAT, cls.admin1, cls.p1)
        cls.pc2 = make_user("pc2", Role.PANCHAYAT, cls.admin1, cls.p2)
        cls.pc3 = make_user("pc3", Role.PANCHAYAT, cls.admin2, cls.p3)
        cls.u1a = make_user("u1a", Role.UNIT, cls.pc1a, cls.p1, "Unit 1A")
        cls.u1b = make_user("u1b", Role.UNIT, cls.pc1b, cls.p1, "Unit 1B")
        cls.u2 = make_user("u2", Role.UNIT, cls.pc2, cls.p2, "Unit 2")
        cls.u3 = make_user("u3", Role.UNIT, cls.pc3, cls.p3, "Unit 3")

    @classmethod
    def allocate_all(cls):
        # Same coupon numbers as before, expressed as whole books (1 book = 50 coupons).
        tk.assign_books(cls.super, cls.admin1.pk, range(1, 201))      # 00001-10000
        tk.assign_books(cls.super, cls.admin2.pk, range(201, 401))    # 10001-20000
        tk.assign_books(cls.admin1, cls.pc1a.pk, range(1, 61))        # 00001-03000
        tk.assign_books(cls.admin1, cls.pc1b.pk, range(61, 121))      # 03001-06000
        tk.assign_books(cls.admin1, cls.pc2.pk, range(121, 161))      # 06001-08000
        tk.assign_books(cls.admin2, cls.pc3.pk, range(201, 241))      # 10001-12000
        tk.assign_books(cls.pc1a, cls.u1a.pk, [1, 2])                 # 00001-00100
        tk.assign_books(cls.pc1b, cls.u1b.pk, [61, 62])               # 03001-03100
        tk.assign_books(cls.pc2, cls.u2.pk, [121, 122])               # 06001-06100
        tk.assign_books(cls.pc3, cls.u3.pk, [201, 202])               # 10001-10100

    @staticmethod
    def entry(unit, name="Mohammed", quantity=1, key=None, **extra):
        if quantity > col.MAX_TICKETS_PER_ENTRY:  # bulk helper: several entries for the same recipient name
            result = None
            while quantity > 0:
                step = min(quantity, col.MAX_TICKETS_PER_ENTRY)
                result = HierarchyMixin.entry(unit, name, step, None, **extra)
                quantity -= step
            return result
        extra.pop("method", None)
        extra.pop("ref", None)
        collected_on = extra.pop("collected_on", date.today())
        recipient_data = extra.pop("recipient_data", {
            "name": name, "phone": "+919876543210", "whatsapp": "+919876543210",
            "address": "Main Road, Kondotty"
        })
        return col.record_collection(
            unit,
            recipient_data=recipient_data,
            collected_on=collected_on,
            quantity=quantity, submission_key=key, **extra,
        )


class BaseCase(HierarchyMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.build_hierarchy()
        cls.allocate_all()

    def login(self, user):
        self.client.logout()
        assert self.client.login(username=user.username, password=PASSWORD)
