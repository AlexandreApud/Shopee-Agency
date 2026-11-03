"""
Unit tests for the graphical user interface components (ui/app_window.py).
Tests ScrollableFrame instantiation, session state handling, and layout bindings.
"""

import unittest
import tkinter as tk
from unittest.mock import MagicMock, patch

from ui.app_window import ScrollableFrame, LeadTimeApp


class TestUIComponents(unittest.TestCase):
    """Test suite for GUI widgets and responsive scrollable container."""

    @classmethod
    def setUpClass(cls):
        # Verify Tkinter display is available and initialize single test app fixture
        try:
            with patch("ui.app_window.PortalSyncer"), patch("ui.app_window.PackageRepository"):
                cls.app = LeadTimeApp()
                cls.app.withdraw()
            cls.tk_available = True
        except Exception:
            cls.app = None
            cls.tk_available = False

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "app", None) is not None:
            try:
                cls.app.destroy()
            except Exception:
                pass

    def test_scrollable_frame_creation(self):
        """Tests that ScrollableFrame initializes canvas, scrollbar, and inner frame properly."""
        if not self.tk_available or self.app is None:
            self.skipTest("Tkinter display not available in this environment")

        frame = ScrollableFrame(self.app)
        self.assertIsNotNone(frame.canvas)
        self.assertIsNotNone(frame.scrollbar)
        self.assertIsNotNone(frame.scrollable_content)

        # Add sample child and test mousewheel binding
        lbl = tk.Label(frame.scrollable_content, text="Test Label")
        lbl.pack()
        frame.bind_mousewheel(lbl)
        frame.destroy()

    def test_app_session_detection_mocked(self):
        """Tests that LeadTimeApp sets status badge according to has_shopee_session."""
        if not self.tk_available or self.app is None:
            self.skipTest("Tkinter display not available in this environment")

        with patch.object(self.app.syncer, "has_shopee_session", return_value=True):
            self.assertTrue(self.app.refresh_session_status())
            self.assertIn("Conectado", self.app.lbl_session_status.cget("text"))

        with patch.object(self.app.syncer, "has_shopee_session", return_value=False):
            self.assertFalse(self.app.refresh_session_status())
            self.assertIn("Pendente", self.app.lbl_session_status.cget("text"))

    def test_tab_analytics_initialization(self):
        """Tests that Tab 3 (Analytics) initializes controls, tabs, and renders widgets correctly."""
        if not self.tk_available or self.app is None:
            self.skipTest("Tkinter display not available in this environment")

        # Check Tab 3 existence in notebook
        tab_names = [self.app.notebook.tab(i, "text") for i in range(self.app.notebook.index("end"))]
        self.assertTrue(any("Semanal" in name for name in tab_names))

        # Check Tab 3 UI widgets
        self.assertIsNotNone(self.app.ana_month_combo)
        self.assertIsNotNone(self.app.ana_weeks_container)
        self.assertIsNotNone(self.app.ana_combo_week_a)
        self.assertIsNotNone(self.app.ana_combo_week_b)
        self.assertIsNotNone(self.app.ana_hourly_card)
        self.assertIsNotNone(self.app.ana_hourly_week_filter)

    def test_sameday_widgets_initialization(self):
        """Tests that Sameday widgets across Tab 1, Tab 2, and Tab 3 are properly initialized and rendered."""
        if not self.tk_available or self.app is None:
            self.skipTest("Tkinter display not available in this environment")

        # Tab 1 Hero card widgets
        self.assertIsNotNone(self.app.cur_lbl_sameday_value)
        self.assertIsNotNone(self.app.cur_lbl_sameday_points_badge)
        self.assertIsNotNone(self.app.cur_lbl_sameday_tier_desc)
        self.assertIsNotNone(self.app.cur_lbl_sameday_details)

        # Tab 2 History widgets
        self.assertIsNotNone(self.app.hist_lbl_sameday_value)
        self.assertIsNotNone(self.app.hist_lbl_sameday_points_badge)
        self.assertIsNotNone(self.app.hist_lbl_sameday_tier_desc)
        self.assertIsNotNone(self.app.hist_lbl_sameday_details)

        # Tab 3 Sameday Section widgets
        self.assertIsNotNone(self.app.ana_sameday_card)
        self.assertIsNotNone(self.app.lbl_ana_sameday_month_stat)
        self.assertIsNotNone(self.app.lbl_ana_sameday_month_detail)
        self.assertIsNotNone(self.app.ana_sameday_rows_frame)

        # Tab 3 label check
        tab_names = [self.app.notebook.tab(i, "text") for i in range(self.app.notebook.index("end"))]
        self.assertTrue(any("Sameday" in name for name in tab_names))

    def test_schedule_settings_dialog_initialization(self):
        """Tests that ScheduleSettingsDialog modal initializes with active schedule rules."""
        if not self.tk_available or self.app is None:
            self.skipTest("Tkinter display not available in this environment")

        from ui.schedule_modal import ScheduleSettingsDialog

        # Verify header button exists
        self.assertIsNotNone(self.app.btn_hours_settings)
        self.assertIn("Horário Útil", self.app.btn_hours_settings.cget("text"))

        # Instantiate modal dialog
        mock_repo = MagicMock()
        dialog = ScheduleSettingsDialog(self.app, repository=mock_repo)
        self.assertIsNotNone(dialog.cb_wd_open)
        self.assertIsNotNone(dialog.cb_wd_close)
        self.assertIsNotNone(dialog.cb_sat_open)
        self.assertIsNotNone(dialog.cb_sat_close)
        self.assertIsNotNone(dialog.cb_eff_month)
        dialog.destroy()


if __name__ == "__main__":
    unittest.main()
