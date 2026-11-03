"""
Unit tests for DwellTimeCalculator (Tempo de Permanência) and its integration with ExcelExporter.
Validates duration formatting, operational tier classification, drop-off & collection dwell calculations,
and multi-sheet Excel export generation.
"""

import unittest
import tempfile
from pathlib import Path
from datetime import datetime, timedelta
import pandas as pd
import openpyxl

from services.dwell_time_calculator import (
    DwellTimeCalculator,
    DWELL_TIER_UNDER_4H,
    DWELL_TIER_4_TO_12H,
    DWELL_TIER_12_TO_24H,
    DWELL_TIER_1_TO_3D,
    DWELL_TIER_3_TO_7D,
    DWELL_TIER_OVER_7D,
)
from services.excel_exporter import ExcelExporter
from models import (
    LeadTimeSummary,
    RevenueSummary,
    WeeklyLeadTimeMetric,
    HourlyVolumeMetric,
    DwellTimeSummary,
)


class TestDwellTimeCalculator(unittest.TestCase):
    """Test suite for Dwell Time calculations and report generation."""

    def test_format_dwell_seconds(self):
        """Tests conversion of raw elapsed seconds into user-friendly strings."""
        self.assertEqual(DwellTimeCalculator.format_dwell_seconds(-10), "00:00:00")
        self.assertEqual(DwellTimeCalculator.format_dwell_seconds(0), "00 min")
        self.assertEqual(DwellTimeCalculator.format_dwell_seconds(1800), "30 min")
        self.assertEqual(DwellTimeCalculator.format_dwell_seconds(14400), "04h 00m")
        self.assertEqual(DwellTimeCalculator.format_dwell_seconds(90000), "1d 01h 00m")
        self.assertEqual(DwellTimeCalculator.format_dwell_seconds(259200), "3d 00h 00m")

    def test_get_tier_label(self):
        """Tests operational tier threshold classification."""
        self.assertEqual(DwellTimeCalculator.get_tier_label(2.5), DWELL_TIER_UNDER_4H)
        self.assertEqual(DwellTimeCalculator.get_tier_label(4.0), DWELL_TIER_UNDER_4H)
        self.assertEqual(DwellTimeCalculator.get_tier_label(6.0), DWELL_TIER_4_TO_12H)
        self.assertEqual(DwellTimeCalculator.get_tier_label(12.0), DWELL_TIER_4_TO_12H)
        self.assertEqual(DwellTimeCalculator.get_tier_label(18.0), DWELL_TIER_12_TO_24H)
        self.assertEqual(DwellTimeCalculator.get_tier_label(24.0), DWELL_TIER_12_TO_24H)
        self.assertEqual(DwellTimeCalculator.get_tier_label(48.0), DWELL_TIER_1_TO_3D)
        self.assertEqual(DwellTimeCalculator.get_tier_label(72.0), DWELL_TIER_1_TO_3D)
        self.assertEqual(DwellTimeCalculator.get_tier_label(100.0), DWELL_TIER_3_TO_7D)
        self.assertEqual(DwellTimeCalculator.get_tier_label(168.0), DWELL_TIER_3_TO_7D)
        self.assertEqual(DwellTimeCalculator.get_tier_label(200.0), DWELL_TIER_OVER_7D)

    def test_calculate_summary_empty(self):
        """Tests calculation when DataFrames are empty or None."""
        summary = DwellTimeCalculator.calculate_summary(None, None, "2026-10")
        self.assertEqual(summary.total_packages, 0)
        self.assertEqual(summary.completed_packages, 0)
        self.assertEqual(summary.pending_packages, 0)
        self.assertEqual(summary.avg_dropoff_hours, 0.0)
        self.assertEqual(summary.avg_collection_days, 0.0)
        self.assertEqual(len(summary.longest_packages), 0)

    def test_calculate_summary_with_orders(self):
        """Tests dwell calculation with simulated dropoff and collection orders."""
        # Dropoff: 1 package 2h dwell, 1 package 6h dwell
        df_dropoff = pd.DataFrame({
            "tracking_code": ["BR_DROP_1", "BR_DROP_2"],
            "inbound_time": ["2026-10-05 09:00:00", "2026-10-05 10:00:00"],
            "outbound_time": ["2026-10-05 11:00:00", "2026-10-05 16:00:00"],
            "package_type": ["Drop-off", "Drop-off"],
        })

        # Collection: 1 package 24h (1 day), 1 package 96h (4 days), 1 pending package (None outbound)
        df_collection = pd.DataFrame({
            "tracking_code": ["BR_COLL_1", "BR_COLL_2", "BR_COLL_PENDING"],
            "inbound_time": ["2026-10-01 10:00:00", "2026-10-02 10:00:00", "2026-10-10 12:00:00"],
            "outbound_time": ["2026-10-02 10:00:00", "2026-10-06 10:00:00", None],
        })

        summary = DwellTimeCalculator.calculate_summary(df_dropoff, df_collection, "2026-10")

        self.assertEqual(summary.total_packages, 5)
        self.assertEqual(summary.completed_packages, 4)
        self.assertEqual(summary.pending_packages, 1)

        # Drop-off average: (2h + 6h) / 2 = 4.0 hours
        self.assertEqual(summary.avg_dropoff_hours, 4.0)

        # Collection average: (1d + 4d) / 2 = 2.5 days
        self.assertEqual(summary.avg_collection_days, 2.5)

        # Longest packages list sorted descending
        self.assertGreaterEqual(len(summary.longest_packages), 4)
        # The pending package from Oct 10 has elapsed until now (~3 weeks), so it is #1
        self.assertIn("BR_COLL_PENDING", summary.longest_packages[0].tracking_code)
        self.assertIn("BR_COLL_2", summary.longest_packages[1].tracking_code)

    def test_excel_export_dwell_time_sheets(self):
        """Tests that ExcelExporter appends the Permanencia_Pacotes sheet when dwell summary is provided."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            exporter = ExcelExporter(tmp_dir)

            df_dropoff = pd.DataFrame({
                "tracking_code": ["BR_EX1"],
                "inbound_time": ["2026-10-05 09:00:00"],
                "outbound_time": ["2026-10-05 12:00:00"],
                "package_type": ["Drop-off"],
            })
            dwell_summary = DwellTimeCalculator.calculate_summary(df_dropoff, None, "2026-10")

            # 1. Test monthly report export
            ops = {"Total de Pedidos": 1, "Lead Time Médio": "03h 00m"}
            fin = {"FATURAMENTO TOTAL": "R$ 100,00", "Volume Total": 1}

            monthly_file = exporter.export_monthly_report(
                reference_month="2026-10",
                operational_metrics=ops,
                financial_metrics=fin,
                df_dropoff=df_dropoff,
                df_collection=pd.DataFrame(),
                dwell_summary=dwell_summary,
            )

            self.assertTrue(Path(monthly_file).exists())
            wb_monthly = openpyxl.load_workbook(monthly_file)
            self.assertIn("Permanencia_Pacotes", wb_monthly.sheetnames)

            # 2. Test analytics report export
            weekly_sample = [
                WeeklyLeadTimeMetric(
                    week_number=1,
                    year=2026,
                    label="Semana 1 (01/10 a 07/10)",
                    date_range_str="01/10 a 07/10",
                    dispatched_count=1,
                    average_minutes=180.0,
                    average_formatted="03h 00m",
                    median_minutes=180.0,
                    median_formatted="03h 00m",
                    min_formatted="03h 00m",
                    max_formatted="03h 00m",
                    typical_truck_time="~12:00",
                    iso_week=40,
                )
            ]
            hourly_sample = [
                HourlyVolumeMetric(
                    hour_bin="09:00 às 10:00",
                    hour_start=9,
                    package_count=1,
                    percentage=100.0,
                    is_peak=True,
                )
            ]

            analytics_file = exporter.export_analytics_report(
                reference_month="2026-10",
                weekly_metrics=weekly_sample,
                hourly_metrics=hourly_sample,
                dwell_summary=dwell_summary,
            )

            self.assertTrue(Path(analytics_file).exists())
            wb_ana = openpyxl.load_workbook(analytics_file)
            self.assertIn("Permanencia_Pacotes", wb_ana.sheetnames)


if __name__ == "__main__":
    unittest.main()
