"""
Unit tests for AnalyticsEngine and ExcelExporter analytics reporting.
Validates weekly lead time calculation, week comparison delta, and hourly volume distribution.
"""

import unittest
import tempfile
from pathlib import Path
from unittest.mock import MagicMock
import pandas as pd

from models import WeeklyLeadTimeMetric, HourlyVolumeMetric, WeeklyComparisonSummary
from services.analytics_engine import AnalyticsEngine
from services.excel_exporter import ExcelExporter


class TestAnalyticsEngine(unittest.TestCase):
    """Test suite for operational analytics and truck schedule optimization engine."""

    def setUp(self):
        self.mock_repo = MagicMock()
        self.engine = AnalyticsEngine(repository=self.mock_repo)

    def test_compute_weekly_lead_time_metrics(self):
        """Tests that dropoff packages are correctly grouped by ISO week with lead time statistics."""
        # Synthetic dropoff data for 2 different weeks
        df_sample = pd.DataFrame({
            "tracking_code": ["BR01", "BR02", "BR03", "BR04"],
            "inbound_time": [
                "2026-09-01 09:00:00",  # Week 36
                "2026-09-02 10:00:00",  # Week 36
                "2026-09-08 09:30:00",  # Week 37
                "2026-09-09 11:00:00",  # Week 37
            ],
            "outbound_time": [
                "2026-09-01 15:00:00",  # 6h = 21600s
                "2026-09-02 16:00:00",  # 6h = 21600s
                "2026-09-08 11:30:00",  # 2h = 7200s
                "2026-09-09 13:00:00",  # 2h = 7200s
            ],
            "business_seconds": [21600, 21600, 7200, 7200],
        })

        self.mock_repo.get_month_dropoff_orders.return_value = df_sample

        metrics = self.engine.compute_weekly_lead_time_metrics(reference_month="2026-09")
        self.assertEqual(len(metrics), 2)

        w1 = metrics[0]
        self.assertEqual(w1.week_number, 1)
        self.assertEqual(w1.iso_week, 36)
        self.assertEqual(w1.dispatched_count, 2)
        self.assertEqual(w1.average_minutes, 360.0)  # 6h = 360 min
        self.assertEqual(w1.median_minutes, 360.0)
        self.assertIn("Semana 1", w1.label)

        w2 = metrics[1]
        self.assertEqual(w2.week_number, 2)
        self.assertEqual(w2.iso_week, 37)
        self.assertEqual(w2.dispatched_count, 2)
        self.assertEqual(w2.average_minutes, 120.0)  # 2h = 120 min
        self.assertIn("Semana 2", w2.label)

    def test_compare_weeks_improvement(self):
        """Tests that compare_weeks accurately computes improvement delta and percentage."""
        m_a = WeeklyLeadTimeMetric(
            week_number=1,
            year=2026,
            label="Semana 1 (01/09 a 07/09)",
            date_range_str="01/09 a 07/09",
            dispatched_count=50,
            average_minutes=360.0,
            average_formatted="06:00:00",
            median_minutes=360.0,
            median_formatted="06:00:00",
            min_formatted="01:00:00",
            max_formatted="08:00:00",
            typical_truck_time="~15:00",
            iso_week=36,
        )
        m_b = WeeklyLeadTimeMetric(
            week_number=2,
            year=2026,
            label="Semana 2 (08/09 a 14/09)",
            date_range_str="08/09 a 14/09",
            dispatched_count=60,
            average_minutes=120.0,
            average_formatted="02:00:00",
            median_minutes=120.0,
            median_formatted="02:00:00",
            min_formatted="00:30:00",
            max_formatted="03:00:00",
            typical_truck_time="~18:00",
            iso_week=37,
        )

        comparison = self.engine.compare_weeks(m_a, m_b)
        self.assertTrue(comparison.is_improvement)
        self.assertEqual(comparison.delta_minutes, -240.0)  # -4 hours
        self.assertEqual(comparison.percent_change, -66.7)  # -66.7%
        self.assertIn("Melhoria operacional de 66.7%", comparison.summary_text)

    def test_compute_hourly_volume_distribution(self):
        """Tests hourly binning of inbound arriving packages."""
        df_drop = pd.DataFrame({
            "inbound_time": [
                "2026-09-01 08:15:00",  # 8h
                "2026-09-01 14:10:00",  # 14h
                "2026-09-01 14:45:00",  # 14h
                "2026-09-01 17:30:00",  # 17h
                "2026-09-01 17:50:00",  # 17h
                "2026-09-01 17:55:00",  # 17h
            ]
        })
        self.mock_repo.get_month_dropoff_orders.return_value = df_drop
        self.mock_repo.get_month_collection_orders.return_value = pd.DataFrame()

        hourly = self.engine.compute_hourly_volume_distribution(reference_month="2026-09")
        self.assertEqual(len(hourly), 12)  # 8h to 19h (12 slots)

        slot_8 = next(h for h in hourly if h.hour_start == 8)
        self.assertEqual(slot_8.package_count, 1)

        slot_14 = next(h for h in hourly if h.hour_start == 14)
        self.assertEqual(slot_14.package_count, 2)

        slot_17 = next(h for h in hourly if h.hour_start == 17)
        self.assertEqual(slot_17.package_count, 3)
        self.assertTrue(slot_17.is_peak)

        insights = self.engine.get_hourly_summary_insights(hourly)
        self.assertEqual(insights["peak_count"], 3)
        self.assertIn("17:00", insights["peak_bin"])
        self.assertGreater(insights["afternoon_pct"], 80.0)

    def test_export_analytics_report_excel(self):
        """Tests that ExcelExporter generates a valid multi-sheet workbook with analytics data."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            exporter = ExcelExporter(default_output_dir=Path(tmp_dir))
            w_metric = WeeklyLeadTimeMetric(
                week_number=36,
                year=2026,
                label="Semana 36 (01/09 a 07/09)",
                date_range_str="01/09 a 07/09",
                dispatched_count=20,
                average_minutes=150.0,
                average_formatted="02:30:00",
                median_minutes=140.0,
                median_formatted="02:20:00",
                min_formatted="00:15:00",
                max_formatted="05:00:00",
                typical_truck_time="~15:00",
            )
            h_metric = HourlyVolumeMetric(
                hour_bin="14:00 às 15:00",
                hour_start=14,
                package_count=10,
                percentage=50.0,
                is_peak=True,
            )

            out_path = exporter.export_analytics_report("2026-09", [w_metric], [h_metric])
            self.assertTrue(out_path.exists())
            self.assertGreater(out_path.stat().st_size, 1000)


if __name__ == "__main__":
    unittest.main()
