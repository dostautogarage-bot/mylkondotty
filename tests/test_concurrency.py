"""Concurrency tests.

They use real threads and ``TransactionTestCase`` (commits are real). They run on SQLite by
default and on PostgreSQL when started with ``DB_ENGINE=postgresql`` – see README
("PostgreSQL concurrency test procedure"). Correctness never relies on SQLite locking:
the conditional UPDATE + row-count check is what guarantees uniqueness.
"""
import threading
import uuid
from datetime import date
from decimal import Decimal

from django.db import connection, connections
from django.db.utils import OperationalError
from django.test import TransactionTestCase

from accounts.models import Panchayat, Role
from collection import services as col
from collection.models import Collection
from core.exceptions import ServiceError
from tickets import services as tk
from tickets.models import Ticket

from .helpers import HierarchyMixin, make_user

THREADS = 12


def run_parallel(worker, n=THREADS):
    """Run ``worker(i)`` in n threads released at the same moment. Returns list of results/exceptions."""
    barrier = threading.Barrier(n)
    results = [None] * n

    def target(i):
        try:
            barrier.wait()
            # SQLite may report a transient lock under contention: retry like a client would.
            for attempt in range(30):
                try:
                    results[i] = ("ok", worker(i))
                    break
                except OperationalError:
                    continue
            else:
                results[i] = ("error", OperationalError("database stayed locked"))
        except ServiceError as exc:
            results[i] = ("service_error", exc)
        except Exception as exc:  # pragma: no cover
            results[i] = ("error", exc)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=target, args=(i,)) for i in range(n)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    return results


class ConcurrentDistributionTests(HierarchyMixin, TransactionTestCase):
    def setUp(self):
        self.build_hierarchy()
        self.allocate_all()

    def test_concurrent_entries_get_distinct_consecutive_tickets(self):
        results = run_parallel(lambda i: self.entry(self.u1a, f"R{i}", key=uuid.uuid4())[0][0].ticket_id)
        self.assertEqual([r[0] for r in results], ["ok"] * THREADS, results)
        tickets = sorted(r[1] for r in results)
        self.assertEqual(tickets, list(range(1, THREADS + 1)))  # no duplicates, no gaps
        self.assertEqual(Collection.objects.count(), THREADS)
        self.assertEqual(Ticket.objects.filter(status="distributed").count(), THREADS)

    def test_concurrent_entries_when_few_tickets_remain(self):
        self.entry(self.u1a, quantity=95)  # 5 left
        results = run_parallel(lambda i: self.entry(self.u1a, f"R{i}", key=uuid.uuid4())[0][0].ticket_id)
        ok = [r for r in results if r[0] == "ok"]
        refused = [r for r in results if r[0] == "service_error"]
        self.assertEqual(len(ok), 5, results)
        self.assertEqual(len(refused), THREADS - 5)
        self.assertEqual(sorted(r[1] for r in ok), [96, 97, 98, 99, 100])
        self.assertEqual(Collection.objects.count(), 100)
        self.assertEqual(Ticket.objects.filter(unit_coordinator=self.u1a, status="distributed").count(), 100)

    def test_concurrent_double_submit_same_key_creates_one(self):
        key = uuid.uuid4()
        results = run_parallel(lambda i: [c.ticket_id for c in self.entry(self.u1a, "Same", key=key)[0]])
        self.assertTrue(all(r[0] == "ok" for r in results), results)
        self.assertEqual({tuple(r[1]) for r in results}, {(1,)})
        self.assertEqual(Collection.objects.count(), 1)

    def test_units_in_parallel_do_not_interfere(self):
        units = [self.u1a, self.u1b, self.u2, self.u3]
        results = run_parallel(lambda i: self.entry(units[i % 4], f"R{i}", key=uuid.uuid4())[0][0].ticket_id, 12)
        self.assertTrue(all(r[0] == "ok" for r in results), results)
        all_tickets = [r[1] for r in results]
        self.assertEqual(len(set(all_tickets)), 12)
        for unit in units:
            self.assertEqual(Collection.objects.filter(unit_coordinator=unit).count(), 3)
            numbers = sorted(Collection.objects.filter(unit_coordinator=unit).values_list("ticket_id", flat=True))
            start = {self.u1a.pk: 1, self.u1b.pk: 3001, self.u2.pk: 6001, self.u3.pk: 10001}[unit.pk]
            self.assertEqual(numbers, [start, start + 1, start + 2])


class ConcurrentAllocationTests(HierarchyMixin, TransactionTestCase):
    def setUp(self):
        self.build_hierarchy()
        self.extra = [make_user(f"extra{i}", Role.ADMIN, self.super) for i in range(8)]

    def test_concurrent_overlapping_allocations_only_one_wins(self):
        targets = self.extra
        results = run_parallel(lambda i: tk.assign_books(self.super, targets[i].pk, range(1, 21))[1], len(targets))
        winners = [r for r in results if r[0] == "ok"]
        self.assertEqual(len(winners), 1, results)
        self.assertEqual(Ticket.objects.filter(admin__isnull=False).count(), 1000)
        self.assertEqual(Ticket.objects.filter(admin__isnull=False).values("admin").distinct().count(), 1)

    def test_concurrent_partially_overlapping_allocations_never_overlap(self):
        targets = self.extra
        # each request overlaps its neighbours (books i*8+1 .. i*8+20)
        results = run_parallel(
            lambda i: tk.assign_books(self.super, targets[i].pk, range(1 + i * 8, 21 + i * 8))[1], len(targets)
        )
        won = sum(r[1] for r in results if r[0] == "ok")
        self.assertGreater(won, 0)
        self.assertEqual(Ticket.objects.filter(admin__isnull=False).count(), won)
        for book in range(1, 100):  # a book is never split between two admins
            holders = set(Ticket.objects.filter(book=book).values_list("admin_id", flat=True))
            self.assertEqual(len(holders), 1, book)

    def test_same_user_assigned_different_books_concurrently(self):
        target = self.extra[0]
        results = run_parallel(lambda i: tk.assign_books(self.super, target.pk, [i + 1])[1], 6)
        self.assertEqual(len([r for r in results if r[0] == "ok"]), 6, results)
        self.assertEqual(Ticket.objects.filter(admin=target).count(), 6 * 50)

    def test_same_book_assigned_concurrently_only_once(self):
        results = run_parallel(lambda i: tk.assign_books(self.super, self.extra[i].pk, [7])[1], 6)
        self.assertEqual(len([r for r in results if r[0] == "ok"]), 1, results)
        self.assertEqual(Ticket.objects.filter(book=7, admin__isnull=False).count(), 50)
