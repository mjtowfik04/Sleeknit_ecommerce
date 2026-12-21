from decimal import Decimal as D

from django.test import SimpleTestCase, TestCase

from .districts import DISTRICTS, normalize_district
from .models import DeliverySettings, delivery_charge_for, is_inside_dhaka


class DistrictTests(SimpleTestCase):
    def test_sixty_four_districts_and_aliases(self):
        self.assertEqual(len(DISTRICTS), 64)
        self.assertEqual(len(set(DISTRICTS)), 64)
        for raw, expected in (("dhaka", "Dhaka"), (" DHAKA ", "Dhaka"), ("ঢাকা", "Dhaka"),
                              ("Chittagong", "Chattogram"), ("comilla", "Cumilla"), ("Sylhet", "Sylhet")):
            self.assertEqual(normalize_district(raw), expected, raw)
        for bad in ("", None, "Dhaka City", "Mars", "12"):
            self.assertIsNone(normalize_district(bad), bad)


class ChargeTests(TestCase):
    def test_defaults_match_the_requirements(self):
        self.assertEqual(delivery_charge_for("Dhaka"), D("80.00"))
        self.assertEqual(delivery_charge_for("Gazipur"), D("120.00"))
        self.assertTrue(is_inside_dhaka("Dhaka"))
        self.assertFalse(is_inside_dhaka("Narayanganj"))

    def test_rates_are_editable_and_settings_is_a_singleton(self):
        rates = DeliverySettings.current()
        rates.inside_dhaka_fee, rates.outside_dhaka_fee = D("70"), D("150")
        rates.save()
        self.assertEqual(delivery_charge_for("Dhaka"), D("70.00"))
        self.assertEqual(delivery_charge_for("Khulna"), D("150.00"))
        DeliverySettings(inside_dhaka_fee=D("1")).save()  # দ্বিতীয় সারি হয় না, একই সারি বদলায়
        self.assertEqual(DeliverySettings.objects.count(), 1)
        self.assertEqual(delivery_charge_for("Dhaka"), D("1.00"))
        with self.assertRaises(RuntimeError):
            DeliverySettings.current().delete()
