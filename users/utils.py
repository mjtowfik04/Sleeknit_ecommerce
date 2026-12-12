import secrets
from datetime import timedelta
from django.utils import timezone
from django.contrib.auth.hashers import make_password
from django.core.mail import send_mail
from django.conf import settings
from .models import EmailOTP


def generate_and_send_otp(user):

    # Generate 6 digit OTP
    otp = str(secrets.randbelow(900000) + 100000)

    # Previous OTP delete
    EmailOTP.objects.filter(user=user).delete()

    # Create new OTP
    EmailOTP.objects.create(
        user=user,
        otp=make_password(otp),
        expires_at=timezone.now() + timedelta(minutes=5)
    )

    # Send email
    send_mail(
        subject="Your Email Verification OTP",
        message=f"""
Hello {user.name},

Your OTP is: {otp}

This OTP will expire in 5 minutes.

Do not share this OTP with anyone.
""",
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
        fail_silently=False,
    )
