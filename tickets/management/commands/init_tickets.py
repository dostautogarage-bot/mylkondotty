from django.core.management.base import BaseCommand

from tickets.services import initialize_tickets, total_tickets


class Command(BaseCommand):
    help = "Create the coupon rows for the configured total (books of 50). Safe to run repeatedly."

    def handle(self, *args, **options):
        created = initialize_tickets()
        self.stdout.write(self.style.SUCCESS(f"{created} coupons created; {total_tickets()} coupons in total."))
