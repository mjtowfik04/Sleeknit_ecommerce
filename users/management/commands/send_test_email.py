"""python manage.py send_test_email you@example.com — SMTP ঠিক আছে কিনা (production env দিয়ে চালান)"""
from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Send a test email using the configured SMTP settings"

    def add_arguments(self, parser):
        parser.add_argument("recipient")

    def handle(self, *args, **options):
        if not settings.FRONTEND_URL:
            self.stderr.write("সতর্কতা: FRONTEND_URL খালি, reset মেইলে ক্লিক করার লিংক যাবে না।")
        try:
            send_mail("Sleeknit SMTP test", "SMTP is working.",
                      settings.DEFAULT_FROM_EMAIL, [options["recipient"]])
        except Exception as error:  # noqa: BLE001
            raise CommandError(f"পাঠানো যায়নি: {type(error).__name__}: {error}")
        self.stdout.write("SMTP server মেইল গ্রহণ করেছে। এবার inbox ও spam দেখুন।")
