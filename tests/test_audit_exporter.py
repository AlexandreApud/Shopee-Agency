"""
Unit tests for LeadTimeAuditExporter.
Validates multi-sheet Excel generation, active Excel formulas for dwell time and lead time,
and proper formatting of inbound/outbound timestamps and metrics.
"""

import unittest
import tempfile
from pathlib import Path
from datetime import datetime
import pandas as pd
import openpyxl

from services.audit_exporter import LeadTimeAuditExporter


class DummyRepository:
    """Mock repository providing controlled in-memory dropoff and collection DataFrames."""

    def __init__(self, df_dropoff: pd.DataFrame, df_collection: pd.DataFrame):
        self.df_dropoff = df_dropoff
        self.df_collection = df_collection

    def get_month_dropoff_orders(self, reference_month: str) -> pd.DataFrame:
        return self.df_dropoff[self.df_dropoff["reference_month"] == reference_month]

    def get_month_collection_orders(self, reference_month: str) -> pd.DataFrame:
        return self.df_collection[self.df_collection["reference_month"] == reference_month]

    def get_all_dropoff_orders(self) -> pd.DataFrame:
        return self.df_dropoff

    def get_all_collection_orders(self) -> pd.DataFrame:
        return self.df_collection


class TestLeadTimeAuditExporter(unittest.TestCase):
    """Test suite for LeadTimeAuditExporter spreadsheet generation with active Excel formulas."""

    def setUp(self):
        self.df_sample_dropoff = pd.DataFrame({
            "tracking_code": ["BR_TEST_01", "BR_TEST_02", "BR_TEST_PENDING"],
            "package_type": ["Postagem Comum", "Devolução", "Postagem Comum"],
            "tag": ["Standard", "Return/Refund", "Standard"],
            "inbound_time": ["2026-09-02 10:00:00", "2026-09-02 16:00:00", "2026-09-03 14:00:00"],
            "outbound_time": ["2026-09-02 15:00:00", "2026-09-03 11:00:00", None],
            "status": ["DOP_Outbound", "DOP_Outbound", "DOP_Pending"],
            "business_seconds": [18000, 25200, 0],
            "business_formatted": ["05:00:00", "07:00:00", "00:00:00"],
            "reference_month": ["2026-09", "2026-09", "2026-09"],
            "source_file": ["test_source.xlsx", "test_source.xlsx", "test_source.xlsx"],
        })

        self.df_sample_collection = pd.DataFrame({
            "tracking_code": ["BR_COLL_01"],
            "inbound_time": ["2026-09-01 10:00:00"],
            "outbound_time": ["2026-09-03 15:00:00"],
            "status": ["COL_Buyer_Pickup"],
            "reference_month": ["2026-09"],
            "source_file": ["test_coll.xlsx"],
        })

    def test_export_audit_spreadsheet_structure_and_formulas(self):
        """Tests that the exported workbook contains required sheets, headers, and native formulas."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            repo = DummyRepository(self.df_sample_dropoff, self.df_sample_collection)
            exporter = LeadTimeAuditExporter(repository=repo, output_dir=Path(tmp_dir))

            out_file = exporter.export_audit_spreadsheet(reference_month="2026-09")
            self.assertTrue(out_file.exists())
            self.assertGreater(out_file.stat().st_size, 1000)

            wb = openpyxl.load_workbook(out_file, data_only=False)
            self.assertIn("Resumo_Auditoria", wb.sheetnames)
            self.assertIn("Auditoria_Entradas_e_Saidas", wb.sheetnames)
            self.assertIn("Auditoria_Retiradas_Collection", wb.sheetnames)

            ws_drop = wb["Auditoria_Entradas_e_Saidas"]
            self.assertEqual(ws_drop.max_row, 4)  # 1 header + 3 orders

            # Check tracking code and status
            self.assertEqual(ws_drop.cell(row=2, column=1).value, "BR_TEST_01")
            self.assertEqual(ws_drop.cell(row=2, column=5).value, "DOP_Outbound")

            # Check active formulas
            f_formula = ws_drop.cell(row=2, column=6).value
            self.assertIn("(D2-C2)*24", str(f_formula))

            g_formula = ws_drop.cell(row=2, column=7).value
            self.assertIn("D2-C2", str(g_formula))

            j_formula = ws_drop.cell(row=2, column=10).value
            self.assertIn("INT(C2)=INT(D2)", str(j_formula))

            k_formula = ws_drop.cell(row=2, column=11).value
            self.assertIn("INT(D2)>INT(C2)", str(k_formula))

            # Check summary sheet formulas
            ws_sum = wb["Resumo_Auditoria"]
            # Row 17 should contain AVERAGE formula for raw dwell
            val_r17 = str(ws_sum.cell(row=17, column=2).value)
            self.assertIn("AVERAGE", val_r17)

            # Row 19 should contain AVERAGE formula for business lead time
            val_r19 = str(ws_sum.cell(row=19, column=2).value)
            self.assertIn("AVERAGE", val_r19)

    def test_export_empty_data(self):
        """Tests that the exporter handles empty DataFrames gracefully without crashing."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            empty_repo = DummyRepository(pd.DataFrame(), pd.DataFrame())
            exporter = LeadTimeAuditExporter(repository=empty_repo, output_dir=Path(tmp_dir))

            out_file = exporter.export_audit_spreadsheet()
            self.assertTrue(out_file.exists())
            wb = openpyxl.load_workbook(out_file)
            self.assertIn("Resumo_Auditoria", wb.sheetnames)


if __name__ == "__main__":
    unittest.main()
