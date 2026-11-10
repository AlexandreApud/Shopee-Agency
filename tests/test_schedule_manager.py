"""
Unit tests for ScheduleManager and dynamic agency business hours configuration.
Verifies historical vs current rule resolution, BusinessCalendar dynamic integration,
and persistent configuration updates.
"""

import unittest
from datetime import date, datetime, time, timedelta

from services.schedule_manager import ScheduleManager, ScheduleRule
from services.business_calendar import BusinessCalendar
from models import DailySamedayMetric, MonthlySamedaySummary
from services.excel_exporter import ExcelExporter
import openpyxl


class TestScheduleManager(unittest.TestCase):
    """Test suite for operational schedule rules and dynamic date-based matching."""

    def test_default_rules_resolution(self):
        """
        Verifies that October 2026 resolves to 19:30 close,
        and November 2026 onwards resolves to 20:00 close.
        """
        october_date = date(2026, 10, 15)
        november_date = date(2026, 11, 3)

        rule_oct = ScheduleManager.get_rule_for_date(october_date)
        rule_nov = ScheduleManager.get_rule_for_date(november_date)

        self.assertEqual(rule_oct.weekday_open, "08:00")
        self.assertEqual(rule_oct.weekday_close, "19:30")

        self.assertEqual(rule_nov.weekday_open, "08:00")
        self.assertEqual(rule_nov.weekday_close, "20:00")

    def test_business_calendar_dynamic_window(self):
        """
        Tests that BusinessCalendar calculates business seconds differently
        for October (closing 19:30) vs November (closing 20:00).
        """
        # Scenario: package arrives at 19:15 and truck departs at 19:45
        # In October (closes 19:30): elapsed business time is only 15 minutes (900 seconds)
        dt_in_oct = datetime(2026, 10, 15, 19, 15, 0)
        dt_out_oct = datetime(2026, 10, 15, 19, 45, 0)
        sec_oct = BusinessCalendar.calculate_business_seconds(dt_in_oct, dt_out_oct)
        self.assertEqual(sec_oct, 15 * 60)

        # In November (closes 20:00): elapsed business time is full 30 minutes (1800 seconds)
        dt_in_nov = datetime(2026, 11, 5, 19, 15, 0)
        dt_out_nov = datetime(2026, 11, 5, 19, 45, 0)
        sec_nov = BusinessCalendar.calculate_business_seconds(dt_in_nov, dt_out_nov)
        self.assertEqual(sec_nov, 30 * 60)

    def test_saturday_and_sunday_windows(self):
        """Verifies operational windows for weekend dates across schedule transitions."""
        sat_oct = date(2026, 10, 10)  # Saturday in October (09:00 to 15:00)
        sat_nov = date(2026, 11, 7)   # Saturday in November (08:00 to 15:00)
        sun_date = date(2026, 11, 8)  # Sunday (Closed)

        # October Saturday
        window_oct = BusinessCalendar.get_open_window(sat_oct)
        self.assertIsNotNone(window_oct)
        open_oct, close_oct = window_oct
        self.assertEqual(open_oct.time(), time(9, 0))
        self.assertEqual(close_oct.time(), time(15, 0))

        # November Saturday
        window_nov = BusinessCalendar.get_open_window(sat_nov)
        self.assertIsNotNone(window_nov)
        open_nov, close_nov = window_nov
        self.assertEqual(open_nov.time(), time(8, 0))
        self.assertEqual(close_nov.time(), time(15, 0))

        # Sunday closed
        window_sun = BusinessCalendar.get_open_window(sun_date)
        self.assertIsNone(window_sun)

    def test_format_summary(self):
        """Tests human-readable summary formatting for months and current rule."""
        summary_oct = ScheduleManager.format_summary_for_month("2026-10")
        self.assertIn("19:30", summary_oct)

        summary_nov = ScheduleManager.format_summary_for_month("2026-11")
        self.assertIn("20:00", summary_nov)

    def test_monthly_report_export_with_sameday(self, tmp_path=None):
        """
        Tests that export_monthly_report includes the Sameday scorecard section
        in the summary sheet and creates the Sameday_Diario worksheet.
        """
        import tempfile
        from pathlib import Path
        import pandas as pd

        with tempfile.TemporaryDirectory() as tmp_dir:
            exporter = ExcelExporter(Path(tmp_dir))

            daily_metric = DailySamedayMetric(
                dispatch_date=date(2026, 10, 5),
                date_formatted="05/10/2026",
                weekday_name="Segunda-feira",
                is_eligible=True,
                total_dispatched=100,
                sameday_count=96,
                prior_days_count=4,
                sameday_percentage=96.0,
                points=3,
                tier_label="Meta Prata (3 pts - 93% a 96.9%)",
                status_note="Dia útil normal",
            )
            sameday_summary = MonthlySamedaySummary(
                total_dispatched=100,
                total_sameday=96,
                overall_percentage=96.0,
                overall_points=3,
                tier_label="Meta Prata (3 pts)",
                eligible_days_count=1,
                target_met_days_count=1,
                daily_metrics=[daily_metric],
            )

            df_drop = pd.DataFrame({
                "tracking_code": ["SPX001"],
                "inbound_time": ["2026-10-05 09:00:00"],
                "outbound_time": ["2026-10-05 15:00:00"],
            })
            df_coll = pd.DataFrame()

            ops_metrics = {"Lead Time Útil Médio": "02:30:00", "Total Pacotes": 100}
            fin_metrics = {"FATURAMENTO TOTAL": "R$ 75,00"}

            out_file = exporter.export_monthly_report(
                reference_month="2026-10",
                operational_metrics=ops_metrics,
                financial_metrics=fin_metrics,
                df_dropoff=df_drop,
                df_collection=df_coll,
                sameday_summary=sameday_summary,
            )

            self.assertTrue(out_file.exists())

            # Inspect sheets
            wb = openpyxl.load_workbook(out_file)
            self.assertIn("Resumo_Metricas", wb.sheetnames)
            self.assertIn("Sameday_Diario", wb.sheetnames)
            self.assertIn("Drop_off_Pacotes", wb.sheetnames)

            # Check that operating hours for October are in cell A2
            ws_summary = wb["Resumo_Metricas"]
            a2_val = ws_summary["A2"].value
            self.assertIn("19:30", a2_val)

            # Check Sameday sheet
            ws_same = wb["Sameday_Diario"]
            self.assertEqual(ws_same["A1"].value, "Apuração Sameday - Expedir no Mesmo Dia (2026-10)")
            wb.close()


if __name__ == "__main__":
    unittest.main()
