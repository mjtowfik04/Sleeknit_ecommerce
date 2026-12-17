from django.db.models import ProtectedError
from rest_framework.response import Response
from rest_framework.views import exception_handler


def handler(exc, context):
    if isinstance(exc, ProtectedError):
        return Response(
            {"error": "এর সাথে অন্য তথ্য (যেমন order) যুক্ত, তাই delete করা যাবে না।"},
            status=400,
        )
    return exception_handler(exc, context)
