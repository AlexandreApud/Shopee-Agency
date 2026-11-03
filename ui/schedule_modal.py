"""
Schedule Settings Modal Dialog for Shopee Agency Pro.
Allows users to visually configure operating hours (weekdays, Saturdays, Sundays),
define effective dates (transitions between historical and current hours),
and trigger automatic database lead time recalculations.
"""

from datetime import datetime, date
from typing import Optional, Callable
import tkinter as tk
from tkinter import ttk, messagebox

from services.schedule_manager import ScheduleManager, ScheduleRule
from database.repository import PackageRepository


class ScheduleSettingsDialog(tk.Toplevel):
    """
    Modal window for viewing and editing agency business hours with historical rule support.
    """

    def __init__(
        self,
        parent: tk.Tk,
        repository: PackageRepository,
        on_saved_callback: Optional[Callable[[], None]] = None,
    ):
        super().__init__(parent)
        self.repository = repository
        self.on_saved_callback = on_saved_callback

        self.title("Horário de Funcionamento da Agência")
        self.geometry("560x520")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        # Center on parent window
        self._center_window(parent)

        self.configure(bg="#F8FAFC")
        self._build_ui()

    def _center_window(self, parent: tk.Tk) -> None:
        """Centers the modal window relative to its parent."""
        self.update_idletasks()
        try:
            pw = parent.winfo_width()
            ph = parent.winfo_height()
            px = parent.winfo_rootx()
            py = parent.winfo_rooty()
            w = 560
            h = 520
            x = px + max(0, (pw - w) // 2)
            y = py + max(0, (ph - h) // 2)
            self.geometry(f"{w}x{h}+{x}+{y}")
        except Exception:
            pass

    def _build_ui(self) -> None:
        """Builds modern modal UI components."""
        # Top Header Banner
        header = tk.Frame(self, bg="#0F172A", padx=20, pady=16)
        header.pack(fill="x")

        lbl_title = tk.Label(
            header,
            text="🕒 Horário de Funcionamento da Agência",
            font=("Segoe UI", 13, "bold"),
            fg="#FFFFFF",
            bg="#0F172A",
        )
        lbl_title.pack(anchor="w")

        lbl_sub = tk.Label(
            header,
            text="Configure o expediente para o cálculo de Lead Time Útil e SLA Shopee SPX.",
            font=("Segoe UI", 9),
            fg="#94A3B8",
            bg="#0F172A",
        )
        lbl_sub.pack(anchor="w", pady=(2, 0))

        content = tk.Frame(self, bg="#F8FAFC", padx=20, pady=16)
        content.pack(fill="both", expand=True)

        # Current Rule info
        current_rule = ScheduleManager.get_current_rule()

        # 1. Operating Hours Card
        hours_card = tk.LabelFrame(
            content,
            text="  Expediente de Atendimento  ",
            font=("Segoe UI", 10, "bold"),
            fg="#1E293B",
            bg="#FFFFFF",
            padx=16,
            pady=12,
            relief="solid",
            bd=1,
        )
        hours_card.pack(fill="x", pady=(0, 14))

        # Monday to Friday Row
        row_wd = tk.Frame(hours_card, bg="#FFFFFF")
        row_wd.pack(fill="x", pady=4)

        tk.Label(
            row_wd,
            text="Segunda a Sexta:",
            font=("Segoe UI", 9, "bold"),
            fg="#334155",
            bg="#FFFFFF",
            width=16,
            anchor="w",
        ).pack(side="left")

        time_options = [
            "07:00", "07:30", "08:00", "08:30", "09:00", "09:30", "10:00",
            "17:00", "17:30", "18:00", "18:30", "19:00", "19:30", "20:00", "20:30", "21:00", "22:00"
        ]

        self.cb_wd_open = ttk.Combobox(row_wd, values=time_options, width=7, font=("Segoe UI", 9))
        self.cb_wd_open.set(current_rule.weekday_open)
        self.cb_wd_open.pack(side="left", padx=4)

        tk.Label(row_wd, text="às", font=("Segoe UI", 9), fg="#64748B", bg="#FFFFFF").pack(side="left", padx=4)

        self.cb_wd_close = ttk.Combobox(row_wd, values=time_options, width=7, font=("Segoe UI", 9))
        self.cb_wd_close.set(current_rule.weekday_close)
        self.cb_wd_close.pack(side="left", padx=4)

        tk.Label(
            row_wd,
            text="(ex: 08:00 às 20:00)",
            font=("Segoe UI", 8, "italic"),
            fg="#94A3B8",
            bg="#FFFFFF",
        ).pack(side="left", padx=(8, 0))

        # Saturday Row
        row_sat = tk.Frame(hours_card, bg="#FFFFFF")
        row_sat.pack(fill="x", pady=4)

        tk.Label(
            row_sat,
            text="Sábado:",
            font=("Segoe UI", 9, "bold"),
            fg="#334155",
            bg="#FFFFFF",
            width=16,
            anchor="w",
        ).pack(side="left")

        self.cb_sat_open = ttk.Combobox(row_sat, values=time_options, width=7, font=("Segoe UI", 9))
        self.cb_sat_open.set(current_rule.saturday_open)
        self.cb_sat_open.pack(side="left", padx=4)

        tk.Label(row_sat, text="às", font=("Segoe UI", 9), fg="#64748B", bg="#FFFFFF").pack(side="left", padx=4)

        self.cb_sat_close = ttk.Combobox(row_sat, values=time_options, width=7, font=("Segoe UI", 9))
        self.cb_sat_close.set(current_rule.saturday_close)
        self.cb_sat_close.pack(side="left", padx=4)

        tk.Label(
            row_sat,
            text="(ex: 09:00 às 15:00)",
            font=("Segoe UI", 8, "italic"),
            fg="#94A3B8",
            bg="#FFFFFF",
        ).pack(side="left", padx=(8, 0))

        # Sunday Row
        row_sun = tk.Frame(hours_card, bg="#FFFFFF")
        row_sun.pack(fill="x", pady=4)

        tk.Label(
            row_sun,
            text="Domingo:",
            font=("Segoe UI", 9, "bold"),
            fg="#334155",
            bg="#FFFFFF",
            width=16,
            anchor="w",
        ).pack(side="left")

        self.var_sun_closed = tk.BooleanVar(value=True)
        chk_sun = tk.Checkbutton(
            row_sun,
            text="Fechado (Não contabiliza Lead Time útil)",
            variable=self.var_sun_closed,
            font=("Segoe UI", 9),
            bg="#FFFFFF",
            activebackground="#FFFFFF",
            fg="#475569",
        )
        chk_sun.pack(side="left", padx=2)

        # 2. Scope & Historical Preservation Card
        scope_card = tk.LabelFrame(
            content,
            text="  Abrangência da Alteração  ",
            font=("Segoe UI", 10, "bold"),
            fg="#1E293B",
            bg="#FFFFFF",
            padx=16,
            pady=12,
            relief="solid",
            bd=1,
        )
        scope_card.pack(fill="x", pady=(0, 14))

        self.var_scope = tk.StringVar(value="effective_month")

        row_eff = tk.Frame(scope_card, bg="#FFFFFF")
        row_eff.pack(fill="x", pady=2)

        rb_eff = tk.Radiobutton(
            row_eff,
            text="Vigente a partir do mês:",
            variable=self.var_scope,
            value="effective_month",
            font=("Segoe UI", 9, "bold"),
            bg="#FFFFFF",
            activebackground="#FFFFFF",
            fg="#0F172A",
        )
        rb_eff.pack(side="left")

        # Available months dropdown
        current_ym = datetime.now().strftime("%Y-%m")
        months = ["2026-11", "2026-10", "2026-09", "2026-12", "2027-01"]
        if current_ym not in months:
            months.insert(0, current_ym)

        self.cb_eff_month = ttk.Combobox(row_eff, values=months, width=10, font=("Segoe UI", 9))
        self.cb_eff_month.set(current_ym)
        self.cb_eff_month.pack(side="left", padx=8)

        lbl_hint = tk.Label(
            scope_card,
            text="💡 Recomendado: Mantém os horários históricos (ex: até 19:30 em Outubro) para que os relatórios e auditorias passadas permaneçam exatos.",
            font=("Segoe UI", 8),
            fg="#059669",
            bg="#FFFFFF",
            wraplength=480,
            justify="left",
        )
        lbl_hint.pack(anchor="w", padx=24, pady=(2, 6))

        row_all = tk.Frame(scope_card, bg="#FFFFFF")
        row_all.pack(fill="x", pady=2)

        rb_all = tk.Radiobutton(
            row_all,
            text="Aplicar a todo o histórico (Meses anteriores e futuros)",
            variable=self.var_scope,
            value="all",
            font=("Segoe UI", 9),
            bg="#FFFFFF",
            activebackground="#FFFFFF",
            fg="#475569",
        )
        rb_all.pack(side="left")

        # 3. Recalculate Option
        self.var_recalc = tk.BooleanVar(value=True)
        chk_recalc = tk.Checkbutton(
            content,
            text="Recalcular Lead Time dos pacotes no banco de dados agora",
            variable=self.var_recalc,
            font=("Segoe UI", 9, "bold"),
            bg="#F8FAFC",
            activebackground="#F8FAFC",
            fg="#2563EB",
        )
        chk_recalc.pack(anchor="w", pady=(0, 10))

        # Bottom Buttons
        btn_bar = tk.Frame(self, bg="#E2E8F0", padx=16, pady=12)
        btn_bar.pack(fill="x", side="bottom")

        btn_cancel = tk.Button(
            btn_bar,
            text="Cancelar",
            font=("Segoe UI", 9),
            bg="#FFFFFF",
            fg="#475569",
            relief="solid",
            bd=1,
            padx=14,
            pady=5,
            cursor="hand2",
            command=self.destroy,
        )
        btn_cancel.pack(side="right", padx=(8, 0))

        btn_save = tk.Button(
            btn_bar,
            text="💾 Salvar Horários",
            font=("Segoe UI", 9, "bold"),
            bg="#16A34A",
            fg="#FFFFFF",
            relief="flat",
            bd=0,
            padx=18,
            pady=6,
            cursor="hand2",
            command=self._handle_save,
        )
        btn_save.pack(side="right")

    def _handle_save(self) -> None:
        """Validates inputs, saves the rule, and optionally recalculates database records."""
        wd_open = self.cb_wd_open.get().strip()
        wd_close = self.cb_wd_close.get().strip()
        sat_open = self.cb_sat_open.get().strip()
        sat_close = self.cb_sat_close.get().strip()

        if not wd_open or not wd_close or not sat_open or not sat_close:
            messagebox.showwarning("Campos Obrigatórios", "Por favor, preencha todos os horários de abertura e fechamento.")
            return

        apply_all = (self.var_scope.get() == "all")
        eff_month = self.cb_eff_month.get().strip() if not apply_all else None

        try:
            rule = ScheduleManager.update_schedule(
                weekday_open=wd_open,
                weekday_close=wd_close,
                saturday_open=sat_open,
                saturday_close=sat_close,
                effective_from_month=eff_month,
                apply_to_all=apply_all,
            )
        except Exception as exc:
            messagebox.showerror("Erro ao Salvar", f"Não foi possível salvar o horário:\n{exc}")
            return

        recalculated_count = 0
        if self.var_recalc.get():
            target_recalc_month = None if apply_all else eff_month
            try:
                recalculated_count = self.repository.recalculate_dropoff_lead_times(target_recalc_month)
            except Exception as exc:
                messagebox.showwarning(
                    "Aviso de Recálculo",
                    f"O horário foi salvo, mas houve um erro durante o recálculo dos pacotes:\n{exc}"
                )

        msg = (
            f"Horário de funcionamento salvo com sucesso!\n\n"
            f"• Seg-Sex: {rule.weekday_open} às {rule.weekday_close}\n"
            f"• Sábado: {rule.saturday_open} às {rule.saturday_close}\n"
            f"• Domingo: Fechado\n"
            f"• Escopo: {'Geral (Todos os meses)' if apply_all else f'Vigente a partir de {rule.effective_from}'}\n"
        )
        if self.var_recalc.get():
            msg += f"\n✓ {recalculated_count} registros de drop-off recalculados com o novo expediente."

        messagebox.showinfo("Configuração Atualizada", msg)

        if self.on_saved_callback:
            try:
                self.on_saved_callback()
            except Exception:
                pass

        self.destroy()
