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


def revoke_all_sessions(user):
    """পাসওয়ার্ড বদলালে এই user এর সব refresh token বাতিল (সব ডিভাইস থেকে logout)"""
    from rest_framework_simplejwt.token_blacklist.models import (
        BlacklistedToken, OutstandingToken,
    )

    for token in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=token)


def send_password_reset_email(user):
    import logging

    from django.contrib.auth.tokens import default_token_generator
    from django.utils.encoding import force_bytes
    from django.utils.http import urlsafe_base64_encode

    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    base = settings.FRONTEND_URL.rstrip("/")
    link = f"{base}/reset-password?uid={uid}&token={token}" if base else (
        f"uid={uid}\ntoken={token}"
    )
    minutes = settings.PASSWORD_RESET_TIMEOUT // 60
    try:
        send_mail(
            subject="Reset your Sleeknit password",
            message=(
                f"Hello {user.name},\n\n"
                f"Use this to reset your password (valid {minutes} minutes, one use):\n"
                f"{link}\n\n"
                "If you did not request this, ignore this email."
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            fail_silently=False,
        )
    except Exception:  # noqa: BLE001 — পাঠানো ব্যর্থ হলেও response একই থাকবে (account leak এড়াতে)
        logging.getLogger(__name__).exception("password reset email failed")

