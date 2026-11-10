"""
Graphical User Interface (GUI) module for Shopee Drop-off & Collection Lead Time and Revenue Calculator.
- Clean tabbed interface: Tab 1 for Current Month operations, Tab 2 for Historical Past Months.
- Automatic SPX portal synchronization via Playwright with saved Google session.
- Excludes Collection from Lead Time (strictly measures Drop-off in agency business hours).
- Pools Postagens and Retiradas in progressive monthly tiers (from R$ 0,70).
- Local SQLite database persistence and multi-month historical navigation.
- Modern responsive layout with native window maximization ('zoomed') and scrollable viewport.
"""

import sys
import os
import subprocess
import threading
from datetime import datetime

from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from typing import Optional

from config import (
    DEFAULT_WATCH_DIR,
    DEFAULT_OUTPUT_DIR,
    get_latest_dropoff_file,
    get_latest_collection_file,
)
from services import (
    ExcelLoader,
    LeadTimeCalculator,
    RevenueCalculator,
    ExcelExporter,
    PortalSyncer,
    AnalyticsEngine,
    SamedayCalculator,
    ScheduleManager,
    DwellTimeCalculator,
)
from services.monthly_engine import MonthlyEngine
from database.repository import PackageRepository
from ui.schedule_modal import ScheduleSettingsDialog
from models import (
    LeadTimeSummary,
    RevenueSummary,
    WeeklyLeadTimeMetric,
    HourlyVolumeMetric,
    WeeklyComparisonSummary,
    DailySamedayMetric,
    MonthlySamedaySummary,
    DwellTimeMetric,
    DwellTimeSummary,
)



class ScrollableFrame(tk.Frame):
    """
    A responsive scrollable container that expands to fill the available width
    and supports vertical scrolling via mouse wheel and scrollbar.
    """

    def __init__(self, parent: tk.Widget, bg: str = "#F8FAFC", **kwargs):
        super().__init__(parent, bg=bg, **kwargs)

        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.scrollable_content = tk.Frame(self.canvas, bg=bg)

        self.scrollable_content.bind(
            "<Configure>",
            lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")),
        )

        self.canvas_window = self.canvas.create_window(
            (0, 0), window=self.scrollable_content, anchor="nw"
        )
        self.canvas.configure(yscrollcommand=self.scrollbar.set)

        # Expand inner frame to match canvas width on resize
        self.canvas.bind("<Configure>", self._on_canvas_configure)

        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")

        # Bind mousewheel recursively
        self.bind_mousewheel(self)
        self.bind_mousewheel(self.canvas)
        self.bind_mousewheel(self.scrollable_content)

    def _on_canvas_configure(self, event: tk.Event) -> None:
        """Ensures inner frame expands to match current canvas width."""
        self.canvas.itemconfig(self.canvas_window, width=event.width)

    def bind_mousewheel(self, widget: tk.Widget) -> None:
        """Recursively binds mouse wheel scrolling across children."""
        widget.bind("<MouseWheel>", self._on_mousewheel, add="+")
        for child in widget.winfo_children():
            self.bind_mousewheel(child)

    def _on_mousewheel(self, event: tk.Event) -> None:
        """Scrolls canvas with mouse wheel."""
        if self.canvas.winfo_exists():
            self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")


class LeadTimeApp(tk.Tk):
    """
    Main application window providing a clean, modern, tabbed interface:
    - Tab 1: Current Month daily operations, SPX sync, and live KPIs.
    - Tab 2: Historical past months query and monthly Excel export.
    """

    def __init__(self):
        super().__init__()
        self.title("Shopee Agency Pro - Gestão Financeira, Lead Time Útil & Histórico")

        # Set window icon if available
        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            icon_path = Path(sys._MEIPASS) / "assets" / "icon.ico"
        else:
            icon_path = Path(__file__).resolve().parent.parent / "assets" / "icon.ico"
        if icon_path.exists():
            try:
                self.iconbitmap(str(icon_path))
            except Exception:
                pass


        # Responsive window setup: Start natively maximized on Windows

        try:
            self.state("zoomed")
        except Exception:
            self.geometry("1100x850")
        self.minsize(980, 700)
        self.configure(bg="#F8FAFC")

        self.repo = PackageRepository()
        self.monthly_engine = MonthlyEngine(self.repo)
        self.syncer = PortalSyncer()
        self.exporter = ExcelExporter(DEFAULT_OUTPUT_DIR)
        self.analytics_engine = AnalyticsEngine(self.repo)

        self.current_weekly_metrics: List[WeeklyLeadTimeMetric] = []
        self.current_hourly_metrics: List[HourlyVolumeMetric] = []
        self.current_sameday_summary: Optional[MonthlySamedaySummary] = None
        self.current_dwell_summary: Optional[DwellTimeSummary] = None

        self.current_month_str = datetime.now().strftime("%Y-%m")

        # Initial auto-discovered file paths
        dropoff_file = get_latest_dropoff_file()
        collection_file = get_latest_collection_file()

        self.dropoff_path_var = tk.StringVar(value=str(dropoff_file) if dropoff_file else "")
        self.collection_path_var = tk.StringVar(value=str(collection_file) if collection_file else "")
        self.update_in_place_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="Pronto. Sincronize com a Shopee ou consulte o histórico.")

        # References to generated/updated files
        self.last_dropoff_file: Optional[Path] = None
        self.last_collection_file: Optional[Path] = None

        self._setup_styles()
        self._build_header()
        self._build_notebook_tabs()
        self._build_status_bar()

        # Automatically load current month stats on startup
        self._load_current_month_data()
        self._refresh_analytics_dropdowns()
        self.bind("<FocusIn>", lambda e: self.refresh_session_status())
        self._schedule_session_check()

    def refresh_session_status(self) -> bool:
        """
        Dynamically verifies Google/Shopee session via cookies inspection
        and updates the modern UI status badge.
        """
        is_connected = self.syncer.has_shopee_session()
        if hasattr(self, "lbl_session_status"):
            if is_connected:
                self.lbl_session_status.config(
                    text="🟢 Shopee SPX: Conectado ✅",
                    bg="#ECFDF5",
                    fg="#065F46",
                )
            else:
                self.lbl_session_status.config(
                    text="🟡 Shopee SPX: Sessão Pendente ⚠️",
                    bg="#FFFBEB",
                    fg="#92400E",
                )
        return is_connected

    def _schedule_session_check(self) -> None:
        """Periodically refreshes session status every 5 seconds."""
        self.refresh_session_status()
        self.after(5000, self._schedule_session_check)

    def _setup_styles(self) -> None:
        """Configures ttk styles for a clean, modern SaaS appearance."""
        style = ttk.Style(self)
        style.theme_use("clam")

        # Notebook tabs styling
        style.configure("TNotebook", background="#F8FAFC", borderwidth=0)
        style.configure(
            "TNotebook.Tab",
            font=("Segoe UI", 10, "bold"),
            padding=(24, 10),
            background="#E2E8F0",
            foreground="#475569",
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", "#FFFFFF"), ("active", "#F1F5F9")],
            foreground=[("selected", "#EE4D2D")],
        )

        style.configure(
            "Primary.TButton",
            font=("Segoe UI", 11, "bold"),
            background="#EE4D2D",
            foreground="#FFFFFF",
            padding=(20, 8),
            borderwidth=0,
        )
        style.map("Primary.TButton", background=[("active", "#D73819")])

        style.configure(
            "Secondary.TButton",
            font=("Segoe UI", 9),
            background="#F1F5F9",
            foreground="#1E293B",
            padding=(10, 5),
            borderwidth=1,
        )
        style.map("Secondary.TButton", background=[("active", "#E2E8F0")])

        style.configure(
            "History.TButton",
            font=("Segoe UI", 9, "bold"),
            background="#0F172A",
            foreground="#FFFFFF",
            padding=(14, 6),
            borderwidth=0,
        )
        style.map("History.TButton", background=[("active", "#1E293B")])

        style.configure(
            "Sync.TButton",
            font=("Segoe UI", 10, "bold"),
            background="#2563EB",
            foreground="#FFFFFF",
            padding=(14, 6),
            borderwidth=0,
        )
        style.map("Sync.TButton", background=[("active", "#1D4ED8")])

    def _build_header(self) -> None:
        """Builds top modern header banner with branding and session pill."""
        header_frame = tk.Frame(self, bg="#0F172A", height=78)
        header_frame.pack(fill="x", side="top")

        # Accent top bar (Shopee orange)
        accent_bar = tk.Frame(header_frame, bg="#EE4D2D", height=3)
        accent_bar.pack(fill="x", side="top")

        container = tk.Frame(header_frame, bg="#0F172A")
        container.pack(fill="both", expand=True, padx=20, pady=8)

        # Left branding
        brand_frame = tk.Frame(container, bg="#0F172A")
        brand_frame.pack(side="left", fill="y")

        title_label = tk.Label(
            brand_frame,
            text="SHOPEE AGENCY PRO",
            font=("Segoe UI", 15, "bold"),
            fg="#FFFFFF",
            bg="#0F172A",
        )
        title_label.pack(anchor="w")

        subtitle_label = tk.Label(
            brand_frame,
            text="Gestão Operacional, Faturamento Consolidado & Lead Time Útil",
            font=("Segoe UI", 9),
            fg="#94A3B8",
            bg="#0F172A",
        )
        subtitle_label.pack(anchor="w")

        # Right session badge and business hours pill
        right_frame = tk.Frame(container, bg="#0F172A")
        right_frame.pack(side="right", fill="y")

        self.btn_hours_settings = tk.Button(
            right_frame,
            text=f"🕒 Horário Útil: {ScheduleManager.format_current_summary()} ⚙️ Alterar",
            font=("Segoe UI", 8, "bold"),
            fg="#F59E0B",
            bg="#1E293B",
            activebackground="#334155",
            activeforeground="#FDE68A",
            cursor="hand2",
            padx=10,
            pady=4,
            relief="flat",
            bd=0,
            command=self._handle_open_schedule_settings,
        )
        self.btn_hours_settings.pack(side="right", padx=(10, 0))

        is_connected = self.syncer.has_shopee_session()
        self.lbl_session_status = tk.Label(
            right_frame,
            text="🟢 Shopee SPX: Conectado ✅" if is_connected else "🟡 Shopee SPX: Sessão Pendente ⚠️",
            font=("Segoe UI", 8, "bold"),
            bg="#ECFDF5" if is_connected else "#FFFBEB",
            fg="#065F46" if is_connected else "#92400E",
            padx=10,
            pady=4,
            relief="solid",
            bd=1,
        )
        self.lbl_session_status.pack(side="right")

    def _build_notebook_tabs(self) -> None:
        """Builds tabbed view separating Current Month, Past Months History, and Analytics Reports."""
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=20, pady=(10, 4))

        # Tab 1: Mês Atual
        now_dt = datetime.now()
        month_names_pt = [
            "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
            "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro"
        ]
        curr_label = f"{month_names_pt[now_dt.month - 1]}/{now_dt.year}"
        self.tab_current_container = ScrollableFrame(self.notebook, bg="#F8FAFC")
        self.tab_current = self.tab_current_container.scrollable_content
        self.notebook.add(self.tab_current_container, text=f"📊  Mês Atual ({curr_label})")
        self._build_current_month_tab(self.tab_current)

        # Tab 2: Histórico de Meses Anteriores
        self.tab_history_container = ScrollableFrame(self.notebook, bg="#F8FAFC")
        self.tab_history = self.tab_history_container.scrollable_content
        self.notebook.add(self.tab_history_container, text="📅  Histórico de Meses Anteriores")
        self._build_history_tab(self.tab_history)

        # Tab 3: Relatórios: Semanal, Curva Horária, Sameday & Permanência
        self.tab_analytics_container = ScrollableFrame(self.notebook, bg="#F8FAFC")
        self.tab_analytics = self.tab_analytics_container.scrollable_content
        self.notebook.add(self.tab_analytics_container, text="📈  Relatórios: Semanal, Horários, Sameday & Permanência")
        self._build_analytics_tab(self.tab_analytics)

        # Make sure scrollwheel works on inner controls
        self.tab_current_container.bind_mousewheel(self.tab_current)
        self.tab_history_container.bind_mousewheel(self.tab_history)
        self.tab_analytics_container.bind_mousewheel(self.tab_analytics)

    # =========================================================================
    # TAB 1: CURRENT MONTH (MÊS ATUAL)
    # =========================================================================
    def _build_current_month_tab(self, parent: tk.Widget) -> None:
        """Builds the main operational tab for the current month."""
        # 1. Automation Bar
        auto_card = tk.Frame(parent, bg="#FFFFFF", bd=1, relief="solid", highlightbackground="#E2E8F0", highlightthickness=1)
        auto_card.pack(fill="x", padx=10, pady=(10, 6))

        a_inner = tk.Frame(auto_card, bg="#FFFFFF", padx=14, pady=10)
        a_inner.pack(fill="x")

        lbl_spx = tk.Label(
            a_inner,
            text="🤖 Automação Shopee SPX:",
            font=("Segoe UI", 10, "bold"),
            bg="#FFFFFF",
            fg="#0F172A",
        )
        lbl_spx.pack(side="left", padx=(0, 10))

        btn_sync = ttk.Button(
            a_inner,
            text="⚡ Sincronizar Agora (Download Automático)",
            style="Sync.TButton",
            command=self._start_portal_sync_thread,
        )
        btn_sync.pack(side="left", padx=6)

        btn_login = tk.Button(
            a_inner,
            text="🔑 Conectar / Reconectar Conta",
            font=("Segoe UI", 9, "bold"),
            bg="#F1F5F9",
            fg="#1E293B",
            relief="solid",
            bd=1,
            cursor="hand2",
            padx=10,
            pady=4,
            command=self._start_login_browser_thread,
        )
        btn_login.pack(side="left", padx=6)

        self.btn_tab1_hours = tk.Button(
            a_inner,
            text=f"🕒 Horário da Agência: {ScheduleManager.format_current_summary()} ⚙️",
            font=("Segoe UI", 9, "bold"),
            bg="#FEF3C7",
            fg="#92400E",
            activebackground="#FDE68A",
            activeforeground="#78350F",
            relief="solid",
            bd=1,
            cursor="hand2",
            padx=12,
            pady=4,
            command=self._handle_open_schedule_settings,
        )
        self.btn_tab1_hours.pack(side="left", padx=6)

        btn_refresh = tk.Button(
            a_inner,
            text="🔄 Atualizar Status",
            font=("Segoe UI", 8),
            bg="#FFFFFF",
            fg="#475569",
            relief="groove",
            cursor="hand2",
            padx=8,
            pady=3,
            command=lambda: [self.refresh_session_status(), self._load_current_month_data()],
        )
        btn_refresh.pack(side="right", padx=(6, 0))

        # 2. Local File Fallback Ingestion
        file_card = tk.Frame(parent, bg="#FFFFFF", bd=1, relief="solid", highlightbackground="#E2E8F0", highlightthickness=1)
        file_card.pack(fill="x", padx=10, pady=(0, 8))

        f_inner = tk.Frame(file_card, bg="#FFFFFF", padx=14, pady=10)
        f_inner.pack(fill="x")

        f_top = tk.Frame(f_inner, bg="#FFFFFF")
        f_top.pack(fill="x", pady=(0, 6))

        tk.Label(
            f_top,
            text="Ou selecione arquivos locais manualmente:",
            font=("Segoe UI", 9, "bold"),
            bg="#FFFFFF",
            fg="#334155",
        ).pack(side="left")

        auto_find_btn = tk.Button(
            f_top,
            text="🔍 Localizar Automaticamente em Downloads",
            font=("Segoe UI", 8, "bold"),
            bg="#EFF6FF",
            fg="#2563EB",
            relief="solid",
            bd=1,
            cursor="hand2",
            padx=8,
            pady=2,
            command=self._handle_auto_find_both_files,
        )
        auto_find_btn.pack(side="right")

        # Row Drop-off
        r_drop = tk.Frame(f_inner, bg="#FFFFFF")
        r_drop.pack(fill="x", pady=2)
        tk.Label(r_drop, text="Drop-off:", font=("Segoe UI", 8, "bold"), bg="#FFFFFF", width=10, anchor="w", fg="#475569").pack(side="left")
        tk.Entry(r_drop, textvariable=self.dropoff_path_var, font=("Segoe UI", 8), bd=1, relief="solid").pack(side="left", fill="x", expand=True, padx=(0, 6))
        ttk.Button(r_drop, text="Procurar...", style="Secondary.TButton", command=self._handle_browse_dropoff).pack(side="right")

        # Row Collection
        r_coll = tk.Frame(f_inner, bg="#FFFFFF")
        r_coll.pack(fill="x", pady=2)
        tk.Label(r_coll, text="Retiradas:", font=("Segoe UI", 8, "bold"), bg="#FFFFFF", width=10, anchor="w", fg="#475569").pack(side="left")
        tk.Entry(r_coll, textvariable=self.collection_path_var, font=("Segoe UI", 8), bd=1, relief="solid").pack(side="left", fill="x", expand=True, padx=(0, 6))
        ttk.Button(r_coll, text="Procurar...", style="Secondary.TButton", command=self._handle_browse_collection).pack(side="right")

        # 3. Main Action Button
        action_frame = tk.Frame(parent, bg="#F8FAFC")
        action_frame.pack(fill="x", padx=10, pady=(0, 10))

        self.btn_calculate = ttk.Button(
            action_frame,
            text="▶  PROCESSAR PLANILHAS E GRAVAR NO MÊS ATUAL",
            style="Primary.TButton",
            command=self._start_processing_thread,
        )
        self.btn_calculate.pack(fill="x", ipady=4)

        # 4. Current Month Dashboard KPIs (Responsive Grid)
        lbl_fin = tk.Label(
            parent,
            text="INDICADORES FINANCEIROS CONSOLIDADOS (MÊS ATUAL)",
            font=("Segoe UI", 9, "bold"),
            fg="#0F172A",
            bg="#F8FAFC",
        )
        lbl_fin.pack(anchor="w", padx=10, pady=(2, 4))

        fin_grid = tk.Frame(parent, bg="#F8FAFC")
        fin_grid.pack(fill="x", padx=6, pady=(0, 10))
        for col_idx in range(4):
            fin_grid.grid_columnconfigure(col_idx, weight=1)

        self.cur_card_total_rev = self._create_modern_kpi_card(
            fin_grid, "FATURAMENTO TOTAL DO MÊS", "R$ --,--", "Devoluções + Postagens + Retiradas", val_color="#059669", accent_color="#10B981"
        )
        self.cur_card_total_rev.grid(row=0, column=0, sticky="nsew", padx=4, pady=2)

        self.cur_card_returns = self._create_modern_kpi_card(
            fin_grid, "DEVOLUÇÕES (R$ 0,80)", "-- un", "R$ --,-- faturados", val_color="#2563EB", accent_color="#3B82F6"
        )
        self.cur_card_returns.grid(row=0, column=1, sticky="nsew", padx=4, pady=2)

        self.cur_card_pooled_postagem = self._create_modern_kpi_card(
            fin_grid, "POSTAGENS + RETIRADAS (POOL)", "-- un", "R$ --,-- faturados (Faixas)", val_color="#1E293B", accent_color="#64748B"
        )
        self.cur_card_pooled_postagem.grid(row=0, column=2, sticky="nsew", padx=4, pady=2)

        self.cur_card_volume_moved = self._create_modern_kpi_card(
            fin_grid, "VOLUME TOTAL FATURÁVEL", "-- un", "Saíram vs Recebidos", val_color="#7C3AED", accent_color="#8B5CF6"
        )
        self.cur_card_volume_moved.grid(row=0, column=3, sticky="nsew", padx=4, pady=2)

        # 5. Lead Time Hero Card
        lbl_ops = tk.Label(
            parent,
            text="LEAD TIME ÚTIL DA AGÊNCIA (DROP-OFF ATÉ O CAMINHÃO)",
            font=("Segoe UI", 9, "bold"),
            fg="#0F172A",
            bg="#F8FAFC",
        )
        lbl_ops.pack(anchor="w", padx=10, pady=(4, 4))

        lead_card = tk.Frame(parent, bg="#FFFFFF", bd=1, relief="solid", highlightbackground="#E2E8F0", highlightthickness=1)
        lead_card.pack(fill="x", padx=10, pady=(0, 10))

        lead_top = tk.Frame(lead_card, bg="#EA580C", height=3)
        lead_top.pack(fill="x", side="top")

        lead_inner = tk.Frame(lead_card, bg="#FFFFFF", padx=16, pady=12)
        lead_inner.pack(fill="x")

        lead_head_row = tk.Frame(lead_inner, bg="#FFFFFF")
        lead_head_row.pack(fill="x")

        lbl_lead_title = tk.Label(
            lead_head_row,
            text="TEMPO MÉDIO DE PERMANÊNCIA EM HORÁRIO DE FUNCIONAMENTO (MÊS ATUAL)",
            font=("Segoe UI", 9, "bold"),
            bg="#FFFFFF",
            fg="#64748B",
        )
        lbl_lead_title.pack(side="left")

        btn_card_hours = tk.Button(
            lead_head_row,
            text="⚙️ Alterar Horário de Atendimento",
            font=("Segoe UI", 8, "bold"),
            bg="#EFF6FF",
            fg="#2563EB",
            relief="flat",
            cursor="hand2",
            padx=8,
            pady=2,
            command=self._handle_open_schedule_settings,
        )
        btn_card_hours.pack(side="right")

        self.cur_lbl_lead_value = tk.Label(
            lead_inner,
            text="--:--:--",
            font=("Segoe UI", 26, "bold"),
            bg="#FFFFFF",
            fg="#EA580C",
        )
        self.cur_lbl_lead_value.pack(anchor="w", pady=(2, 2))

        self.cur_lbl_lead_details = tk.Label(
            lead_inner,
            text=f"Média em minutos: -- | Horário de funcionamento: {ScheduleManager.format_current_summary()}",
            font=("Segoe UI", 9),
            bg="#FFFFFF",
            fg="#475569",
        )
        self.cur_lbl_lead_details.pack(anchor="w")

        b_sub = tk.Frame(lead_card, bg="#F8FAFC", bd=1, relief="solid")
        b_sub.pack(fill="x", side="bottom")

        self.cur_lbl_ops_footer = tk.Label(
            b_sub,
            text="Menor tempo: --  |  Maior tempo: --  |  Mediana: --  |  Pacotes despachados: --",
            font=("Segoe UI", 8, "bold"),
            bg="#F8FAFC",
            fg="#334155",
            padx=14,
            pady=6,
        )
        self.cur_lbl_ops_footer.pack(anchor="w")

        # 6. Sameday Fulfillment Hero Card (Regra Oficial Shopee SPX)
        lbl_sameday = tk.Label(
            parent,
            text="APURAÇÃO SAMEDAY (EXPEDIR NO MESMO DIA - REGRA OFICIAL SHOPEE)",
            font=("Segoe UI", 9, "bold"),
            fg="#0F172A",
            bg="#F8FAFC",
        )
        lbl_sameday.pack(anchor="w", padx=10, pady=(4, 4))

        same_card = tk.Frame(parent, bg="#FFFFFF", bd=1, relief="solid", highlightbackground="#E2E8F0", highlightthickness=1)
        same_card.pack(fill="x", padx=10, pady=(0, 10))

        same_top = tk.Frame(same_card, bg="#059669", height=3)
        same_top.pack(fill="x", side="top")

        same_inner = tk.Frame(same_card, bg="#FFFFFF", padx=16, pady=12)
        same_inner.pack(fill="x")

        s_title_row = tk.Frame(same_inner, bg="#FFFFFF")
        s_title_row.pack(fill="x")

        tk.Label(
            s_title_row,
            text="PERCENTUAL DE PACOTES RECEBIDOS E EXPEDIDOS NA MESMA DATA",
            font=("Segoe UI", 9, "bold"),
            bg="#FFFFFF",
            fg="#64748B",
        ).pack(side="left")

        self.cur_lbl_sameday_points_badge = tk.Label(
            s_title_row,
            text="-- pontos",
            font=("Segoe UI", 9, "bold"),
            bg="#ECFDF5",
            fg="#065F46",
            padx=10,
            pady=3,
            relief="solid",
            bd=1,
        )
        self.cur_lbl_sameday_points_badge.pack(side="right")

        s_val_row = tk.Frame(same_inner, bg="#FFFFFF")
        s_val_row.pack(fill="x", pady=(2, 2))

        self.cur_lbl_sameday_value = tk.Label(
            s_val_row,
            text="--%",
            font=("Segoe UI", 26, "bold"),
            bg="#FFFFFF",
            fg="#059669",
        )
        self.cur_lbl_sameday_value.pack(side="left")

        self.cur_lbl_sameday_tier_desc = tk.Label(
            s_val_row,
            text="Aguardando dados...",
            font=("Segoe UI", 10, "bold"),
            bg="#FFFFFF",
            fg="#334155",
            padx=12,
        )
        self.cur_lbl_sameday_tier_desc.pack(side="left", fill="y")

        self.cur_lbl_sameday_details = tk.Label(
            same_inner,
            text="Apurado estritamente sobre Drop-off (Postagens e Devoluções levadas pelo caminhão). Retiradas de clientes não entram nesta apuração.",
            font=("Segoe UI", 8),
            bg="#FFFFFF",
            fg="#64748B",
        )
        self.cur_lbl_sameday_details.pack(anchor="w")

        b_same_sub = tk.Frame(same_card, bg="#F8FAFC", bd=1, relief="solid")
        b_same_sub.pack(fill="x", side="bottom")

        tk.Label(
            b_same_sub,
            text="Régua de Pontuação Shopee:  ≥ 97%: 16 pts (Máximo)  |  ≥ 93%: 12 pts  |  ≥ 90%: 10 pts (Mínimo)  |  < 90%: 0 pts",
            font=("Segoe UI", 8, "bold"),
            bg="#F8FAFC",
            fg="#475569",
            padx=14,
            pady=6,
        ).pack(anchor="w")

    # =========================================================================
    # TAB 2: HISTORICAL PAST MONTHS (HISTÓRICO DE MESES ANTERIORES)
    # =========================================================================
    def _build_history_tab(self, parent: tk.Widget) -> None:
        """Builds the dedicated tab for past months exploration."""
        top_hist = tk.Frame(parent, bg="#FFFFFF", bd=1, relief="solid", highlightbackground="#E2E8F0", highlightthickness=1)
        top_hist.pack(fill="x", padx=10, pady=(10, 8))

        t_row = tk.Frame(top_hist, bg="#FFFFFF", padx=14, pady=10)
        t_row.pack(fill="x")

        lbl_sel = tk.Label(
            t_row,
            text="Selecione o Mês para Consultar:",
            font=("Segoe UI", 10, "bold"),
            bg="#FFFFFF",
            fg="#0F172A",
        )
        lbl_sel.pack(side="left", padx=(0, 8))

        self.hist_month_combo = ttk.Combobox(t_row, state="readonly", width=16, font=("Segoe UI", 10))
        self.hist_month_combo.pack(side="left", padx=6)

        btn_load = ttk.Button(
            t_row, text="Consultar Mês Passado", style="History.TButton", command=self._handle_load_past_month
        )
        btn_load.pack(side="left", padx=8)

        btn_export = tk.Button(
            t_row,
            text="📥 Exportar Mês em Planilha Excel",
            font=("Segoe UI", 9, "bold"),
            bg="#ECFDF5",
            fg="#059669",
            relief="solid",
            bd=1,
            cursor="hand2",
            padx=12,
            pady=5,
            command=self._handle_export_history_month_excel,
        )
        btn_export.pack(side="right")

        btn_open_folder = tk.Button(
            t_row,
            text="📂 Abrir Pasta",
            font=("Segoe UI", 9),
            bg="#F1F5F9",
            fg="#334155",
            relief="solid",
            bd=1,
            cursor="hand2",
            padx=10,
            pady=5,
            command=self._handle_open_output_folder,
        )
        btn_open_folder.pack(side="right", padx=(0, 6))

        # Historical KPI Section (Responsive Grid)
        lbl_hist_fin = tk.Label(
            parent,
            text="INDICADORES FINANCEIROS DO MÊS CONSULTADO",
            font=("Segoe UI", 9, "bold"),
            fg="#0F172A",
            bg="#F8FAFC",
        )
        lbl_hist_fin.pack(anchor="w", padx=10, pady=(4, 4))

        hist_fin_grid = tk.Frame(parent, bg="#F8FAFC")
        hist_fin_grid.pack(fill="x", padx=6, pady=(0, 8))
        for col_idx in range(4):
            hist_fin_grid.grid_columnconfigure(col_idx, weight=1)

        self.hist_card_total_rev = self._create_modern_kpi_card(
            hist_fin_grid, "FATURAMENTO DO MÊS", "R$ --,--", "Total faturado no mês", val_color="#059669", accent_color="#10B981"
        )
        self.hist_card_total_rev.grid(row=0, column=0, sticky="nsew", padx=4, pady=2)

        self.hist_card_returns = self._create_modern_kpi_card(
            hist_fin_grid, "DEVOLUÇÕES (R$ 0,80)", "-- un", "R$ --,-- faturados", val_color="#2563EB", accent_color="#3B82F6"
        )
        self.hist_card_returns.grid(row=0, column=1, sticky="nsew", padx=4, pady=2)

        self.hist_card_pooled_postagem = self._create_modern_kpi_card(
            hist_fin_grid, "POSTAGENS + RETIRADAS", "-- un", "R$ --,-- faturados", val_color="#1E293B", accent_color="#64748B"
        )
        self.hist_card_pooled_postagem.grid(row=0, column=2, sticky="nsew", padx=4, pady=2)

        self.hist_card_volume_moved = self._create_modern_kpi_card(
            hist_fin_grid, "VOLUME DO MÊS", "-- un", "Soma de todos os pacotes", val_color="#7C3AED", accent_color="#8B5CF6"
        )
        self.hist_card_volume_moved.grid(row=0, column=3, sticky="nsew", padx=4, pady=2)

        # Historical Tier Breakdown Details Card
        self.hist_tier_card = tk.Frame(parent, bg="#FFFFFF", bd=1, relief="solid", highlightbackground="#E2E8F0", highlightthickness=1)
        self.hist_tier_card.pack(fill="x", padx=10, pady=(0, 8))

        t_accent = tk.Frame(self.hist_tier_card, bg="#3B82F6", height=3)
        t_accent.pack(fill="x", side="top")

        t_body = tk.Frame(self.hist_tier_card, bg="#FFFFFF", padx=14, pady=10)
        t_body.pack(fill="x")

        lbl_tier_title = tk.Label(
            t_body,
            text="DETALHAMENTO DE FAIXAS PROGRESSIVAS DO MÊS",
            font=("Segoe UI", 9, "bold"),
            bg="#FFFFFF",
            fg="#0F172A",
        )
        lbl_tier_title.pack(anchor="w", pady=(0, 4))

        self.lbl_hist_tiers_detail = tk.Label(
            t_body,
            text="Selecione um mês anterior acima para visualizar a distribuição das faixas de remuneração.",
            font=("Segoe UI", 9),
            bg="#FFFFFF",
            fg="#475569",
            justify="left",
        )
        self.lbl_hist_tiers_detail.pack(anchor="w")

        # Historical Operational Lead Time Card
        lbl_hist_ops = tk.Label(
            parent,
            text="LEAD TIME ÚTIL DO MÊS CONSULTADO (DROP-OFF)",
            font=("Segoe UI", 9, "bold"),
            fg="#0F172A",
            bg="#F8FAFC",
        )
        lbl_hist_ops.pack(anchor="w", padx=10, pady=(4, 4))

        hist_lead_card = tk.Frame(parent, bg="#FFFFFF", bd=1, relief="solid", highlightbackground="#E2E8F0", highlightthickness=1)
        hist_lead_card.pack(fill="x", padx=10, pady=(0, 10))

        h_lead_top = tk.Frame(hist_lead_card, bg="#EA580C", height=3)
        h_lead_top.pack(fill="x", side="top")

        h_lead_body = tk.Frame(hist_lead_card, bg="#FFFFFF", padx=16, pady=10)
        h_lead_body.pack(fill="x")

        self.hist_lbl_lead_value = tk.Label(
            h_lead_body,
            text="--:--:--",
            font=("Segoe UI", 24, "bold"),
            bg="#FFFFFF",
            fg="#EA580C",
        )
        self.hist_lbl_lead_value.pack(anchor="w", pady=(0, 2))

        self.hist_lbl_lead_details = tk.Label(
            h_lead_body,
            text="Média em minutos: -- | Mediana: -- | Despachados: --",
            font=("Segoe UI", 9),
            bg="#FFFFFF",
            fg="#64748B",
        )
        self.hist_lbl_lead_details.pack(anchor="w")

        # Historical Sameday Fulfillment Card (Regra Oficial Shopee SPX)
        lbl_hist_sameday = tk.Label(
            parent,
            text="APURAÇÃO SAMEDAY DO MÊS CONSULTADO (REGRA OFICIAL SHOPEE)",
            font=("Segoe UI", 9, "bold"),
            fg="#0F172A",
            bg="#F8FAFC",
        )
        lbl_hist_sameday.pack(anchor="w", padx=10, pady=(4, 4))

        hist_same_card = tk.Frame(parent, bg="#FFFFFF", bd=1, relief="solid", highlightbackground="#E2E8F0", highlightthickness=1)
        hist_same_card.pack(fill="x", padx=10, pady=(0, 10))

        h_same_top = tk.Frame(hist_same_card, bg="#059669", height=3)
        h_same_top.pack(fill="x", side="top")

        h_same_body = tk.Frame(hist_same_card, bg="#FFFFFF", padx=16, pady=10)
        h_same_body.pack(fill="x")

        hs_title_row = tk.Frame(h_same_body, bg="#FFFFFF")
        hs_title_row.pack(fill="x")

        tk.Label(
            hs_title_row,
            text="PERCENTUAL DE PACOTES RECEBIDOS E EXPEDIDOS NA MESMA DATA",
            font=("Segoe UI", 9, "bold"),
            bg="#FFFFFF",
            fg="#64748B",
        ).pack(side="left")

        self.hist_lbl_sameday_points_badge = tk.Label(
            hs_title_row,
            text="-- pontos",
            font=("Segoe UI", 9, "bold"),
            bg="#ECFDF5",
            fg="#065F46",
            padx=10,
            pady=3,
            relief="solid",
            bd=1,
        )
        self.hist_lbl_sameday_points_badge.pack(side="right")

        hs_val_row = tk.Frame(h_same_body, bg="#FFFFFF")
        hs_val_row.pack(fill="x", pady=(2, 2))

        self.hist_lbl_sameday_value = tk.Label(
            hs_val_row,
            text="--%",
            font=("Segoe UI", 24, "bold"),
            bg="#FFFFFF",
            fg="#059669",
        )
        self.hist_lbl_sameday_value.pack(side="left")

        self.hist_lbl_sameday_tier_desc = tk.Label(
            hs_val_row,
            text="Aguardando consulta...",
            font=("Segoe UI", 10, "bold"),
            bg="#FFFFFF",
            fg="#334155",
            padx=12,
        )
        self.hist_lbl_sameday_tier_desc.pack(side="left", fill="y")

        self.hist_lbl_sameday_details = tk.Label(
            h_same_body,
            text="Apurado estritamente sobre Drop-off (Postagens e Devoluções levadas pelo caminhão). Retiradas de clientes não entram nesta apuração.",
            font=("Segoe UI", 8),
            bg="#FFFFFF",
            fg="#64748B",
        )
        self.hist_lbl_sameday_details.pack(anchor="w")

        h_b_same_sub = tk.Frame(hist_same_card, bg="#F8FAFC", bd=1, relief="solid")
        h_b_same_sub.pack(fill="x", side="bottom")

        tk.Label(
            h_b_same_sub,
            text="Régua de Pontuação Shopee:  ≥ 97%: 16 pts (Máximo)  |  ≥ 93%: 12 pts  |  ≥ 90%: 10 pts (Mínimo)  |  < 90%: 0 pts",
            font=("Segoe UI", 8, "bold"),
            bg="#F8FAFC",
            fg="#475569",
            padx=14,
            pady=6,
        ).pack(anchor="w")

        self._refresh_history_months_dropdown()

    # =========================================================================
    # TAB 3: RELATÓRIOS: SEMANAL & HORÁRIOS (ANALYTICS)
    # =========================================================================
    def _build_analytics_tab(self, parent: tk.Widget) -> None:
        """
        Builds the analytics tab featuring weekly Lead Time breakdown,
        interactive week-over-week truck shift comparison, and hourly inbound volume distribution.
        """
        # 1. Top Control Bar (Month selection & Excel export)
        ctrl_card = tk.Frame(
            parent,
            bg="#FFFFFF",
            bd=1,
            relief="solid",
            highlightbackground="#E2E8F0",
            highlightthickness=1,
        )
        ctrl_card.pack(fill="x", padx=10, pady=(10, 6))

        c_inner = tk.Frame(ctrl_card, bg="#FFFFFF", padx=14, pady=10)
        c_inner.pack(fill="x")

        # Top row: Month combo + Refresh button + Export Excel button
        c_top = tk.Frame(c_inner, bg="#FFFFFF")
        c_top.pack(fill="x")

        lbl_m = tk.Label(
            c_top,
            text="📅 Mês de Análise:",
            font=("Segoe UI", 9, "bold"),
            bg="#FFFFFF",
            fg="#0F172A",
        )
        lbl_m.pack(side="left", padx=(0, 6))

        self.ana_month_combo = ttk.Combobox(c_top, width=12, state="readonly")
        self.ana_month_combo.pack(side="left", padx=(0, 10))
        self.ana_month_combo.bind("<<ComboboxSelected>>", lambda e: self._load_analytics_data())

        btn_ana_refresh = ttk.Button(
            c_top,
            text="🔄 Atualizar Indicadores",
            style="Secondary.TButton",
            command=self._load_analytics_data,
        )
        btn_ana_refresh.pack(side="left", padx=4)

        btn_ana_hours = ttk.Button(
            c_top,
            text="🕒 Horários da Agência",
            style="Secondary.TButton",
            command=self._handle_open_schedule_settings,
        )
        btn_ana_hours.pack(side="left", padx=4)

        btn_ana_export = ttk.Button(
            c_top,
            text="📥 Relatório Analítico (4 Abas)",
            style="Sync.TButton",
            command=self._handle_export_analytics_excel,
        )
        btn_ana_export.pack(side="right", padx=4)

        btn_audit_export = ttk.Button(
            c_top,
            text="📑 Auditoria com Fórmulas (Excel)",
            style="Secondary.TButton",
            command=self._handle_export_audit_excel,
        )
        btn_audit_export.pack(side="right", padx=4)

        btn_ana_open_folder = ttk.Button(
            c_top,
            text="📂 Abrir Pasta",
            style="Secondary.TButton",
            command=self._handle_open_output_folder,
        )
        btn_ana_open_folder.pack(side="right", padx=4)

        lbl_ana_desc = tk.Label(
            c_inner,
            text="Acompanhe a evolução do Lead Time por semana para avaliar a troca de horário do motorista e analise a curva horária de chegada dos pacotes.",
            font=("Segoe UI", 8),
            bg="#FFFFFF",
            fg="#64748B",
        )
        lbl_ana_desc.pack(anchor="w", pady=(6, 0))

        # 2. Section 1: Lead Time Semanal
        sec1_header = tk.Frame(parent, bg="#F8FAFC")
        sec1_header.pack(fill="x", padx=10, pady=(10, 4))

        tk.Label(
            sec1_header,
            text="📅 LEAD TIME SEMANAL (DROP-OFF ATÉ A COLETA DO CAMINHÃO)",
            font=("Segoe UI", 9, "bold"),
            fg="#0F172A",
            bg="#F8FAFC",
        ).pack(anchor="w")

        tk.Label(
            sec1_header,
            text="Métricas consolidadas semana a semana (ISO). O horário típico indica a média aproximada de saída do caminhão.",
            font=("Segoe UI", 8),
            fg="#64748B",
            bg="#F8FAFC",
        ).pack(anchor="w")

        # Container for weekly cards (will be populated dynamically in _render_weekly_metrics)
        self.ana_weeks_container = tk.Frame(parent, bg="#F8FAFC")
        self.ana_weeks_container.pack(fill="x", padx=6, pady=(0, 8))

        # Interactive Comparison Card (Week A vs Week B)
        comp_card = tk.Frame(
            parent,
            bg="#FFFFFF",
            bd=1,
            relief="solid",
            highlightbackground="#E2E8F0",
            highlightthickness=1,
        )
        comp_card.pack(fill="x", padx=10, pady=(0, 12))

        c_accent = tk.Frame(comp_card, bg="#6366F1", height=3)
        c_accent.pack(fill="x", side="top")

        comp_body = tk.Frame(comp_card, bg="#FFFFFF", padx=14, pady=10)
        comp_body.pack(fill="x")

        tk.Label(
            comp_body,
            text="⚖️ COMPARAR DUAS SEMANAS (ANÁLISE DE IMPACTO DO HORÁRIO DO MOTORISTA)",
            font=("Segoe UI", 9, "bold"),
            bg="#FFFFFF",
            fg="#0F172A",
        ).pack(anchor="w", pady=(0, 2))

        tk.Label(
            comp_body,
            text="Selecione as semanas que deseja contrastar (por exemplo: Semana antes da troca de horário vs Semana atual).",
            font=("Segoe UI", 8),
            bg="#FFFFFF",
            fg="#64748B",
        ).pack(anchor="w", pady=(0, 8))

        # Selectors row
        sel_row = tk.Frame(comp_body, bg="#FFFFFF")
        sel_row.pack(fill="x", pady=(0, 8))

        tk.Label(sel_row, text="Semana Base (Antes):", font=("Segoe UI", 8, "bold"), bg="#FFFFFF", fg="#334155").pack(side="left", padx=(0, 4))
        self.ana_combo_week_a = ttk.Combobox(sel_row, width=28, state="readonly")
        self.ana_combo_week_a.pack(side="left", padx=(0, 14))

        tk.Label(sel_row, text="Semana Comparada (Depois):", font=("Segoe UI", 8, "bold"), bg="#FFFFFF", fg="#334155").pack(side="left", padx=(0, 4))
        self.ana_combo_week_b = ttk.Combobox(sel_row, width=28, state="readonly")
        self.ana_combo_week_b.pack(side="left", padx=(0, 14))

        btn_run_comp = tk.Button(
            sel_row,
            text="Comparar Semanas",
            font=("Segoe UI", 8, "bold"),
            bg="#6366F1",
            fg="#FFFFFF",
            relief="flat",
            cursor="hand2",
            padx=12,
            pady=3,
            command=self._handle_compare_weeks,
        )
        btn_run_comp.pack(side="left")

        # Result box
        self.ana_comp_result_frame = tk.Frame(
            comp_body,
            bg="#F8FAFC",
            bd=1,
            relief="solid",
            highlightbackground="#CBD5E1",
            padx=12,
            pady=8,
        )
        self.ana_comp_result_frame.pack(fill="x")

        self.lbl_ana_comp_delta = tk.Label(
            self.ana_comp_result_frame,
            text="Selecione duas semanas acima e clique em 'Comparar Semanas' para ver o comparativo.",
            font=("Segoe UI", 9, "bold"),
            bg="#F8FAFC",
            fg="#475569",
            justify="left",
        )
        self.lbl_ana_comp_delta.pack(anchor="w")

        self.lbl_ana_comp_summary = tk.Label(
            self.ana_comp_result_frame,
            text="",
            font=("Segoe UI", 8),
            bg="#F8FAFC",
            fg="#64748B",
            justify="left",
            wraplength=850,
        )
        self.lbl_ana_comp_summary.pack(anchor="w", pady=(2, 0))

        # 3. Section 2: Hourly Inbound Distribution
        sec2_header = tk.Frame(parent, bg="#F8FAFC")
        sec2_header.pack(fill="x", padx=10, pady=(4, 4))

        tk.Label(
            sec2_header,
            text="⏰ VOLUMETRIA DE ENTRADA POR FAIXA HORÁRIA (08:00 ÀS 19:30)",
            font=("Segoe UI", 9, "bold"),
            fg="#0F172A",
            bg="#F8FAFC",
        ).pack(anchor="w")

        tk.Label(
            sec2_header,
            text="Curva de fluxo de recebimento de pacotes na agência para identificar horários de pico e calibrar o horário de coleta.",
            font=("Segoe UI", 8),
            fg="#64748B",
            bg="#F8FAFC",
        ).pack(anchor="w")

        # Hourly Card Container
        self.ana_hourly_card = tk.Frame(
            parent,
            bg="#FFFFFF",
            bd=1,
            relief="solid",
            highlightbackground="#E2E8F0",
            highlightthickness=1,
        )
        self.ana_hourly_card.pack(fill="x", padx=10, pady=(0, 14))

        h_accent = tk.Frame(self.ana_hourly_card, bg="#0EA5E9", height=3)
        h_accent.pack(fill="x", side="top")

        h_body = tk.Frame(self.ana_hourly_card, bg="#FFFFFF", padx=14, pady=10)
        h_body.pack(fill="x")

        # Filter bar inside hourly card
        h_filter_bar = tk.Frame(h_body, bg="#FFFFFF")
        h_filter_bar.pack(fill="x", pady=(0, 10))

        tk.Label(
            h_filter_bar,
            text="Filtrar por Semana:",
            font=("Segoe UI", 8, "bold"),
            bg="#FFFFFF",
            fg="#334155",
        ).pack(side="left", padx=(0, 6))

        self.ana_hourly_week_filter = ttk.Combobox(h_filter_bar, width=24, state="readonly")
        self.ana_hourly_week_filter.pack(side="left", padx=(0, 10))
        self.ana_hourly_week_filter.bind("<<ComboboxSelected>>", lambda e: self._on_hourly_filter_changed())

        # Container for horizontal bars
        self.ana_hourly_rows_frame = tk.Frame(h_body, bg="#FFFFFF")
        self.ana_hourly_rows_frame.pack(fill="x", pady=(0, 10))

        # Insights Box
        self.ana_insight_box = tk.Frame(
            h_body,
            bg="#F0FDF4",
            bd=1,
            relief="solid",
            highlightbackground="#86EFAC",
            padx=12,
            pady=8,
        )
        self.ana_insight_box.pack(fill="x")

        self.lbl_ana_insight = tk.Label(
            self.ana_insight_box,
            text="",
            font=("Segoe UI", 8),
            bg="#F0FDF4",
            fg="#166534",
            justify="left",
            wraplength=850,
        )
        self.lbl_ana_insight.pack(anchor="w")

        # 4. Section 3: Sameday Scorecard & Daily Audit (Regra Oficial Shopee SPX)
        sec3_header = tk.Frame(parent, bg="#F8FAFC")
        sec3_header.pack(fill="x", padx=10, pady=(10, 4))

        tk.Label(
            sec3_header,
            text="🎯 APURAÇÃO SAMEDAY (EXPEDIÇÃO NO MESMO DIA - REGRA OFICIAL SHOPEE SPX)",
            font=("Segoe UI", 9, "bold"),
            fg="#0F172A",
            bg="#F8FAFC",
        ).pack(anchor="w")

        tk.Label(
            sec3_header,
            text="Fórmula Oficial Shopee: Sameday = (Expedidos no mesmo dia ÷ Total expedido no dia) × 100. Válido exclusivamente para Drop-off (Postagens e Devoluções levadas pelo caminhão). Retiradas de compradores não contam.",
            font=("Segoe UI", 8),
            fg="#64748B",
            bg="#F8FAFC",
        ).pack(anchor="w")

        # Container for Sameday Section
        self.ana_sameday_card = tk.Frame(
            parent,
            bg="#FFFFFF",
            bd=1,
            relief="solid",
            highlightbackground="#E2E8F0",
            highlightthickness=1,
        )
        self.ana_sameday_card.pack(fill="x", padx=10, pady=(0, 16))

        same_accent = tk.Frame(self.ana_sameday_card, bg="#10B981", height=3)
        same_accent.pack(fill="x", side="top")

        same_body = tk.Frame(self.ana_sameday_card, bg="#FFFFFF", padx=14, pady=10)
        same_body.pack(fill="x")

        # Scale Banner
        scale_banner = tk.Frame(same_body, bg="#F0FDF4", bd=1, relief="solid", highlightbackground="#86EFAC", padx=10, pady=8)
        scale_banner.pack(fill="x", pady=(0, 10))

        tk.Label(
            scale_banner,
            text="🏆 Régua Oficial de Pontuação Shopee SPX:",
            font=("Segoe UI", 9, "bold"),
            bg="#F0FDF4",
            fg="#166534",
        ).pack(side="left", padx=(0, 10))

        scale_badges = [
            ("≥ 97%: 16 pts (Máxima)", "#065F46", "#D1FAE5"),
            ("≥ 93%: 12 pts (Alta)", "#1E40AF", "#DBEAFE"),
            ("≥ 90%: 10 pts (Mínima)", "#92400E", "#FEF3C7"),
            ("< 90%: 0 pts (Abaixo)", "#991B1B", "#FEE2E2"),
        ]
        for badge_text, badge_fg, badge_bg in scale_badges:
            tk.Label(
                scale_banner,
                text=badge_text,
                font=("Segoe UI", 8, "bold"),
                bg=badge_bg,
                fg=badge_fg,
                padx=8,
                pady=2,
                relief="solid",
                bd=1,
            ).pack(side="left", padx=4)

        # Monthly summary banner inside Sameday card
        self.ana_sameday_summary_bar = tk.Frame(same_body, bg="#F8FAFC", bd=1, relief="solid", highlightbackground="#E2E8F0", padx=12, pady=8)
        self.ana_sameday_summary_bar.pack(fill="x", pady=(0, 10))

        self.lbl_ana_sameday_month_title = tk.Label(
            self.ana_sameday_summary_bar,
            text="Resumo Sameday do Mês:",
            font=("Segoe UI", 9, "bold"),
            bg="#F8FAFC",
            fg="#0F172A",
        )
        self.lbl_ana_sameday_month_title.pack(side="left", padx=(0, 12))

        self.lbl_ana_sameday_month_stat = tk.Label(
            self.ana_sameday_summary_bar,
            text="--% (0 pts)",
            font=("Segoe UI", 11, "bold"),
            bg="#F8FAFC",
            fg="#059669",
        )
        self.lbl_ana_sameday_month_stat.pack(side="left", padx=(0, 12))

        self.lbl_ana_sameday_month_detail = tk.Label(
            self.ana_sameday_summary_bar,
            text="",
            font=("Segoe UI", 8),
            bg="#F8FAFC",
            fg="#475569",
        )
        self.lbl_ana_sameday_month_detail.pack(side="left")

        # Container for daily rows table
        self.ana_sameday_rows_frame = tk.Frame(same_body, bg="#FFFFFF")
        self.ana_sameday_rows_frame.pack(fill="x", pady=(0, 4))

        # 5. Section 4: Tempo de Permanência do Pacote na Agência (Dwell Time)
        sec4_header = tk.Frame(parent, bg="#F8FAFC")
        sec4_header.pack(fill="x", padx=10, pady=(10, 4))

        tk.Label(
            sec4_header,
            text="📦 TEMPO DE PERMANÊNCIA DO PACOTE NA AGÊNCIA (DWELL TIME)",
            font=("Segoe UI", 9, "bold"),
            fg="#0F172A",
            bg="#F8FAFC",
        ).pack(anchor="w")

        tk.Label(
            sec4_header,
            text="Mede o tempo real total decorrido desde a recepção física no ponto até o despacho pelo caminhão (Drop-off) ou a retirada pelo comprador (Collection).",
            font=("Segoe UI", 8),
            fg="#64748B",
            bg="#F8FAFC",
        ).pack(anchor="w")

        self.ana_dwell_card = tk.Frame(
            parent,
            bg="#FFFFFF",
            bd=1,
            relief="solid",
            highlightbackground="#E2E8F0",
            highlightthickness=1,
        )
        self.ana_dwell_card.pack(fill="x", padx=10, pady=(0, 20))

        dwell_accent = tk.Frame(self.ana_dwell_card, bg="#2563EB", height=3)
        dwell_accent.pack(fill="x", side="top")

        dwell_body = tk.Frame(self.ana_dwell_card, bg="#FFFFFF", padx=14, pady=10)
        dwell_body.pack(fill="x")

        # 4 KPI Mini-Cards Grid for Dwell Time
        dwell_kpi_grid = tk.Frame(dwell_body, bg="#FFFFFF")
        dwell_kpi_grid.pack(fill="x", pady=(0, 10))
        for c_i in range(4):
            dwell_kpi_grid.grid_columnconfigure(c_i, weight=1)

        self.dwell_card_drop_avg = self._create_modern_kpi_card(
            dwell_kpi_grid, "MÉDIA DROP-OFF (CAMINHÃO)", "--:--", "Tempo médio até o despacho", val_color="#2563EB", accent_color="#3B82F6"
        )
        self.dwell_card_drop_avg.grid(row=0, column=0, sticky="nsew", padx=3, pady=2)

        self.dwell_card_coll_avg = self._create_modern_kpi_card(
            dwell_kpi_grid, "MÉDIA RETIRADAS (COMPRADOR)", "--:--", "Tempo até a retirada física", val_color="#7C3AED", accent_color="#8B5CF6"
        )
        self.dwell_card_coll_avg.grid(row=0, column=1, sticky="nsew", padx=3, pady=2)

        self.dwell_card_min = self._create_modern_kpi_card(
            dwell_kpi_grid, "MENOR TEMPO NO PONTO", "--", "Pacote despachado mais rápido", val_color="#059669", accent_color="#10B981"
        )
        self.dwell_card_min.grid(row=0, column=2, sticky="nsew", padx=3, pady=2)

        self.dwell_card_max = self._create_modern_kpi_card(
            dwell_kpi_grid, "MAIOR TEMPO NO PONTO", "--", "Pacote com maior tempo em estoque", val_color="#DC2626", accent_color="#EF4444"
        )
        self.dwell_card_max.grid(row=0, column=3, sticky="nsew", padx=3, pady=2)

        # Tier Distribution Header
        tk.Label(
            dwell_body,
            text="📊 Distribuição por Faixa de Tempo de Permanência:",
            font=("Segoe UI", 9, "bold"),
            bg="#FFFFFF",
            fg="#0F172A",
        ).pack(anchor="w", pady=(6, 4))

        self.ana_dwell_tier_rows = tk.Frame(dwell_body, bg="#FFFFFF")
        self.ana_dwell_tier_rows.pack(fill="x", pady=(0, 10))

        # Top 10 Longest Dwelling Packages Header
        tk.Label(
            dwell_body,
            text="⏳ Top 10 Pacotes com Maior Tempo de Permanência na Agência:",
            font=("Segoe UI", 9, "bold"),
            bg="#FFFFFF",
            fg="#0F172A",
        ).pack(anchor="w", pady=(6, 4))

        self.ana_dwell_longest_rows = tk.Frame(dwell_body, bg="#FFFFFF")
        self.ana_dwell_longest_rows.pack(fill="x", pady=(0, 4))

    def _render_weekly_metrics(self) -> None:
        """Dynamically populates weekly metric cards in the analytics tab."""
        for widget in self.ana_weeks_container.winfo_children():
            widget.destroy()

        if not self.current_weekly_metrics:
            empty_lbl = tk.Label(
                self.ana_weeks_container,
                text="Nenhum dado de drop-off disponível para o mês selecionado.",
                font=("Segoe UI", 9),
                bg="#F8FAFC",
                fg="#64748B",
                pady=10,
            )
            empty_lbl.pack(anchor="w", padx=10)
            return

        cards_per_row = 3
        for col in range(cards_per_row):
            self.ana_weeks_container.grid_columnconfigure(col, weight=1)

        for idx, metric in enumerate(self.current_weekly_metrics):
            row = idx // cards_per_row
            col = idx % cards_per_row

            card = tk.Frame(
                self.ana_weeks_container,
                bg="#FFFFFF",
                bd=1,
                relief="solid",
                highlightbackground="#E2E8F0",
                highlightthickness=1,
            )
            card.grid(row=row, column=col, sticky="nsew", padx=4, pady=4)

            top_bar = tk.Frame(card, bg="#EE4D2D", height=3)
            top_bar.pack(fill="x", side="top")

            c_inner = tk.Frame(card, bg="#FFFFFF", padx=12, pady=10)
            c_inner.pack(fill="both", expand=True)

            tk.Label(
                c_inner,
                text=metric.label,
                font=("Segoe UI", 9, "bold"),
                bg="#FFFFFF",
                fg="#0F172A",
            ).pack(anchor="w")

            tk.Label(
                c_inner,
                text=f"Período: {metric.date_range_str}",
                font=("Segoe UI", 8),
                bg="#FFFFFF",
                fg="#64748B",
            ).pack(anchor="w", pady=(0, 4))

            tk.Label(
                c_inner,
                text=metric.average_formatted,
                font=("Segoe UI", 18, "bold"),
                bg="#FFFFFF",
                fg="#EA580C" if metric.dispatched_count > 0 else "#94A3B8",
            ).pack(anchor="w")

            tk.Label(
                c_inner,
                text=f"Média: {metric.average_minutes:.1f} min ({metric.dispatched_count} pacotes desp.)",
                font=("Segoe UI", 8),
                bg="#FFFFFF",
                fg="#334155",
            ).pack(anchor="w")

            tk.Label(
                c_inner,
                text=f"Mediana: {metric.median_formatted} | Mín: {metric.min_formatted} | Máx: {metric.max_formatted}",
                font=("Segoe UI", 7),
                bg="#FFFFFF",
                fg="#64748B",
            ).pack(anchor="w", pady=(2, 4))

            truck_frame = tk.Frame(c_inner, bg="#F0F9FF", bd=1, relief="solid", highlightbackground="#BAE6FD")
            truck_frame.pack(fill="x", pady=(2, 0))

            tk.Label(
                truck_frame,
                text=f"🚛 Coleta do Caminhão: ~{metric.typical_truck_time}",
                font=("Segoe UI", 8, "bold"),
                bg="#F0F9FF",
                fg="#0369A1",
                padx=6,
                pady=2,
            ).pack(anchor="w")

        # Recursively bind scroll wheel to new cards
        self.tab_analytics_container.bind_mousewheel(self.ana_weeks_container)

    def _render_hourly_metrics(self) -> None:
        """Renders the horizontal proportional volume bars for hourly distribution."""
        for widget in self.ana_hourly_rows_frame.winfo_children():
            widget.destroy()

        if not self.current_hourly_metrics:
            empty_lbl = tk.Label(
                self.ana_hourly_rows_frame,
                text="Nenhum registro de recebimento no período selecionado.",
                font=("Segoe UI", 9),
                bg="#FFFFFF",
                fg="#64748B",
            )
            empty_lbl.pack(anchor="w")
            return

        max_pct = max((m.percentage for m in self.current_hourly_metrics), default=1.0)
        if max_pct <= 0:
            max_pct = 1.0

        for metric in self.current_hourly_metrics:
            row_frame = tk.Frame(self.ana_hourly_rows_frame, bg="#FFFFFF", pady=2)
            row_frame.pack(fill="x")

            lbl_time = tk.Label(
                row_frame,
                text=metric.hour_bin,
                font=("Segoe UI", 8, "bold" if metric.is_peak else "normal"),
                bg="#FFFFFF",
                fg="#0F172A" if metric.is_peak else "#475569",
                width=14,
                anchor="w",
            )
            lbl_time.pack(side="left")

            bar_width = 320
            bar_height = 16
            canv = tk.Canvas(row_frame, width=bar_width, height=bar_height, bg="#F1F5F9", highlightthickness=0)
            canv.pack(side="left", padx=8)

            fill_width = int((metric.percentage / max_pct) * (bar_width - 4))
            bar_color = "#EE4D2D" if metric.is_peak else "#3B82F6"

            if fill_width > 0:
                canv.create_rectangle(0, 0, max(fill_width, 4), bar_height, fill=bar_color, width=0)

            lbl_vol = tk.Label(
                row_frame,
                text=f"{metric.package_count:>3} un ({metric.percentage:4.1f}%)",
                font=("Segoe UI", 8, "bold" if metric.is_peak else "normal"),
                bg="#FFFFFF",
                fg="#0F172A",
                width=12,
                anchor="w",
            )
            lbl_vol.pack(side="left", padx=(4, 8))

            if metric.is_peak:
                badge = tk.Label(
                    row_frame,
                    text="🔥 PICO DE ENTRADA",
                    font=("Segoe UI", 7, "bold"),
                    bg="#FEF2F2",
                    fg="#DC2626",
                    padx=6,
                    pady=1,
                    relief="solid",
                    bd=1,
                )
                badge.pack(side="left")

        # Recursively bind scroll wheel to new rows
        self.tab_analytics_container.bind_mousewheel(self.ana_hourly_rows_frame)

    def _on_hourly_filter_changed(self) -> None:
        """Handles user selecting a specific week filter for the hourly distribution."""
        selected_month = self.ana_month_combo.get().strip() or self.current_month_str
        chosen_filter = self.ana_hourly_week_filter.get().strip()

        iso_week_to_filter = None
        if "Semana" in chosen_filter:
            try:
                parts = chosen_filter.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    w_num = int(parts[1])
                    matching_m = next((m for m in self.current_weekly_metrics if m.week_number == w_num), None)
                    if matching_m and matching_m.iso_week > 0:
                        iso_week_to_filter = matching_m.iso_week
                    else:
                        iso_week_to_filter = w_num
            except Exception:
                iso_week_to_filter = None

        self.current_hourly_metrics = self.analytics_engine.compute_hourly_volume_distribution(
            selected_month, week_filter=iso_week_to_filter
        )
        self._render_hourly_metrics()
        insight_txt = self.analytics_engine.get_hourly_summary_insights(self.current_hourly_metrics)
        self.lbl_ana_insight.config(text=insight_txt)

    def _render_sameday_metrics(self) -> None:
        """Renders the day-by-day table of Sameday metrics in Tab 3."""
        for widget in self.ana_sameday_rows_frame.winfo_children():
            widget.destroy()

        if not self.current_sameday_summary or not self.current_sameday_summary.daily_metrics:
            empty_lbl = tk.Label(
                self.ana_sameday_rows_frame,
                text="Nenhum dado de despacho de drop-off encontrado para o mês selecionado.",
                font=("Segoe UI", 9),
                bg="#FFFFFF",
                fg="#64748B",
                pady=8,
            )
            empty_lbl.pack(anchor="w")
            self.lbl_ana_sameday_month_stat.config(text="--% (0 pts)", fg="#64748B")
            self.lbl_ana_sameday_month_detail.config(text="")
            return

        summary = self.current_sameday_summary

        if summary.overall_percentage >= 97.0:
            stat_color = "#059669"
        elif summary.overall_percentage >= 93.0:
            stat_color = "#2563EB"
        elif summary.overall_percentage >= 90.0:
            stat_color = "#D97706"
        else:
            stat_color = "#DC2626"

        self.lbl_ana_sameday_month_stat.config(
            text=f"{summary.overall_percentage:.1f}% ({summary.overall_points} Pontos - {summary.tier_label})",
            fg=stat_color,
        )
        self.lbl_ana_sameday_month_detail.config(
            text=(
                f"Expedidos no mesmo dia: {summary.total_sameday} de {summary.total_dispatched} un (Drop-off despachados no caminhão) | "
                f"Dias na meta: {summary.target_met_days_count} de {summary.eligible_days_count} dias apurados"
            )
        )

        # Table Header
        header_frame = tk.Frame(self.ana_sameday_rows_frame, bg="#0F172A", padx=6, pady=6)
        header_frame.pack(fill="x", pady=(0, 2))

        cols = [
            ("Data", 12, "w"),
            ("Dia da Semana", 14, "w"),
            ("Total Saída", 11, "center"),
            ("Mesmo Dia", 11, "center"),
            ("Dias Ant.", 10, "center"),
            ("% Sameday", 12, "center"),
            ("Pontuação Shopee", 18, "center"),
            ("Status / Observação", 24, "w"),
        ]

        for text, width, anchor in cols:
            tk.Label(
                header_frame,
                text=text,
                font=("Segoe UI", 8, "bold"),
                bg="#0F172A",
                fg="#FFFFFF",
                width=width,
                anchor=anchor,
            ).pack(side="left", padx=2)

        # Table Rows
        for idx, dm in enumerate(summary.daily_metrics):
            row_bg = "#FFFFFF" if idx % 2 == 0 else "#F8FAFC"
            row_frame = tk.Frame(self.ana_sameday_rows_frame, bg=row_bg, padx=6, pady=4)
            row_frame.pack(fill="x")

            # Date
            tk.Label(
                row_frame,
                text=dm.date_formatted,
                font=("Segoe UI", 8, "bold" if dm.is_eligible else "normal"),
                bg=row_bg,
                fg="#0F172A" if dm.is_eligible else "#94A3B8",
                width=12,
                anchor="w",
            ).pack(side="left", padx=2)

            # Weekday
            tk.Label(
                row_frame,
                text=dm.weekday_name,
                font=("Segoe UI", 8),
                bg=row_bg,
                fg="#475569" if dm.is_eligible else "#94A3B8",
                width=14,
                anchor="w",
            ).pack(side="left", padx=2)

            # Total dispatched
            tk.Label(
                row_frame,
                text=str(dm.total_dispatched),
                font=("Segoe UI", 8, "bold"),
                bg=row_bg,
                fg="#0F172A",
                width=11,
                anchor="center",
            ).pack(side="left", padx=2)

            # Sameday count
            tk.Label(
                row_frame,
                text=str(dm.sameday_count),
                font=("Segoe UI", 8),
                bg=row_bg,
                fg="#059669" if dm.sameday_count > 0 else "#64748B",
                width=11,
                anchor="center",
            ).pack(side="left", padx=2)

            # Prior days count
            tk.Label(
                row_frame,
                text=str(dm.prior_days_count),
                font=("Segoe UI", 8),
                bg=row_bg,
                fg="#DC2626" if dm.prior_days_count > 0 else "#64748B",
                width=10,
                anchor="center",
            ).pack(side="left", padx=2)

            # Percentage
            pct_text = f"{dm.sameday_percentage:.1f}%"
            tk.Label(
                row_frame,
                text=pct_text,
                font=("Segoe UI", 8, "bold"),
                bg=row_bg,
                fg=stat_color if dm.is_eligible else "#94A3B8",
                width=12,
                anchor="center",
            ).pack(side="left", padx=2)

            # Points badge
            if not dm.is_eligible:
                p_text = "0 pts (Não pontua)"
                p_bg = "#F1F5F9"
                p_fg = "#64748B"
            elif dm.points == 16:
                p_text = "16 pts (Máxima)"
                p_bg = "#ECFDF5"
                p_fg = "#065F46"
            elif dm.points == 12:
                p_text = "12 pts (Alta)"
                p_bg = "#EFF6FF"
                p_fg = "#1E40AF"
            elif dm.points == 10:
                p_text = "10 pts (Mínima)"
                p_bg = "#FFFBEB"
                p_fg = "#92400E"
            else:
                p_text = "0 pts (Abaixo)"
                p_bg = "#FEF2F2"
                p_fg = "#991B1B"

            p_badge = tk.Label(
                row_frame,
                text=p_text,
                font=("Segoe UI", 7, "bold"),
                bg=p_bg,
                fg=p_fg,
                width=18,
                relief="solid",
                bd=1,
                padx=4,
                pady=1,
            )
            p_badge.pack(side="left", padx=2)

            # Status Note
            obs_text = dm.status_note if dm.status_note else (dm.tier_label if dm.is_eligible else "")
            tk.Label(
                row_frame,
                text=obs_text,
                font=("Segoe UI", 7),
                bg=row_bg,
                fg="#64748B",
                width=24,
                anchor="w",
            ).pack(side="left", padx=2)

        # Bind scrollwheel
        self.tab_analytics_container.bind_mousewheel(self.ana_sameday_rows_frame)

    def _render_dwell_time_metrics(self) -> None:
        """Renders Dwell Time KPI cards, tier distribution, and longest-staying packages in Tab 3."""
        for widget in self.ana_dwell_tier_rows.winfo_children():
            widget.destroy()
        for widget in self.ana_dwell_longest_rows.winfo_children():
            widget.destroy()

        if not self.current_dwell_summary or not self.current_dwell_summary.all_metrics:
            self.dwell_card_drop_avg.lbl_value.config(text="--:--")
            self.dwell_card_coll_avg.lbl_value.config(text="--:--")
            self.dwell_card_min.lbl_value.config(text="--")
            self.dwell_card_max.lbl_value.config(text="--")
            empty_lbl = tk.Label(
                self.ana_dwell_tier_rows,
                text="Nenhum dado de permanência disponível para o mês selecionado.",
                font=("Segoe UI", 9),
                bg="#FFFFFF",
                fg="#64748B",
                pady=6,
            )
            empty_lbl.pack(anchor="w")
            return

        dw = self.current_dwell_summary

        # Update 4 KPI Cards
        self.dwell_card_drop_avg.lbl_value.config(text=dw.avg_dropoff_formatted)
        self.dwell_card_drop_avg.lbl_sub.config(text=f"Média: {dw.avg_dropoff_hours:.1f}h em estoque até o caminhão")

        self.dwell_card_coll_avg.lbl_value.config(text=dw.avg_collection_formatted)
        self.dwell_card_coll_avg.lbl_sub.config(text=f"Média: {dw.avg_collection_days:.1f} dias até retirada pelo cliente")

        self.dwell_card_min.lbl_value.config(text=dw.min_dwell_formatted)
        self.dwell_card_min.lbl_sub.config(text="Saída / despacho mais rápido")

        self.dwell_card_max.lbl_value.config(text=dw.max_dwell_formatted)
        self.dwell_card_max.lbl_sub.config(text=f"{dw.pending_packages} pacotes ainda na agência")

        # 1. Render Tier Breakdown Table
        tier_header = tk.Frame(self.ana_dwell_tier_rows, bg="#F1F5F9", padx=6, pady=4)
        tier_header.pack(fill="x", pady=(0, 2))

        tk.Label(tier_header, text="Faixa de Tempo de Permanência", font=("Segoe UI", 8, "bold"), bg="#F1F5F9", fg="#334155", width=26, anchor="w").pack(side="left")
        tk.Label(tier_header, text="Pacotes", font=("Segoe UI", 8, "bold"), bg="#F1F5F9", fg="#334155", width=12, anchor="center").pack(side="left")
        tk.Label(tier_header, text="Participação (%)", font=("Segoe UI", 8, "bold"), bg="#F1F5F9", fg="#334155", width=16, anchor="center").pack(side="left")
        tk.Label(tier_header, text="Diagnóstico Operacional", font=("Segoe UI", 8, "bold"), bg="#F1F5F9", fg="#334155", width=34, anchor="w").pack(side="left")

        tier_diagnostics = {
            "Até 4 horas": "⚡ Vazão rápida (Despacho no mesmo turno)",
            "4h a 12 horas": "📦 Despacho regular no mesmo dia",
            "12h a 24 horas": "🌙 Pernoite / Despacho no dia seguinte",
            "1 a 3 dias": "⏳ Permanência moderada no ponto",
            "3 a 7 dias": "🛍️ Retirada aguardando comprador",
            "Mais de 7 dias (Crítico)": "⚠️ Atenção: Prazo estendido / Risco de devolução",
        }

        for tier_name, count in dw.tier_counts.items():
            pct = dw.tier_percentages.get(tier_name, 0.0)
            diag = tier_diagnostics.get(tier_name, "Fluxo regular")

            row_f = tk.Frame(self.ana_dwell_tier_rows, bg="#FFFFFF", padx=6, pady=3)
            row_f.pack(fill="x")

            row_color = "#991B1B" if "Crítico" in tier_name and count > 0 else ("#065F46" if "Até 4" in tier_name and count > 0 else "#0F172A")
            bg_color = "#FEE2E2" if "Crítico" in tier_name and count > 0 else ("#ECFDF5" if "Até 4" in tier_name and count > 0 else "#FFFFFF")

            tk.Label(row_f, text=tier_name, font=("Segoe UI", 8, "bold"), bg=bg_color, fg=row_color, width=26, anchor="w").pack(side="left")
            tk.Label(row_f, text=f"{count} un", font=("Segoe UI", 8), bg=bg_color, fg="#0F172A", width=12, anchor="center").pack(side="left")
            tk.Label(row_f, text=f"{pct:.1f}%", font=("Segoe UI", 8, "bold"), bg=bg_color, fg=row_color, width=16, anchor="center").pack(side="left")
            tk.Label(row_f, text=diag, font=("Segoe UI", 8), bg=bg_color, fg="#475569", width=34, anchor="w").pack(side="left")

        # 2. Render Top 10 Longest Dwelling Packages Table
        top_header = tk.Frame(self.ana_dwell_longest_rows, bg="#F1F5F9", padx=6, pady=4)
        top_header.pack(fill="x", pady=(4, 2))

        tk.Label(top_header, text="Código de Rastreio", font=("Segoe UI", 8, "bold"), bg="#F1F5F9", fg="#334155", width=22, anchor="w").pack(side="left")
        tk.Label(top_header, text="Tipo de Pacote", font=("Segoe UI", 8, "bold"), bg="#F1F5F9", fg="#334155", width=20, anchor="w").pack(side="left")
        tk.Label(top_header, text="Entrada", font=("Segoe UI", 8, "bold"), bg="#F1F5F9", fg="#334155", width=16, anchor="center").pack(side="left")
        tk.Label(top_header, text="Saída", font=("Segoe UI", 8, "bold"), bg="#F1F5F9", fg="#334155", width=16, anchor="center").pack(side="left")
        tk.Label(top_header, text="Tempo no Ponto", font=("Segoe UI", 8, "bold"), bg="#F1F5F9", fg="#334155", width=18, anchor="center").pack(side="left")
        tk.Label(top_header, text="Status", font=("Segoe UI", 8, "bold"), bg="#F1F5F9", fg="#334155", width=20, anchor="center").pack(side="left")

        for idx, pkg in enumerate(dw.longest_packages[:10]):
            r_bg = "#FFFFFF" if idx % 2 == 0 else "#F8FAFC"
            if pkg.is_pending:
                r_bg = "#FFFBEB"
            elif pkg.dwell_hours > 168.0:
                r_bg = "#FEF2F2"

            p_row = tk.Frame(self.ana_dwell_longest_rows, bg=r_bg, padx=6, pady=2)
            p_row.pack(fill="x")

            in_txt = pkg.inbound_time.strftime("%d/%m %H:%M") if pkg.inbound_time else "--"
            out_txt = pkg.outbound_time.strftime("%d/%m %H:%M") if pkg.outbound_time else "Ainda no Ponto"
            status_txt = "⏳ Na Agência" if pkg.is_pending else "✓ Concluído"
            status_fg = "#B45309" if pkg.is_pending else "#059669"

            tk.Label(p_row, text=pkg.tracking_code, font=("Segoe UI", 8, "bold"), bg=r_bg, fg="#0F172A", width=22, anchor="w").pack(side="left")
            tk.Label(p_row, text=pkg.package_type, font=("Segoe UI", 8), bg=r_bg, fg="#475569", width=20, anchor="w").pack(side="left")
            tk.Label(p_row, text=in_txt, font=("Segoe UI", 8), bg=r_bg, fg="#475569", width=16, anchor="center").pack(side="left")
            tk.Label(p_row, text=out_txt, font=("Segoe UI", 8), bg=r_bg, fg="#475569", width=16, anchor="center").pack(side="left")
            tk.Label(p_row, text=pkg.dwell_formatted, font=("Segoe UI", 8, "bold"), bg=r_bg, fg="#2563EB", width=18, anchor="center").pack(side="left")
            tk.Label(p_row, text=status_txt, font=("Segoe UI", 8, "bold"), bg=r_bg, fg=status_fg, width=20, anchor="center").pack(side="left")

        self.tab_analytics_container.bind_mousewheel(self.ana_dwell_card)

    def _refresh_analytics_dropdowns(self) -> None:
        """Refreshes available months and loads initial analytics metrics."""
        all_months = self.monthly_engine.get_available_months()
        if not all_months:
            all_months = [self.current_month_str]

        self.ana_month_combo["values"] = all_months
        if self.current_month_str in all_months:
            self.ana_month_combo.set(self.current_month_str)
        else:
            self.ana_month_combo.current(0)

        self._load_analytics_data()

    def _load_analytics_data(self) -> None:
        """Computes weekly lead times, sets up comparison dropdowns and hourly distribution."""
        selected_month = self.ana_month_combo.get().strip() or self.current_month_str

        # 1. Weekly metrics
        self.current_weekly_metrics = self.analytics_engine.compute_weekly_lead_time_metrics(selected_month)
        self._render_weekly_metrics()

        # 2. Populate comparison combo boxes
        week_options = [
            f"Semana {m.week_number} ({m.date_range_str}) - Lead: {m.average_formatted}"
            for m in self.current_weekly_metrics
        ]
        self.ana_combo_week_a["values"] = week_options
        self.ana_combo_week_b["values"] = week_options

        if len(week_options) >= 2:
            self.ana_combo_week_a.current(0)
            self.ana_combo_week_b.current(1)
            self._handle_compare_weeks()
        elif len(week_options) == 1:
            self.ana_combo_week_a.current(0)
            self.ana_combo_week_b.set("")
            self.lbl_ana_comp_delta.config(
                text="Apenas 1 semana disponível no mês. Adicione mais dados para comparar.",
                fg="#475569",
            )
            self.lbl_ana_comp_summary.config(text="")
        else:
            self.ana_combo_week_a.set("")
            self.ana_combo_week_b.set("")
            self.lbl_ana_comp_delta.config(text="Nenhuma semana disponível para comparação.", fg="#475569")
            self.lbl_ana_comp_summary.config(text="")

        # 3. Populate hourly week filter
        filter_options = ["Todas as Semanas do Mês"] + [
            f"Semana {m.week_number} ({m.date_range_str})" for m in self.current_weekly_metrics
        ]
        self.ana_hourly_week_filter["values"] = filter_options
        self.ana_hourly_week_filter.current(0)

        # 4. Hourly metrics & insights
        self.current_hourly_metrics = self.analytics_engine.compute_hourly_volume_distribution(selected_month)
        self._render_hourly_metrics()
        insight_txt = self.analytics_engine.get_hourly_summary_insights(self.current_hourly_metrics)
        self.lbl_ana_insight.config(text=insight_txt)

        # 5. Sameday scorecard & audit
        self.current_sameday_summary = self.analytics_engine.compute_sameday_summary(selected_month)
        self._render_sameday_metrics()

        # 6. Dwell Time metrics & audit
        self.current_dwell_summary = self.analytics_engine.compute_dwell_time_summary(selected_month)
        self._render_dwell_time_metrics()

    def _handle_compare_weeks(self) -> None:
        """Compares two selected weeks and displays the delta variance and tactical summary."""
        val_a = self.ana_combo_week_a.get().strip()
        val_b = self.ana_combo_week_b.get().strip()

        if not val_a or not val_b:
            messagebox.showinfo("Aviso", "Por favor, selecione duas semanas para comparar.")
            return

        def extract_week_num(val_str: str) -> Optional[int]:
            try:
                parts = val_str.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    return int(parts[1])
            except Exception:
                pass
            return None

        w_a_num = extract_week_num(val_a)
        w_b_num = extract_week_num(val_b)

        metric_a = next((m for m in self.current_weekly_metrics if m.week_number == w_a_num), None)
        metric_b = next((m for m in self.current_weekly_metrics if m.week_number == w_b_num), None)

        if not metric_a or not metric_b:
            messagebox.showwarning("Atenção", "Não foi possível localizar os dados das semanas selecionadas.")
            return

        comp = self.analytics_engine.compare_weeks(metric_a, metric_b)

        if comp.is_improvement:
            self.lbl_ana_comp_delta.config(
                text=f"✅ MELHORIA: Redução de {abs(comp.delta_minutes):.1f} min ({comp.percent_change:+.1f}%) no Lead Time útil!",
                fg="#059669",
            )
        else:
            self.lbl_ana_comp_delta.config(
                text=f"⚠️ AUMENTO: Acréscimo de {abs(comp.delta_minutes):.1f} min ({comp.percent_change:+.1f}%) no Lead Time útil.",
                fg="#DC2626",
            )

        self.lbl_ana_comp_summary.config(text=comp.summary_text)

    def _handle_export_analytics_excel(self) -> None:
        """Exports the weekly lead time, hourly distribution, and Sameday daily audit into a styled 3-sheet Excel report."""
        selected_month = self.ana_month_combo.get().strip() or self.current_month_str

        if not self.current_weekly_metrics and not self.current_hourly_metrics and not self.current_sameday_summary and not self.current_dwell_summary:
            messagebox.showwarning("Aviso", "Nenhum dado analítico disponível para exportar no mês selecionado.")
            return

        try:
            out_file = self.exporter.export_analytics_report(
                selected_month,
                self.current_weekly_metrics,
                self.current_hourly_metrics,
                sameday_summary=self.current_sameday_summary,
                dwell_summary=self.current_dwell_summary,
            )
        except Exception as exc:
            messagebox.showerror("Erro ao Exportar", f"Não foi possível exportar a planilha analítica:\n{exc}")
            return

        messagebox.showinfo(
            "Exportação Concluída",
            f"Relatório Analítico de Lead Time Semanal, Curva Horária, Sameday e Tempo de Permanência exportado com sucesso!\n\nArquivo:\n{out_file}",
        )
        self._safe_open_exported_file(out_file, title="Relatório Analítico")

    def _handle_export_audit_excel(self) -> None:
        """Exports the order-by-order audit spreadsheet with active formulas demonstrating inbound/outbound lead time."""
        from services.audit_exporter import LeadTimeAuditExporter
        selected_month = self.ana_month_combo.get().strip() or None
        exporter = LeadTimeAuditExporter(repository=self.repo, output_dir=DEFAULT_OUTPUT_DIR)
        try:
            out_file = exporter.export_audit_spreadsheet(reference_month=selected_month)
        except Exception as exc:
            messagebox.showerror("Erro ao Exportar", f"Não foi possível gerar a planilha de auditoria:\n{exc}")
            return

        month_label = selected_month if selected_month else "Consolidado Geral"
        messagebox.showinfo(
            "Auditoria Gerada com Sucesso",
            f"Planilha de Auditoria de Entradas e Saídas ({month_label}) gerada com êxito!\n\n"
            f"Arquivo:\n{out_file}\n\n"
            "As células de Permanência Bruta, Sameday e Médias contêm Fórmulas Nativas do Excel para comprovação junto à Shopee.",
        )
        self._safe_open_exported_file(out_file, title="Planilha de Auditoria de Lead Time")

    # =========================================================================
    # HELPERS & UI COMPONENTS
    # =========================================================================
    def _create_modern_kpi_card(
        self,
        parent: tk.Widget,
        title: str,
        value: str,
        subtitle: str,
        val_color: str = "#0F172A",
        accent_color: str = "#CBD5E1",
    ) -> tk.Frame:
        """Helper to create standardized, responsive modern KPI card."""
        card = tk.Frame(parent, bg="#FFFFFF", bd=1, relief="solid")

        top_accent = tk.Frame(card, bg=accent_color, height=3)
        top_accent.pack(fill="x", side="top")

        content = tk.Frame(card, bg="#FFFFFF", padx=12, pady=10)
        content.pack(fill="both", expand=True)

        lbl_title = tk.Label(content, text=title, font=("Segoe UI", 8, "bold"), bg="#FFFFFF", fg="#64748B")
        lbl_title.pack(anchor="w")

        lbl_value = tk.Label(content, text=value, font=("Segoe UI", 16, "bold"), bg="#FFFFFF", fg=val_color)
        lbl_value.pack(anchor="w", pady=(4, 2))

        lbl_sub = tk.Label(
            content,
            text=subtitle,
            font=("Segoe UI", 8),
            bg="#FFFFFF",
            fg="#94A3B8",
            wraplength=260,
            justify="left",
        )
        lbl_sub.pack(anchor="w")

        card.lbl_value = lbl_value
        card.lbl_sub = lbl_sub
        return card

    def _build_status_bar(self) -> None:
        """Builds bottom bar with quick open buttons and status text."""
        bar = tk.Frame(self, bg="#E2E8F0", height=42)
        bar.pack(fill="x", side="bottom")

        self.status_label = tk.Label(
            bar,
            textvariable=self.status_var,
            font=("Segoe UI", 9),
            bg="#E2E8F0",
            fg="#334155",
            anchor="w",
        )
        self.status_label.pack(side="left", fill="x", expand=True, padx=14, pady=8)

        self.btn_open_dropoff = tk.Button(
            bar,
            text="Abrir Drop-off no Excel",
            font=("Segoe UI", 8, "bold"),
            bg="#10B981",
            fg="#FFFFFF",
            relief="flat",
            state="disabled",
            cursor="hand2",
            padx=10,
            command=lambda: self._open_file(self.last_dropoff_file),
        )
        self.btn_open_dropoff.pack(side="right", padx=(2, 10), pady=6)

        self.btn_open_reports_folder = tk.Button(
            bar,
            text="📂 Pasta de Relatórios",
            font=("Segoe UI", 8, "bold"),
            bg="#0F172A",
            fg="#FFFFFF",
            relief="flat",
            cursor="hand2",
            padx=10,
            command=self._handle_open_output_folder,
        )
        self.btn_open_reports_folder.pack(side="right", padx=2, pady=6)

        self.btn_open_collection = tk.Button(
            bar,
            text="Abrir Retiradas",
            font=("Segoe UI", 8, "bold"),
            bg="#8B5CF6",
            fg="#FFFFFF",
            relief="flat",
            state="disabled",
            cursor="hand2",
            padx=10,
            command=lambda: self._open_file(self.last_collection_file),
        )
        self.btn_open_collection.pack(side="right", padx=2, pady=6)

    def _load_current_month_data(self) -> None:
        """Loads and updates Tab 1 with current month data from SQLite."""
        lead_s, rev_s, d_df, c_df = self.monthly_engine.compute_month_summary(self.current_month_str)

        self.cur_card_total_rev.lbl_value.config(text=f"R$ {rev_s.total_revenue:.2f}")
        self.cur_card_total_rev.lbl_sub.config(text=f"Ticket Médio: R$ {rev_s.average_ticket:.2f} / un")

        self.cur_card_returns.lbl_value.config(text=f"{rev_s.return_count} un")
        self.cur_card_returns.lbl_sub.config(text=f"R$ {rev_s.return_revenue:.2f} faturados")

        self.cur_card_pooled_postagem.lbl_value.config(text=f"{rev_s.pooled_postagem_count} un")
        self.cur_card_pooled_postagem.lbl_sub.config(
            text=f"{rev_s.standard_drop_count} post. + {rev_s.collection_count} ret. (Faixa 1: R$ 0,70)"
        )

        self.cur_card_volume_moved.lbl_value.config(
            text=f"{rev_s.total_dispatched_count} un faturáveis"
        )
        self.cur_card_volume_moved.lbl_sub.config(
            text=f"Saíram: {rev_s.dispatched_drop_count} post. + {rev_s.collected_count} ret. | Recebidos: {rev_s.inbound_total_count} un | {rev_s.total_pending_count} no ponto"
        )

        if lead_s and lead_s.dispatched_packages > 0:
            avg_drop = LeadTimeCalculator.format_timedelta(lead_s.average_business_time)
            med_drop = LeadTimeCalculator.format_timedelta(lead_s.median_business_time)
            min_drop = LeadTimeCalculator.format_timedelta(lead_s.min_business_time)
            max_drop = LeadTimeCalculator.format_timedelta(lead_s.max_business_time)

            self.cur_lbl_lead_value.config(text=avg_drop)
            self.cur_lbl_lead_details.config(
                text=f"Média em minutos: {lead_s.average_business_minutes:.1f} min ({lead_s.dispatched_packages} pacotes despachados no mês)"
            )
            self.cur_lbl_ops_footer.config(
                text=f"Menor tempo: {min_drop}  |  Maior tempo: {max_drop}  |  Mediana: {med_drop}  |  Pendentes na Agência: {lead_s.pending_packages}"
            )
        else:
            self.cur_lbl_lead_value.config(text="--:--:--")
            self.cur_lbl_lead_details.config(text="Nenhum pacote despachado no mês atual ainda.")

        # Sameday fulfillment metrics (Regra Oficial Shopee SPX)
        cur_sameday = self.analytics_engine.compute_sameday_summary(self.current_month_str)
        if cur_sameday.total_dispatched > 0:
            self.cur_lbl_sameday_value.config(text=f"{cur_sameday.overall_percentage:.1f}%")
            self.cur_lbl_sameday_points_badge.config(
                text=f"{cur_sameday.overall_points} Pontos ({cur_sameday.tier_label})"
            )
            if cur_sameday.overall_percentage >= 97.0:
                b_bg, b_fg, v_fg = "#ECFDF5", "#065F46", "#059669"
            elif cur_sameday.overall_percentage >= 93.0:
                b_bg, b_fg, v_fg = "#EFF6FF", "#1E40AF", "#2563EB"
            elif cur_sameday.overall_percentage >= 90.0:
                b_bg, b_fg, v_fg = "#FFFBEB", "#92400E", "#D97706"
            else:
                b_bg, b_fg, v_fg = "#FEF2F2", "#991B1B", "#DC2626"

            self.cur_lbl_sameday_points_badge.config(bg=b_bg, fg=b_fg)
            self.cur_lbl_sameday_value.config(fg=v_fg)
            self.cur_lbl_sameday_tier_desc.config(
                text=f"Meta: {cur_sameday.tier_label} | {cur_sameday.target_met_days_count} de {cur_sameday.eligible_days_count} dias atingiram meta",
                fg=b_fg,
            )
            self.cur_lbl_sameday_details.config(
                text=(
                    f"Taxa acumulada: {cur_sameday.total_sameday} pacotes no mesmo dia de "
                    f"{cur_sameday.total_dispatched} despachados no caminhão (Postagens e Devoluções). Retiradas de compradores não contam."
                )
            )
        else:
            self.cur_lbl_sameday_value.config(text="--%", fg="#94A3B8")
            self.cur_lbl_sameday_points_badge.config(text="-- pontos", bg="#F1F5F9", fg="#64748B")
            self.cur_lbl_sameday_tier_desc.config(text="Nenhum pacote despachado em dias elegíveis neste mês.", fg="#64748B")
            self.cur_lbl_sameday_details.config(text="A apuração é calculada sobre os pacotes expedidos em dias úteis (Seg-Sáb).")

    def _refresh_history_months_dropdown(self) -> None:
        """Populates the history combobox with past months from SQLite."""
        all_months = self.monthly_engine.get_available_months()
        past_months = [m for m in all_months if m != self.current_month_str]
        self.hist_month_combo["values"] = past_months if past_months else all_months
        if past_months:
            self.hist_month_combo.current(0)
            self._handle_load_past_month()
        elif all_months:
            self.hist_month_combo.current(0)

    def _handle_load_past_month(self) -> None:
        """Loads and displays metrics for the selected historical month."""
        selected_month = self.hist_month_combo.get().strip()
        if not selected_month:
            return

        lead_s, rev_s, d_df, c_df = self.monthly_engine.compute_month_summary(selected_month)

        self.hist_card_total_rev.lbl_value.config(text=f"R$ {rev_s.total_revenue:.2f}")
        self.hist_card_total_rev.lbl_sub.config(text=f"Ticket Médio: R$ {rev_s.average_ticket:.2f} / un")

        self.hist_card_returns.lbl_value.config(text=f"{rev_s.return_count} un")
        self.hist_card_returns.lbl_sub.config(text=f"R$ {rev_s.return_revenue:.2f} faturados")

        self.hist_card_pooled_postagem.lbl_value.config(text=f"{rev_s.pooled_postagem_count} un")
        self.hist_card_pooled_postagem.lbl_sub.config(
            text=f"{rev_s.standard_drop_count} post. + {rev_s.collection_count} retiradas"
        )

        self.hist_card_volume_moved.lbl_value.config(
            text=f"{rev_s.total_dispatched_count} un faturáveis"
        )
        self.hist_card_volume_moved.lbl_sub.config(
            text=f"Saíram: {rev_s.dispatched_drop_count} post. + {rev_s.collected_count} ret. | Recebidos: {rev_s.inbound_total_count} un | {rev_s.total_pending_count} no ponto"
        )

        tier_str = (
            f"• Mês {selected_month}: {rev_s.total_packages_moved} pacotes no total ({rev_s.standard_drop_count} postagens + {rev_s.collection_count} retiradas + {rev_s.return_count} devoluções)\n"
            f"  - Faixa 1 (1 a 500 un a R$ 0,70): {rev_s.tier1_count} un -> R$ {rev_s.tier1_revenue:.2f}\n"
        )
        if rev_s.tier2_count > 0:
            tier_str += f"  - Faixa 2 (501 a 1000 un a R$ 0,60): {rev_s.tier2_count} un -> R$ {rev_s.tier2_revenue:.2f}\n"
        if rev_s.tier3_count > 0:
            tier_str += f"  - Faixa 3 (1001 a 1500 un a R$ 0,50): {rev_s.tier3_count} un -> R$ {rev_s.tier3_revenue:.2f}\n"
        tier_str += f"  - Faturamento Total Fechado: R$ {rev_s.total_revenue:.2f}"
        self.lbl_hist_tiers_detail.config(text=tier_str)

        if lead_s and lead_s.dispatched_packages > 0:
            avg_drop = LeadTimeCalculator.format_timedelta(lead_s.average_business_time)
            med_drop = LeadTimeCalculator.format_timedelta(lead_s.median_business_time)
            self.hist_lbl_lead_value.config(text=avg_drop)
            self.hist_lbl_lead_details.config(
                text=f"Média: {lead_s.average_business_minutes:.1f} min | Mediana: {med_drop} | {lead_s.dispatched_packages} pacotes despachados no mês"
            )
        else:
            self.hist_lbl_lead_value.config(text="--:--:--")
            self.hist_lbl_lead_details.config(text="Sem pacotes de drop-off despachados neste mês.")

        # Historical Sameday fulfillment metrics (Regra Oficial Shopee SPX)
        hist_sameday = self.analytics_engine.compute_sameday_summary(selected_month)
        if hist_sameday.total_dispatched > 0:
            self.hist_lbl_sameday_value.config(text=f"{hist_sameday.overall_percentage:.1f}%")
            self.hist_lbl_sameday_points_badge.config(
                text=f"{hist_sameday.overall_points} Pontos ({hist_sameday.tier_label})"
            )
            if hist_sameday.overall_percentage >= 97.0:
                hb_bg, hb_fg, hv_fg = "#ECFDF5", "#065F46", "#059669"
            elif hist_sameday.overall_percentage >= 93.0:
                hb_bg, hb_fg, hv_fg = "#EFF6FF", "#1E40AF", "#2563EB"
            elif hist_sameday.overall_percentage >= 90.0:
                hb_bg, hb_fg, hv_fg = "#FFFBEB", "#92400E", "#D97706"
            else:
                hb_bg, hb_fg, hv_fg = "#FEF2F2", "#991B1B", "#DC2626"

            self.hist_lbl_sameday_points_badge.config(bg=hb_bg, fg=hb_fg)
            self.hist_lbl_sameday_value.config(fg=hv_fg)
            self.hist_lbl_sameday_tier_desc.config(
                text=f"Meta: {hist_sameday.tier_label} | {hist_sameday.target_met_days_count} de {hist_sameday.eligible_days_count} dias atingiram meta",
                fg=hb_fg,
            )
            self.hist_lbl_sameday_details.config(
                text=(
                    f"Taxa acumulada: {hist_sameday.total_sameday} pacotes no mesmo dia de "
                    f"{hist_sameday.total_dispatched} despachados no caminhão (Postagens e Devoluções). Retiradas de compradores não contam."
                )
            )
        else:
            self.hist_lbl_sameday_value.config(text="--%", fg="#94A3B8")
            self.hist_lbl_sameday_points_badge.config(text="-- pontos", bg="#F1F5F9", fg="#64748B")
            self.hist_lbl_sameday_tier_desc.config(text="Sem dados de despacho em dias elegíveis no mês.", fg="#64748B")
            self.hist_lbl_sameday_details.config(text="A apuração é calculada sobre os pacotes expedidos em dias úteis (Seg-Sáb).")

    def _handle_export_history_month_excel(self) -> None:
        """Exports the selected past month to an Excel workbook."""
        selected_month = self.hist_month_combo.get().strip()
        if not selected_month:
            messagebox.showinfo("Aviso", "Selecione um mês para exportar.")
            return

        lead_s, rev_s, d_df, c_df = self.monthly_engine.compute_month_summary(selected_month)

        avg_b = LeadTimeCalculator.format_timedelta(lead_s.average_business_time) if lead_s else "--"
        med_b = LeadTimeCalculator.format_timedelta(lead_s.median_business_time) if lead_s else "--"
        min_b = LeadTimeCalculator.format_timedelta(lead_s.min_business_time) if lead_s else "--"
        max_b = LeadTimeCalculator.format_timedelta(lead_s.max_business_time) if lead_s else "--"

        ops_dict = lead_s.to_metrics_dictionary(avg_b, med_b, min_b, max_b, "--") if lead_s else {}
        fin_dict = rev_s.to_metrics_dictionary()

        # Compute Sameday summary for the month to audit Shopee scorecard points
        sameday_summary = None
        try:
            sameday_summary = self.analytics_engine.compute_sameday_summary(selected_month)
        except Exception:
            pass

        # Compute Dwell Time summary for the month
        dwell_summary = None
        try:
            dwell_summary = self.analytics_engine.compute_dwell_time_summary(selected_month)
        except Exception:
            pass

        try:
            out_file = self.exporter.export_monthly_report(
                selected_month,
                ops_dict,
                fin_dict,
                d_df,
                c_df,
                sameday_summary=sameday_summary,
                dwell_summary=dwell_summary,
            )
        except Exception as e:
            messagebox.showerror("Erro ao Exportar", f"Falha ao gerar o arquivo Excel do mês {selected_month}:\n{e}")
            return

        messagebox.showinfo(
            "Exportação Concluída",
            f"Relatório consolidado do mês {selected_month} exportado com sucesso!\n\nArquivo:\n{out_file}",
        )
        self._safe_open_exported_file(out_file, title=f"Relatório Mensal ({selected_month})")

    def _handle_browse_dropoff(self) -> None:
        selected = filedialog.askopenfilename(
            title="Selecione o arquivo de Drop-off (Postagens e Devoluções)",
            initialdir=str(DEFAULT_WATCH_DIR if DEFAULT_WATCH_DIR.exists() else Path.home()),
            filetypes=[("Arquivos Excel/CSV", "*.xlsx *.csv *.xls"), ("Todos os Arquivos", "*.*")],
        )
        if selected:
            self.dropoff_path_var.set(selected)

    def _handle_browse_collection(self) -> None:
        selected = filedialog.askopenfilename(
            title="Selecione o arquivo de Retiradas (Collection)",
            initialdir=str(DEFAULT_WATCH_DIR if DEFAULT_WATCH_DIR.exists() else Path.home()),
            filetypes=[("Arquivos CSV/Excel", "*.csv *.xlsx *.xls"), ("Todos os Arquivos", "*.*")],
        )
        if selected:
            self.collection_path_var.set(selected)

    def _handle_auto_find_both_files(self) -> None:
        drop = get_latest_dropoff_file()
        coll = get_latest_collection_file()

        if drop:
            self.dropoff_path_var.set(str(drop))
        if coll:
            self.collection_path_var.set(str(coll))

        if drop and coll:
            self.status_var.set(f"Localizados: {drop.name} e {coll.name}")
        elif drop:
            self.status_var.set(f"Localizado Drop-off: {drop.name}")
        elif coll:
            self.status_var.set(f"Localizado Retiradas: {coll.name}")
        else:
            messagebox.showinfo("Aviso", "Nenhum arquivo recente da Shopee encontrado em Downloads.")

    def _start_login_browser_thread(self) -> None:
        self.status_var.set("Abrindo navegador para login no portal Shopee SPX...")
        thread = threading.Thread(target=self._run_login_browser, daemon=True)
        thread.start()

    def _run_login_browser(self) -> None:
        try:
            success = self.syncer.open_browser_for_login(lambda msg: self.status_var.set(msg))
            self.after(0, self._update_session_indicator, success)
        except Exception as e:
            if "Target" in str(e) or "closed" in str(e) or "Context" in str(e):
                self.after(0, self._update_session_indicator, self.syncer.has_shopee_session())
            else:
                self.after(0, self._show_error, f"Erro ao abrir navegador: {e}")

    def _update_session_indicator(self, success: bool) -> None:
        is_conn = success or self.syncer.has_shopee_session()
        if is_conn:
            self.lbl_session_status.config(
                text="🟢 Shopee SPX: Conectado ✅",
                bg="#ECFDF5",
                fg="#065F46",
            )
            self.status_var.set("Sessão da Shopee conectada! Você pode usar a Sincronização Automática.")
            messagebox.showinfo("Sucesso", "Conta conectada com sucesso! O robô agora pode baixar os relatórios.")
        else:
            self.lbl_session_status.config(
                text="🟡 Shopee SPX: Sessão Pendente ⚠️",
                bg="#FFFBEB",
                fg="#92400E",
            )
            self.status_var.set("Janela de login fechada.")

    def _start_portal_sync_thread(self) -> None:
        self.status_var.set("Iniciando download automático no portal Shopee SPX...")
        thread = threading.Thread(target=self._run_portal_sync, daemon=True)
        thread.start()

    def _run_portal_sync(self) -> None:
        try:
            drop_file, coll_file = self.syncer.sync_both_reports(
                headless=False, on_status=lambda msg: self.status_var.set(msg)
            )

            if drop_file:
                self.dropoff_path_var.set(str(drop_file))
            if coll_file:
                self.collection_path_var.set(str(coll_file))

            if drop_file or coll_file:
                self.status_var.set("Download concluído! Processando dados e salvando no SQLite...")
                self._execute_pipeline(str(drop_file) if drop_file else "", str(coll_file) if coll_file else "")
            else:
                self.status_var.set("Nenhum relatório foi baixado. Verifique a sessão do portal.")
        except PermissionError as p_err:
            self.after(0, self._show_error, str(p_err))
        except Exception as exc:
            self.after(0, self._show_error, f"Erro na sincronização: {exc}")

    def _start_processing_thread(self) -> None:
        drop_str = self.dropoff_path_var.get().strip()
        coll_str = self.collection_path_var.get().strip()

        # Check if there is a more recent file in Downloads
        latest_drop = get_latest_dropoff_file()
        latest_coll = get_latest_collection_file()

        if latest_drop and (not drop_str or not Path(drop_str).exists()):
            drop_str = str(latest_drop)
            self.dropoff_path_var.set(drop_str)
        elif latest_drop and Path(drop_str).exists() and latest_drop.stat().st_mtime > Path(drop_str).stat().st_mtime:
            drop_str = str(latest_drop)
            self.dropoff_path_var.set(drop_str)

        if latest_coll and (not coll_str or not Path(coll_str).exists()):
            coll_str = str(latest_coll)
            self.collection_path_var.set(coll_str)
        elif latest_coll and Path(coll_str).exists() and latest_coll.stat().st_mtime > Path(coll_str).stat().st_mtime:
            coll_str = str(latest_coll)
            self.collection_path_var.set(coll_str)

        if not drop_str and not coll_str:
            messagebox.showwarning("Atenção", "Por favor, selecione ao menos um arquivo para processar.")
            return

        self.btn_calculate.config(state="disabled")
        self.status_var.set("Processando planilhas e gravando no banco SQLite... Aguarde.")

        thread = threading.Thread(target=self._execute_pipeline, args=(drop_str, coll_str), daemon=True)
        thread.start()

    def _execute_pipeline(self, drop_path_str: str, coll_path_str: str) -> None:
        try:
            lead_calc = LeadTimeCalculator()
            rev_calc = RevenueCalculator()

            drop_lead_summary: Optional[LeadTimeSummary] = None
            df_drop_raw = None
            df_coll_raw = None
            d_tag_col = "Tag"
            d_in_col = ""
            d_out_col = ""

            # 1. Load Drop-off
            p_drop = Path(drop_path_str) if drop_path_str else None
            if p_drop and p_drop.exists():
                loader_drop = ExcelLoader(p_drop)
                df_drop_raw, _, d_tag_col, d_in_col, d_out_col = loader_drop.load_data()
                df_drop_lead, drop_lead_summary = lead_calc.process_lead_times(
                    df_drop_raw, d_in_col, d_out_col, is_collection=False
                )
            else:
                df_drop_lead = None

            # 2. Load Collection with resilient fallback
            p_coll = Path(coll_path_str) if coll_path_str else None
            if p_coll and p_coll.exists():
                try:
                    loader_coll = ExcelLoader(p_coll)
                    df_coll_raw, _, _, _, _ = loader_coll.load_data()
                except Exception:
                    import pandas as pd
                    if p_coll.suffix.lower() == ".csv":
                        df_coll_raw = ExcelLoader._load_csv_safely(p_coll)
                    else:
                        df_coll_raw = pd.read_excel(p_coll)
            else:
                df_coll_raw = None

            # 3. Consolidated Revenue (Pooled together)
            enr_drop, enr_coll, rev_summary = rev_calc.process_consolidated_revenue(
                df_dropoff=df_drop_lead if df_drop_lead is not None else df_drop_raw,
                tag_col=d_tag_col,
                df_collection=df_coll_raw,
            )

            # 4. Ingest into SQLite Database
            if enr_drop is not None and p_drop:
                self.repo.upsert_dropoff_dataframe(enr_drop, p_drop.name)
            if enr_coll is not None and p_coll:
                self.repo.upsert_collection_dataframe(enr_coll, p_coll.name)

            # 5. Save/Update in-place
            if p_drop and p_drop.exists() and enr_drop is not None and drop_lead_summary is not None:
                avg_b = LeadTimeCalculator.format_timedelta(drop_lead_summary.average_business_time)
                med_b = LeadTimeCalculator.format_timedelta(drop_lead_summary.median_business_time)
                min_b = LeadTimeCalculator.format_timedelta(drop_lead_summary.min_business_time)
                max_b = LeadTimeCalculator.format_timedelta(drop_lead_summary.max_business_time)
                raw_b = LeadTimeCalculator.format_timedelta(drop_lead_summary.average_raw_24h_time)

                ops_dict = drop_lead_summary.to_metrics_dictionary(avg_b, med_b, min_b, max_b, raw_b)
                fin_dict = rev_summary.to_metrics_dictionary()

                if self.update_in_place_var.get():
                    self.last_dropoff_file = self.exporter.update_dropoff_in_place(
                        p_drop, enr_drop, ops_dict, fin_dict
                    )
                else:
                    self.last_dropoff_file = p_drop

            if p_coll and p_coll.exists() and enr_coll is not None:
                if self.update_in_place_var.get():
                    self.last_collection_file = self.exporter.update_collection_in_place(p_coll, enr_coll)
                else:
                    self.last_collection_file = p_coll

            # Detect reference months
            detected_months = set()
            import pandas as pd
            if enr_drop is not None and not enr_drop.empty and d_in_col in enr_drop.columns:
                for val in enr_drop[d_in_col].dropna().astype(str):
                    try:
                        dt = pd.to_datetime(val)
                        detected_months.add(dt.strftime("%Y-%m"))
                    except Exception:
                        pass
            sorted_months = sorted(list(detected_months), reverse=True)

            self.after(0, self._on_pipeline_completed, sorted_months)

        except PermissionError as perm_err:
            self.after(0, self._show_error, str(perm_err))
        except Exception as exc:
            self.after(0, self._show_error, f"Erro no processamento: {str(exc)}")
        finally:
            self.after(0, lambda: self.btn_calculate.config(state="normal"))

    def _on_pipeline_completed(self, processed_months: Optional[list] = None) -> None:
        """Called on main thread when processing finishes."""
        self._load_current_month_data()
        self._refresh_history_months_dropdown()
        self._refresh_analytics_dropdowns()

        target_month_str = self.current_month_str
        if processed_months:
            target_month_str = processed_months[0]
            if hasattr(self, "hist_month_combo"):
                self.hist_month_combo.set(target_month_str)
                self._handle_load_past_month()
            if hasattr(self, "ana_month_combo"):
                self.ana_month_combo.set(target_month_str)
                self._load_analytics_data()

        month_display = ", ".join(processed_months) if processed_months else self.current_month_str
        self.status_var.set(f"Processamento concluído com êxito! Dados de {month_display} atualizados.")

        if self.last_dropoff_file and self.last_dropoff_file.exists():
            self.btn_open_dropoff.config(state="normal")
        if self.last_collection_file and self.last_collection_file.exists():
            self.btn_open_collection.config(state="normal")

        messagebox.showinfo(
            "Sucesso!",
            f"Dados de {month_display} processados e integrados com êxito!\n\n"
            f"• Os pacotes foram salvos no banco SQLite com cálculo de Lead Time Útil.\n"
            f"• Os dashboards de histórico, volumetria e permanência foram atualizados.",
        )

    def _show_error(self, msg: str) -> None:
        self.status_var.set(f"Erro: {msg}")
        messagebox.showerror("Erro de Execução", msg)

    def _handle_open_schedule_settings(self) -> None:
        """Opens the visual agency business hours configuration modal dialog."""
        ScheduleSettingsDialog(self, self.repo, on_saved_callback=self._on_schedule_updated)

    def _on_schedule_updated(self) -> None:
        """Callback invoked when agency schedule hours are modified."""
        summary = ScheduleManager.format_current_summary()
        if hasattr(self, "btn_hours_settings"):
            self.btn_hours_settings.config(text=f"🕒 Horário Útil: {summary} ⚙️ Alterar")
        if hasattr(self, "cur_lbl_lead_details"):
            self.cur_lbl_lead_details.config(
                text=f"Média em minutos: -- | Horário de funcionamento: {summary}"
            )
        # Reload views with newly recalculated lead times
        self._load_current_month_data()
        if hasattr(self, "hist_month_combo") and self.hist_month_combo.get():
            self._handle_load_past_month()
        if hasattr(self, "ana_month_combo") and self.ana_month_combo.get():
            self._load_analytics_data()
        self.status_var.set(f"Horário de funcionamento atualizado: {summary}")

    @staticmethod
    def _safe_open_exported_file(target_path: Path, title: str = "Relatório") -> None:
        """
        Safely attempts to open an exported file using its default Windows application.
        If no default application is registered for .xlsx (WinError -2147221003 / SE_ERR_NOASSOC),
        falls back to opening Windows Explorer in the containing folder and informs the user.
        """
        target_path = Path(target_path).resolve()
        if not target_path.exists():
            messagebox.showwarning("Arquivo Não Encontrado", f"O arquivo '{target_path.name}' não foi localizado no disco.")
            return

        try:
            os.startfile(target_path)
        except OSError:
            # Handle Windows "No application associated" (-2147221003) or generic open failure
            opened_folder = False
            folder = target_path.parent
            try:
                os.startfile(folder)
                opened_folder = True
            except Exception:
                try:
                    subprocess.Popen(f'explorer /select,"{str(target_path)}"', shell=True)
                    opened_folder = True
                except Exception:
                    pass

            if opened_folder:
                messagebox.showinfo(
                    "Arquivo Gerado com Sucesso",
                    f"O {title} foi gerado com êxito em:\n{target_path}\n\n"
                    "O seu Windows não possui um leitor de planilhas Excel (.xlsx) associado para abrir o arquivo automaticamente.\n"
                    "A pasta de saída foi aberta com sucesso para você visualizar o arquivo gerado.",
                )
            else:
                messagebox.showinfo(
                    "Arquivo Gerado com Sucesso",
                    f"O {title} foi gerado com êxito em:\n{target_path}",
                )
        except Exception as exc:
            messagebox.showwarning("Aviso", f"O arquivo foi gerado com sucesso, mas não pôde ser aberto automaticamente:\n{exc}")

    @staticmethod
    def _handle_open_output_folder() -> None:
        """Opens the exported reports output folder in Windows Explorer."""
        try:
            folder_path = Path(DEFAULT_OUTPUT_DIR).resolve()
            folder_path.mkdir(parents=True, exist_ok=True)
            try:
                os.startfile(folder_path)
            except Exception:
                subprocess.Popen(f'explorer "{str(folder_path)}"', shell=True)
        except Exception as exc:
            messagebox.showerror("Erro ao Abrir Pasta", f"Não foi possível abrir a pasta de relatórios:\n{exc}")

    def _open_file(self, path: Optional[Path]) -> None:
        if path and path.exists():
            self._safe_open_exported_file(path, title=path.name)


def run_gui() -> None:
    app = LeadTimeApp()
    app.mainloop()


if __name__ == "__main__":
    run_gui()
