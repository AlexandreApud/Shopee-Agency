"""
Unit tests for SamedayCalculator and Shopee SPX Sameday scorecard processing.
Validates same-day fulfillment detection, Shopee point tiers (16, 12, 10, 0),
the official 4-package documentation example (75% -> 0 pts), and holiday/Sunday exclusion.
"""

import unittest
from datetime import datetime, date
import pandas as pd

from services.sameday_calculator import SamedayCalculator
from config import (
    SAMEDAY_POINTS_GOLD,
    SAMEDAY_POINTS_SILVER,
    SAMEDAY_POINTS_BRONZE,
    SAMEDAY_POINTS_NONE,
)


class TestSamedayCalculator(unittest.TestCase):
    """Test suite for Sameday fulfillment rate and Shopee SPX scorecard points."""

    def test_is_sameday(self):
        """Tests that same-day fulfillment accurately compares entry and exit calendar dates."""
        # Same date, different times
        self.assertTrue(
            SamedayCalculator.is_sameday(
                datetime(2026, 8, 20, 8, 30),
                datetime(2026, 8, 20, 15, 0),
            )
        )
        # Entry yesterday, exit today (standard failure)
        self.assertFalse(
            SamedayCalculator.is_sameday(
                datetime(2026, 8, 19, 17, 0),
                datetime(2026, 8, 20, 10, 0),
            )
        )
        # String timestamps
        self.assertTrue(SamedayCalculator.is_sameday("2026-09-08 09:15:00", "2026-09-08 14:30:00"))
        self.assertFalse(SamedayCalculator.is_sameday("2026-09-07 16:00:00", "2026-09-08 14:30:00"))
        # Invalid / missing
        self.assertFalse(SamedayCalculator.is_sameday(None, "2026-09-08 14:30:00"))

    def test_points_tiers(self):
        """Tests official Shopee scorecard point tier mapping."""
        # >= 97% -> 16 points
        self.assertEqual(SamedayCalculator.calculate_points(100.0), SAMEDAY_POINTS_GOLD)
        self.assertEqual(SamedayCalculator.calculate_points(97.0), SAMEDAY_POINTS_GOLD)

        # >= 93% and < 97% -> 12 points
        self.assertEqual(SamedayCalculator.calculate_points(96.9), SAMEDAY_POINTS_SILVER)
        self.assertEqual(SamedayCalculator.calculate_points(93.0), SAMEDAY_POINTS_SILVER)

        # >= 90% and < 93% -> 10 points
        self.assertEqual(SamedayCalculator.calculate_points(92.9), SAMEDAY_POINTS_BRONZE)
        self.assertEqual(SamedayCalculator.calculate_points(90.0), SAMEDAY_POINTS_BRONZE)

        # < 90% -> 0 points
        self.assertEqual(SamedayCalculator.calculate_points(89.9), SAMEDAY_POINTS_NONE)
        self.assertEqual(SamedayCalculator.calculate_points(75.0), SAMEDAY_POINTS_NONE)
        self.assertEqual(SamedayCalculator.calculate_points(0.0), SAMEDAY_POINTS_NONE)

    def test_example_from_shopee_documentation(self):
        """
        Validates the exact example from the Shopee documentation:
        4 packages dispatched on 20/08:
        - Package A: Inbound 19/08, Outbound 20/08 -> Sameday? Não
        - Package B: Inbound 20/08, Outbound 20/08 -> Sameday? Sim
        - Package C: Inbound 20/08, Outbound 20/08 -> Sameday? Sim
        - Package D: Inbound 20/08, Outbound 20/08 -> Sameday? Sim
        Result: 3 of 4 = 75% -> 0 points (< 90%).
        """
        df_example = pd.DataFrame({
            "tracking_code": ["A", "B", "C", "D"],
            "inbound_time": [
                "2026-08-19 16:00:00",
                "2026-08-20 09:00:00",
                "2026-08-20 10:15:00",
                "2026-08-20 11:30:00",
            ],
            "outbound_time": [
                "2026-08-20 15:00:00",
                "2026-08-20 15:00:00",
                "2026-08-20 15:00:00",
                "2026-08-20 15:00:00",
            ],
        })

        daily_metrics = SamedayCalculator.calculate_daily_metrics(df_example)
        self.assertEqual(len(daily_metrics), 1)

        m = daily_metrics[0]
        self.assertEqual(m.dispatch_date, date(2026, 8, 20))
        self.assertEqual(m.total_dispatched, 4)
        self.assertEqual(m.sameday_count, 3)
        self.assertEqual(m.prior_days_count, 1)
        self.assertEqual(m.sameday_percentage, 75.0)
        self.assertEqual(m.points, 0)
        self.assertIn("Abaixo da Meta", m.tier_label)

    def test_sunday_and_holiday_exclusion(self):
        """Tests that Sundays and Brazilian national holidays are identified as non-eligible."""
        # 07/09/2026 is Independence Day (Holiday)
        is_elig_holiday, reason_h = SamedayCalculator.is_eligible_date(date(2026, 9, 7))
        self.assertFalse(is_elig_holiday)
        self.assertIn("Feriado", reason_h)

        # 06/09/2026 is a Sunday
        is_elig_sunday, reason_s = SamedayCalculator.is_eligible_date(date(2026, 9, 6))
        self.assertFalse(is_elig_sunday)
        self.assertIn("Domingo", reason_s)

        # 08/09/2026 is a normal Tuesday
        is_elig_tuesday, reason_t = SamedayCalculator.is_eligible_date(date(2026, 9, 8))
        self.assertTrue(is_elig_tuesday)
        self.assertEqual(reason_t, "")

    def test_monthly_summary_aggregation(self):
        """Tests monthly consolidation across multiple operational days."""
        df_multi = pd.DataFrame({
            "tracking_code": ["P1", "P2", "P3", "P4", "P5"],
            "inbound_time": [
                "2026-09-01 09:00:00",  # Day 1 - Sameday
                "2026-09-01 10:00:00",  # Day 1 - Sameday
                "2026-09-01 11:00:00",  # Day 1 - Sameday
                "2026-09-01 12:00:00",  # Day 1 - Sameday
                "2026-09-02 08:30:00",  # Day 2 - Sameday
            ],
            "outbound_time": [
                "2026-09-01 16:00:00",
                "2026-09-01 16:00:00",
                "2026-09-01 16:00:00",
                "2026-09-01 16:00:00",
                "2026-09-02 16:00:00",
            ],
        })

        daily = SamedayCalculator.calculate_daily_metrics(df_multi)
        self.assertEqual(len(daily), 2)

        summary = SamedayCalculator.calculate_monthly_summary(daily)
        self.assertEqual(summary.total_dispatched, 5)
        self.assertEqual(summary.total_sameday, 5)
        self.assertEqual(summary.overall_percentage, 100.0)
        self.assertEqual(summary.overall_points, 16)
        self.assertEqual(summary.target_met_days_count, 2)

    def test_collection_orders_defensively_excluded(self):
        """Tests that Collection/retirada orders are excluded from Sameday calculations."""
        df_mixed = pd.DataFrame({
            "tracking_code": ["P1", "P2", "COLL1", "COLL2"],
            "Tag": ["Postagem", "Devolução", "Retirada", "Collection"],
            "inbound_time": [
                "2026-09-01 09:00:00",
                "2026-09-01 10:00:00",
                "2026-09-01 11:00:00",
                "2026-08-25 10:00:00",
            ],
            "outbound_time": [
                "2026-09-01 16:00:00",
                "2026-09-01 16:00:00",
                "2026-09-01 17:00:00",
                "2026-09-01 17:00:00",
            ],
        })

        daily = SamedayCalculator.calculate_daily_metrics(df_mixed)
        self.assertEqual(len(daily), 1)
        # Only P1 and P2 should be present (2 drop-offs, 0 collections)
        self.assertEqual(daily[0].total_dispatched, 2)
        self.assertEqual(daily[0].sameday_count, 2)
        self.assertEqual(daily[0].sameday_percentage, 100.0)
        self.assertEqual(daily[0].points, 16)


if __name__ == "__main__":
    unittest.main()
