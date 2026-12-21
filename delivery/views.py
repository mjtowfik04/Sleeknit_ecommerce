from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .districts import DISTRICTS, normalize_district
from .models import Courier, delivery_charge_for, is_inside_dhaka


class DeliveryChargeView(APIView):
    """GET /delivery/charges/?district=Dhaka — প্রতি Shipment-এর চার্জ (খোলা)।
    district ছাড়া দিলে জেলার তালিকা ও দুই রেট"""
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        raw = request.query_params.get("district")
        if raw is None:
            return Response({
                "districts": DISTRICTS,
                "inside_dhaka": str(delivery_charge_for("Dhaka")),
                "outside_dhaka": str(delivery_charge_for("")),
            })
        district = normalize_district(raw)
        if district is None:
            return Response({"district": "অচেনা জেলা। তালিকা থেকে বেছে নিন।"}, status=400)
        return Response({
            "district": district,
            "is_inside_dhaka": is_inside_dhaka(district),
            "charge_per_shipment": str(delivery_charge_for(district)),
        })


class CourierListView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        return Response([
            {"id": c.id, "name": c.name} for c in Courier.objects.filter(is_active=True)
        ])
