"""
Module responsible for exporting and updating lead time and revenue results directly in Excel and CSV files.
Drop-off files receive operational Lead Time (business hours) and financial columns.
Collection files receive financial columns without Lead Time.
"""

from pathlib import Path
from typing import Dict, Any, Optional
import openpyxl
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
import pandas as pd

from config import (
    COL_PACKAGE_TYPE,
    COL_UNIT_REVENUE,
    COL_CUMULATIVE_REVENUE,
    COL_LEAD_TIME_BUSINESS_FORMATTED,
    COL_LEAD_TIME_BUSINESS_MINUTES,
    COL_LEAD_TIME_BUSINESS_HOURS,
    COL_LEAD_TIME_RAW_FORMATTED,
    COL_PROCESSING_STATUS,
    COL_SAMEDAY_STATUS,
    SUMMARY_SHEET_NAME,
)
from services.schedule_manager import ScheduleManager


class ExcelExporter:
    """
    Handles writing lead time calculations, pricing, and summaries to Excel and CSV files.
    """

    def __init__(self, default_output_dir: Path):
        self.default_output_dir = Path(default_output_dir)
        self.default_output_dir.mkdir(parents=True, exist_ok=True)

    def update_dropoff_in_place(
        self,
        file_path: Path,
        enriched_df: pd.DataFrame,
        operational_metrics: Dict[str, Any],
        financial_metrics: Dict[str, Any],
    ) -> Path:
        """
        Updates the original Drop-off Excel file in-place by adding/updating calculated columns
        and refreshing the 'Resumo_Metricas' sheet.
        """
        target_path = Path(file_path).resolve()

        try:
            wb = openpyxl.load_workbook(target_path)
        except PermissionError as exc:
            raise PermissionError(
                f"O arquivo '{target_path.name}' está aberto no Excel ou em outro programa. "
                f"Por favor, feche o arquivo e tente novamente."
            ) from exc

        data_ws = wb.active if "Sheet1" not in wb.sheetnames else wb["Sheet1"]

        target_columns = [
            COL_PACKAGE_TYPE,
            COL_UNIT_REVENUE,
            COL_CUMULATIVE_REVENUE,
            COL_LEAD_TIME_BUSINESS_FORMATTED,
            COL_LEAD_TIME_BUSINESS_MINUTES,
            COL_LEAD_TIME_BUSINESS_HOURS,
            COL_LEAD_TIME_RAW_FORMATTED,
            COL_PROCESSING_STATUS,
        ]

        existing_headers = {}
        for col_idx in range(1, data_ws.max_column + 1):
            val = data_ws.cell(row=1, column=col_idx).value
            if val is not None:
                existing_headers[str(val).strip()] = col_idx

        col_mapping = {}
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        header_fill_fin = PatternFill(start_color="1B4D3E", end_color="1B4D3E", fill_type="solid")
        header_fill_ops = PatternFill(start_color="2F4F4F", end_color="2F4F4F", fill_type="solid")

        current_max = data_ws.max_column
        for target_col in target_columns:
            if target_col in existing_headers:
                col_mapping[target_col] = existing_headers[target_col]
            else:
                current_max += 1
                col_mapping[target_col] = current_max
                cell = data_ws.cell(row=1, column=current_max, value=target_col)
                cell.font = header_font
                cell.fill = header_fill_fin if "Remuneração" in target_col or "Tipo" in target_col else header_fill_ops
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

        for row_idx, (_, row_data) in enumerate(enriched_df.iterrows(), start=2):
            for target_col in target_columns:
                val = row_data[target_col]
                cell_value = None if pd.isna(val) else val
                target_col_idx = col_mapping[target_col]
                cell = data_ws.cell(row=row_idx, column=target_col_idx, value=cell_value)
                if "Remuneração" in target_col and cell_value is not None:
                    cell.number_format = '"R$" #,##0.00'

        # Refresh Resumo_Metricas
        if SUMMARY_SHEET_NAME in wb.sheetnames:
            del wb[SUMMARY_SHEET_NAME]

        summary_ws = wb.create_sheet(title=SUMMARY_SHEET_NAME)
        self._format_summary_sheet(summary_ws, target_path.name, financial_metrics, operational_metrics)

        try:
            wb.save(target_path)
            wb.close()
        except PermissionError as exc:
            raise PermissionError(
                f"Não foi possível salvar o arquivo '{target_path.name}' porque ele está em uso no Excel."
            ) from exc

        return target_path

    def update_collection_in_place(self, file_path: Path, enriched_df: pd.DataFrame) -> Path:
        """
        Updates the original Collection file (.csv or .xlsx) in-place with financial columns.
        (Lead Time is excluded from Collection orders as it depends on the buyer).
        """
        target_path = Path(file_path).resolve()
        try:
            if target_path.suffix.lower() == ".csv":
                enriched_df.to_csv(target_path, index=False, encoding="utf-8-sig")
            else:
                enriched_df.to_excel(target_path, index=False, engine="openpyxl")
        except PermissionError as exc:
            raise PermissionError(
                f"O arquivo de retiradas '{target_path.name}' está aberto. Por favor, feche-o e tente novamente."
            ) from exc
        return target_path

    def export_monthly_report(
        self,
        reference_month: str,
        operational_metrics: Dict[str, Any],
        financial_metrics: Dict[str, Any],
        df_dropoff: pd.DataFrame,
        df_collection: pd.DataFrame,
        sameday_summary: Optional[Any] = None,
        dwell_summary: Optional[Any] = None,
    ) -> Path:
        """
        Exports a consolidated multi-sheet Excel workbook for an entire historical billing month.
        Includes Executive Summary, Sameday Daily Scorecard, Dwell Time Analysis, Drop-off, and Collection.
        """
        out_filename = f"relatorio_mensal_{reference_month.replace('-', '_')}.xlsx"
        target_path = self.default_output_dir / out_filename

        wb = openpyxl.Workbook()
        ws_summary = wb.active
        ws_summary.title = SUMMARY_SHEET_NAME
        self._format_summary_sheet(
            ws_summary,
            f"Mês Consolidado: {reference_month}",
            financial_metrics,
            operational_metrics,
            sameday_summary=sameday_summary,
            reference_month=reference_month,
        )

        # Sameday Daily Scorecard sheet (if provided)
        if sameday_summary and hasattr(sameday_summary, "daily_metrics") and sameday_summary.daily_metrics:
            self._append_sameday_sheet(wb, sameday_summary, reference_month)

        # Dwell Time Analysis sheet (if provided)
        if dwell_summary and hasattr(dwell_summary, "all_metrics") and dwell_summary.all_metrics:
            self._append_dwell_time_sheet(wb, dwell_summary, reference_month)

        # Drop-off sheet (enriched with Sameday column if available)
        if not df_dropoff.empty:
            df_drop_export = df_dropoff.copy()
            if COL_SAMEDAY_STATUS not in df_drop_export.columns and "inbound_time" in df_drop_export.columns and "outbound_time" in df_drop_export.columns:
                try:
                    from services.sameday_calculator import SamedayCalculator
                    df_drop_export = SamedayCalculator.enrich_dataframe_with_sameday(df_drop_export)
                except Exception:
                    pass

            ws_drop = wb.create_sheet(title="Drop_off_Pacotes")
            ws_drop.append(list(df_drop_export.columns))
            for _, r in df_drop_export.iterrows():
                ws_drop.append([None if pd.isna(v) else v for v in r])

        # Collection sheet
        if not df_collection.empty:
            ws_coll = wb.create_sheet(title="Retiradas_Pacotes")
            ws_coll.append(list(df_collection.columns))
            for _, r in df_collection.iterrows():
                ws_coll.append([None if pd.isna(v) else v for v in r])

        wb.save(target_path)
        wb.close()
        return target_path

    def _format_summary_sheet(
        self,
        ws: openpyxl.worksheet.worksheet.Worksheet,
        filename: str,
        financial_metrics: Dict[str, Any],
        operational_metrics: Dict[str, Any],
        sameday_summary: Optional[Any] = None,
        reference_month: Optional[str] = None,
    ) -> None:
        """Applies styles to summary worksheet with dynamic business hours and optional Sameday scorecard."""
        title_font = Font(name="Calibri", size=14, bold=True, color="1F497D")
        sub_font = Font(name="Calibri", size=10, italic=True, color="595959")
        section_font = Font(name="Calibri", size=12, bold=True, color="FFFFFF")
        section_fill_fin = PatternFill(start_color="198754", end_color="198754", fill_type="solid")
        section_fill_ops = PatternFill(start_color="1F497D", end_color="1F497D", fill_type="solid")
        section_fill_same = PatternFill(start_color="D97706", end_color="D97706", fill_type="solid")
        tbl_header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        tbl_header_fill = PatternFill(start_color="495057", end_color="495057", fill_type="solid")
        bold_font = Font(name="Calibri", size=11, bold=True)
        regular_font = Font(name="Calibri", size=11)
        highlight_font = Font(name="Calibri", size=12, bold=True, color="198754")
        highlight_fill = PatternFill(start_color="E8F5E9", end_color="E8F5E9", fill_type="solid")

        thin_border = Border(
            left=Side(style="thin", color="D9D9D9"),
            right=Side(style="thin", color="D9D9D9"),
            top=Side(style="thin", color="D9D9D9"),
            bottom=Side(style="thin", color="D9D9D9"),
        )

        schedule_str = ScheduleManager.format_summary_for_month(reference_month)
        ws["A1"] = "Relatório Executivo Shopee - Ponto de Coleta e Retirada (PUDO)"
        ws["A1"].font = title_font
        ws["A2"] = f"Arquivo de Origem: {filename}  |  Horário Comercial: {schedule_str}"
        ws["A2"].font = sub_font

        curr_row = 4

        # Section 1: Financial
        ws.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=2)
        c = ws.cell(row=curr_row, column=1, value="ESTIMATIVA DE REMUNERAÇÃO (GANHOS DA AGÊNCIA)")
        c.font = section_font
        c.fill = section_fill_fin
        c.alignment = Alignment(horizontal="center", vertical="center")
        curr_row += 1

        ws.cell(row=curr_row, column=1, value="Indicador Financeiro").font = tbl_header_font
        ws.cell(row=curr_row, column=1).fill = tbl_header_fill
        ws.cell(row=curr_row, column=2, value="Valor").font = tbl_header_font
        ws.cell(row=curr_row, column=2).fill = tbl_header_fill
        ws.cell(row=curr_row, column=2).alignment = Alignment(horizontal="center", vertical="center")
        curr_row += 1

        for label, val in financial_metrics.items():
            c1 = ws.cell(row=curr_row, column=1, value=label)
            c2 = ws.cell(row=curr_row, column=2, value=val)
            c1.border = thin_border
            c2.border = thin_border
            c2.alignment = Alignment(horizontal="center", vertical="center")

            if "FATURAMENTO TOTAL" in label or "Volume Total" in label:
                c1.font = highlight_font
                c2.font = highlight_font
                c1.fill = highlight_fill
                c2.fill = highlight_fill
            else:
                c1.font = bold_font if ("Faturamento" in label or "Ticket" in label or "Total" in label) else regular_font
                c2.font = regular_font
            curr_row += 1

        curr_row += 1

        # Section 2: Operational Lead Time in Business Hours (Drop-off only)
        ws.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=2)
        c = ws.cell(
            row=curr_row, column=1, value="LEAD TIME ÚTIL (DROP-OFF: POSTAGENS & DEVOLUÇÕES ATÉ O CAMINHÃO)"
        )
        c.font = section_font
        c.fill = section_fill_ops
        c.alignment = Alignment(horizontal="center", vertical="center")
        curr_row += 1

        ws.cell(row=curr_row, column=1, value="Métrica Operacional").font = tbl_header_font
        ws.cell(row=curr_row, column=1).fill = tbl_header_fill
        ws.cell(row=curr_row, column=2, value="Resultado").font = tbl_header_font
        ws.cell(row=curr_row, column=2).fill = tbl_header_fill
        ws.cell(row=curr_row, column=2).alignment = Alignment(horizontal="center", vertical="center")
        curr_row += 1

        for label, val in operational_metrics.items():
            c1 = ws.cell(row=curr_row, column=1, value=label)
            c2 = ws.cell(row=curr_row, column=2, value=val)
            c1.font = bold_font if "Lead Time Útil Médio" in label else regular_font
            c2.font = regular_font
            c1.border = thin_border
            c2.border = thin_border
            c2.alignment = Alignment(horizontal="center", vertical="center")
            curr_row += 1

        # Section 3: Sameday Scorecard (Shopee SLA) if provided
        if sameday_summary and hasattr(sameday_summary, "overall_percentage"):
            curr_row += 1
            ws.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=2)
            c = ws.cell(row=curr_row, column=1, value="APURAÇÃO SAMEDAY & SCORECARD SHOPEE (EXPEDIR NO MESMO DIA)")
            c.font = section_font
            c.fill = section_fill_same
            c.alignment = Alignment(horizontal="center", vertical="center")
            curr_row += 1

            ws.cell(row=curr_row, column=1, value="Métrica Sameday Oficial SPX").font = tbl_header_font
            ws.cell(row=curr_row, column=1).fill = tbl_header_fill
            ws.cell(row=curr_row, column=2, value="Resultado").font = tbl_header_font
            ws.cell(row=curr_row, column=2).fill = tbl_header_fill
            ws.cell(row=curr_row, column=2).alignment = Alignment(horizontal="center", vertical="center")
            curr_row += 1

            total_prior = max(0, sameday_summary.total_dispatched - sameday_summary.total_sameday)
            same_metrics = {
                "Taxa de Despacho no Mesmo Dia (Sameday)": f"{sameday_summary.overall_percentage:.1f}%",
                "Pontuação Oficial no Scorecard Shopee": f"{sameday_summary.overall_points} pontos",
                "Classificação / Faixa de SLA": sameday_summary.tier_label,
                "Pacotes Elegíveis Expedidos no Mês": f"{sameday_summary.total_dispatched:,}".replace(",", "."),
                "Pacotes Expedidos na Mesma Data": f"{sameday_summary.total_sameday:,}".replace(",", "."),
                "Pacotes Pendentes / Dias Anteriores": f"{total_prior:,}".replace(",", "."),
                "Dias Úteis com Meta Atingida (≥90%)": f"{sameday_summary.target_met_days_count} de {sameday_summary.eligible_days_count} dias úteis",
            }
            for lbl, v in same_metrics.items():
                c1 = ws.cell(row=curr_row, column=1, value=lbl)
                c2 = ws.cell(row=curr_row, column=2, value=v)
                c1.border = thin_border
                c2.border = thin_border
                c2.alignment = Alignment(horizontal="center", vertical="center")
                if "Pontuação" in lbl or "Taxa" in lbl:
                    c1.font = highlight_font
                    c2.font = highlight_font
                    c1.fill = highlight_fill
                    c2.fill = highlight_fill
                else:
                    c1.font = bold_font if "Classificação" in lbl else regular_font
                    c2.font = regular_font
                curr_row += 1

        ws.column_dimensions["A"].width = 52
        ws.column_dimensions["B"].width = 28

    def export_analytics_report(
        self,
        reference_month: Optional[str],
        weekly_metrics: list,
        hourly_metrics: list,
        sameday_summary: Optional[Any] = None,
        dwell_summary: Optional[Any] = None,
    ) -> Path:
        """
        Exports weekly lead time metrics, hourly volume distribution, Sameday scorecard,
        and package dwell time analysis into Excel.
        """
        month_tag = reference_month.replace("-", "_") if reference_month else "Consolidado"
        filename = f"Relatorio_Analitico_Shopee_{month_tag}.xlsx"
        target_path = self.default_output_dir / filename

        wb = openpyxl.Workbook()

        title_font = Font(name="Calibri", size=14, bold=True, color="1F497D")
        sub_font = Font(name="Calibri", size=10, italic=True, color="595959")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="1F497D", end_color="1F497D", fill_type="solid")
        peak_fill = PatternFill(start_color="FFF3E0", end_color="FFF3E0", fill_type="solid")
        peak_font = Font(name="Calibri", size=11, bold=True, color="E65100")
        regular_font = Font(name="Calibri", size=11)
        bold_font = Font(name="Calibri", size=11, bold=True)
        thin_border = Border(
            left=Side(style="thin", color="D9D9D9"),
            right=Side(style="thin", color="D9D9D9"),
            top=Side(style="thin", color="D9D9D9"),
            bottom=Side(style="thin", color="D9D9D9"),
        )

        # Sheet 1: Weekly Lead Time
        ws_week = wb.active
        ws_week.title = "Lead_Time_Semanal"

        ws_week["A1"] = f"Relatório Semanal de Lead Time - Agência Shopee ({reference_month or 'Geral'})"
        ws_week["A1"].font = title_font
        ws_week["A2"] = "Acompanhamento do impacto de alterações no horário da coleta do caminhão"
        ws_week["A2"].font = sub_font

        headers_week = [
            "Semana",
            "Período",
            "Pacotes Despachados",
            "Lead Time Médio Útil",
            "Média (Min)",
            "Mediana",
            "Menor Tempo",
            "Maior Tempo",
            "Horário Coleta Caminhão",
        ]
        curr_row = 4
        for col_idx, h in enumerate(headers_week, start=1):
            cell = ws_week.cell(row=curr_row, column=col_idx, value=h)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = thin_border
        curr_row += 1

        for w in weekly_metrics:
            vals = [
                f"Semana {w.week_number:02d}",
                w.date_range_str,
                w.dispatched_count,
                w.average_formatted,
                w.average_minutes,
                w.median_formatted,
                w.min_formatted,
                w.max_formatted,
                w.typical_truck_time,
            ]
            for col_idx, v in enumerate(vals, start=1):
                c = ws_week.cell(row=curr_row, column=col_idx, value=v)
                c.font = regular_font
                c.border = thin_border
                c.alignment = Alignment(horizontal="center" if col_idx != 2 else "left", vertical="center")
            curr_row += 1

        for col in ["A", "B", "C", "D", "E", "F", "G", "H", "I"]:
            ws_week.column_dimensions[col].width = 22

        # Sheet 2: Hourly Volume
        ws_hour = wb.create_sheet(title="Volumetria_Por_Hora")
        ws_hour["A1"] = f"Volumetria de Entrada por Faixa Horária - Agência Shopee ({reference_month or 'Geral'})"
        ws_hour["A1"].font = title_font
        ws_hour["A2"] = "Análise de fluxo hora a hora para definição do melhor horário de coleta"
        ws_hour["A2"].font = sub_font

        headers_hour = ["Faixa Horária", "Pacotes Recebidos", "Participação (%)", "Status de Fluxo"]
        curr_row = 4
        for col_idx, h in enumerate(headers_hour, start=1):
            cell = ws_hour.cell(row=curr_row, column=col_idx, value=h)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = thin_border
        curr_row += 1

        for hm in hourly_metrics:
            status_txt = "Horário de Pico (Alta Demanda)" if hm.is_peak else "Fluxo Regular"
            vals = [hm.hour_bin, hm.package_count, f"{hm.percentage:.1f}%", status_txt]
            for col_idx, v in enumerate(vals, start=1):
                c = ws_hour.cell(row=curr_row, column=col_idx, value=v)
                c.border = thin_border
                c.alignment = Alignment(horizontal="center" if col_idx != 1 else "left", vertical="center")
                if hm.is_peak:
                    c.fill = peak_fill
                    c.font = peak_font
                else:
                    c.font = regular_font
            curr_row += 1

        for col, w in [("A", 24), ("B", 20), ("C", 20), ("D", 32)]:
            ws_hour.column_dimensions[col].width = w

        # Sheet 3: Sameday Scorecard (Daily Performance & Points)
        if sameday_summary and hasattr(sameday_summary, "daily_metrics") and sameday_summary.daily_metrics:
            self._append_sameday_sheet(wb, sameday_summary, reference_month)

        # Sheet 4: Dwell Time Analysis (Tempo de Permanência)
        if dwell_summary and hasattr(dwell_summary, "all_metrics") and dwell_summary.all_metrics:
            self._append_dwell_time_sheet(wb, dwell_summary, reference_month)

        wb.save(target_path)
        wb.close()
        return target_path

    def _append_sameday_sheet(
        self,
        wb: openpyxl.Workbook,
        sameday_summary: Any,
        reference_month: Optional[str] = None,
    ) -> None:
        """
        Appends the Sameday_Diario worksheet to an Excel workbook with daily performance breakdown
        and Shopee SLA scorecard points.
        """
        title_font = Font(name="Calibri", size=14, bold=True, color="1F497D")
        sub_font = Font(name="Calibri", size=10, italic=True, color="595959")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="1F497D", end_color="1F497D", fill_type="solid")
        bold_font = Font(name="Calibri", size=11, bold=True)
        thin_border = Border(
            left=Side(style="thin", color="D9D9D9"),
            right=Side(style="thin", color="D9D9D9"),
            top=Side(style="thin", color="D9D9D9"),
            bottom=Side(style="thin", color="D9D9D9"),
        )

        ws_same = wb.create_sheet(title="Sameday_Diario")
        ws_same["A1"] = f"Apuração Sameday - Expedir no Mesmo Dia ({reference_month or 'Geral'})"
        ws_same["A1"].font = title_font
        ws_same["A2"] = (
            "Regra Oficial Shopee SPX: mede o percentual de pacotes recebidos e expedidos na mesma data "
            "(Exclusivo Drop-off levado pelo caminhão; Retiradas de compradores não contam)"
        )
        ws_same["A2"].font = sub_font

        # Summary metrics banner
        ws_same.cell(row=4, column=1, value="Taxa Sameday Geral:").font = header_font
        ws_same.cell(row=4, column=1).fill = header_fill
        ws_same.cell(row=4, column=2, value=f"{sameday_summary.overall_percentage:.1f}%").font = bold_font
        ws_same.cell(row=4, column=2).border = thin_border

        ws_same.cell(row=4, column=3, value="Pontuação Oficial Shopee:").font = header_font
        ws_same.cell(row=4, column=3).fill = header_fill
        ws_same.cell(row=4, column=4, value=f"{sameday_summary.overall_points} pontos").font = bold_font
        ws_same.cell(row=4, column=4).border = thin_border

        ws_same.cell(row=4, column=5, value="Classificação / Faixa:").font = header_font
        ws_same.cell(row=4, column=5).fill = header_fill
        ws_same.cell(row=4, column=6, value=sameday_summary.tier_label).font = bold_font
        ws_same.cell(row=4, column=6).border = thin_border

        # Headers for daily table
        headers_same = [
            "Data da Expedição",
            "Dia da Semana",
            "Total Expedido no Dia",
            "No Mesmo Dia (Sameday)",
            "Dias Anteriores",
            "Taxa Sameday (%)",
            "Pontuação Shopee",
            "Status da Meta",
            "Observação",
        ]
        curr_row = 6
        for col_idx, h in enumerate(headers_same, start=1):
            cell = ws_same.cell(row=curr_row, column=col_idx, value=h)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = thin_border
        curr_row += 1

        for dm in sameday_summary.daily_metrics:
            # Color coding per Shopee scorecard tiers
            if dm.is_eligible:
                if dm.sameday_percentage >= 97.0:
                    row_fill = PatternFill(start_color="E8F5E9", end_color="E8F5E9", fill_type="solid")
                    row_font = Font(name="Calibri", size=11, bold=True, color="1B5E20")
                elif dm.sameday_percentage >= 93.0:
                    row_fill = PatternFill(start_color="E1F5FE", end_color="E1F5FE", fill_type="solid")
                    row_font = Font(name="Calibri", size=11, bold=True, color="01579B")
                elif dm.sameday_percentage >= 90.0:
                    row_fill = PatternFill(start_color="FFFDE7", end_color="FFFDE7", fill_type="solid")
                    row_font = Font(name="Calibri", size=11, bold=True, color="F57F17")
                else:
                    row_fill = PatternFill(start_color="FFEBEE", end_color="FFEBEE", fill_type="solid")
                    row_font = Font(name="Calibri", size=11, bold=True, color="B71C1C")
            else:
                row_fill = PatternFill(start_color="F5F5F5", end_color="F5F5F5", fill_type="solid")
                row_font = Font(name="Calibri", size=11, italic=True, color="757575")

            vals = [
                dm.date_formatted,
                dm.weekday_name,
                dm.total_dispatched,
                dm.sameday_count,
                dm.prior_days_count,
                f"{dm.sameday_percentage:.1f}%",
                f"{dm.points} pontos" if dm.is_eligible else "0 pts (Não pontua)",
                dm.tier_label,
                dm.status_note or "Dia útil normal",
            ]
            for col_idx, v in enumerate(vals, start=1):
                c = ws_same.cell(row=curr_row, column=col_idx, value=v)
                c.border = thin_border
                c.alignment = Alignment(horizontal="center" if col_idx in [1, 3, 4, 5, 6, 7] else "left", vertical="center")
                c.fill = row_fill
                c.font = row_font
            curr_row += 1

        for col, w in [("A", 18), ("B", 18), ("C", 22), ("D", 24), ("E", 18), ("F", 18), ("G", 22), ("H", 32), ("I", 30)]:
            ws_same.column_dimensions[col].width = w

    def _append_dwell_time_sheet(
        self,
        wb: openpyxl.Workbook,
        dwell_summary: Any,
        reference_month: Optional[str] = None,
    ) -> None:
        """
        Appends the Permanencia_Pacotes worksheet to an Excel workbook with physical dwell time
        metrics, tier distribution, and individual package tracking.
        """
        title_font = Font(name="Calibri", size=14, bold=True, color="1F497D")
        sub_font = Font(name="Calibri", size=10, italic=True, color="595959")
        section_font = Font(name="Calibri", size=12, bold=True, color="FFFFFF")
        section_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="1F497D", end_color="1F497D", fill_type="solid")
        tbl_header_fill = PatternFill(start_color="495057", end_color="495057", fill_type="solid")
        bold_font = Font(name="Calibri", size=11, bold=True)
        regular_font = Font(name="Calibri", size=11)
        thin_border = Border(
            left=Side(style="thin", color="D9D9D9"),
            right=Side(style="thin", color="D9D9D9"),
            top=Side(style="thin", color="D9D9D9"),
            bottom=Side(style="thin", color="D9D9D9"),
        )

        ws = wb.create_sheet(title="Permanencia_Pacotes")
        ws["A1"] = f"Tempo de Permanência dos Pacotes na Agência (Dwell Time) - {reference_month or 'Geral'}"
        ws["A1"].font = title_font
        ws["A2"] = (
            "Mede o tempo real total decorrido desde a recepção física no ponto até o despacho pelo caminhão "
            "(Drop-off) ou a retirada pelo comprador (Collection)."
        )
        ws["A2"].font = sub_font

        # Row 4: Summary KPIs Banner
        ws.cell(row=4, column=1, value="Média Drop-off (Caminhão):").font = header_font
        ws.cell(row=4, column=1).fill = header_fill
        ws.cell(row=4, column=2, value=dwell_summary.avg_dropoff_formatted).font = bold_font
        ws.cell(row=4, column=2).border = thin_border

        ws.cell(row=4, column=3, value="Média Retiradas (Compradores):").font = header_font
        ws.cell(row=4, column=3).fill = header_fill
        ws.cell(row=4, column=4, value=dwell_summary.avg_collection_formatted).font = bold_font
        ws.cell(row=4, column=4).border = thin_border

        ws.cell(row=4, column=5, value="Menor Permanência:").font = header_font
        ws.cell(row=4, column=5).fill = header_fill
        ws.cell(row=4, column=6, value=dwell_summary.min_dwell_formatted).font = bold_font
        ws.cell(row=4, column=6).border = thin_border

        ws.cell(row=4, column=7, value="Maior Permanência:").font = header_font
        ws.cell(row=4, column=7).fill = header_fill
        ws.cell(row=4, column=8, value=dwell_summary.max_dwell_formatted).font = bold_font
        ws.cell(row=4, column=8).border = thin_border

        # Section 1: Tier Distribution Table
        curr_row = 6
        ws.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=4)
        c = ws.cell(row=curr_row, column=1, value="DISTRIBUIÇÃO POR FAIXA DE TEMPO DE PERMANÊNCIA")
        c.font = section_font
        c.fill = section_fill
        c.alignment = Alignment(horizontal="center", vertical="center")
        curr_row += 1

        headers_tier = ["Faixa de Permanência", "Quantidade de Pacotes", "Participação (%)", "Diagnóstico Operacional"]
        for col_idx, h in enumerate(headers_tier, start=1):
            cell = ws.cell(row=curr_row, column=col_idx, value=h)
            cell.font = header_font
            cell.fill = tbl_header_fill
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = thin_border
        curr_row += 1

        tier_diagnostics = {
            "Até 4 horas": "Mesmo turno (Vazão rápida)",
            "4h a 12 horas": "Mesmo dia (Coleta no mesmo dia)",
            "12h a 24 horas": "Pernoite / Dia seguinte",
            "1 a 3 dias": "Permanência intermediária",
            "3 a 7 dias": "Aguardando comprador (Retiradas)",
            "Mais de 7 dias (Crítico)": "Crítico / Risco de devolução ou extravio",
        }

        for tier_name, count in dwell_summary.tier_counts.items():
            pct = dwell_summary.tier_percentages.get(tier_name, 0.0)
            diag = tier_diagnostics.get(tier_name, "Fluxo regular")
            vals = [tier_name, count, f"{pct:.1f}%", diag]

            row_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
            row_font = regular_font
            if "Crítico" in tier_name and count > 0:
                row_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
                row_font = Font(name="Calibri", size=11, bold=True, color="991B1B")
            elif "Até 4" in tier_name and count > 0:
                row_fill = PatternFill(start_color="ECFDF5", end_color="ECFDF5", fill_type="solid")
                row_font = Font(name="Calibri", size=11, bold=True, color="065F46")

            for col_idx, v in enumerate(vals, start=1):
                c = ws.cell(row=curr_row, column=col_idx, value=v)
                c.font = row_font
                c.fill = row_fill
                c.border = thin_border
                c.alignment = Alignment(horizontal="center" if col_idx in [2, 3] else "left", vertical="center")
            curr_row += 1

        curr_row += 1

        # Section 2: Detailed Packages Table
        ws.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=8)
        c = ws.cell(row=curr_row, column=1, value="LISTAGEM INDIVIDUAL DE PACOTES E TEMPO DE PERMANÊNCIA")
        c.font = section_font
        c.fill = section_fill
        c.alignment = Alignment(horizontal="center", vertical="center")
        curr_row += 1

        headers_pkg = [
            "Código de Rastreio",
            "Tipo de Pacote",
            "Data/Hora Entrada",
            "Data/Hora Saída",
            "Tempo de Permanência",
            "Horas",
            "Faixa de Permanência",
            "Status no Ponto",
        ]
        for col_idx, h in enumerate(headers_pkg, start=1):
            cell = ws.cell(row=curr_row, column=col_idx, value=h)
            cell.font = header_font
            cell.fill = tbl_header_fill
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = thin_border
        curr_row += 1

        # Sort packages with longest dwell time first
        sorted_pkgs = sorted(dwell_summary.all_metrics, key=lambda x: x.dwell_seconds, reverse=True)
        for p in sorted_pkgs:
            in_str = p.inbound_time.strftime("%d/%m/%Y %H:%M:%S") if p.inbound_time else "--"
            out_str = p.outbound_time.strftime("%d/%m/%Y %H:%M:%S") if p.outbound_time else "Ainda na Agência"
            status_txt = "Pendente (Na Agência)" if p.is_pending else "Concluído / Despachado"

            row_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
            row_font = regular_font
            if p.is_pending:
                row_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
                row_font = Font(name="Calibri", size=10, bold=True, color="92400E")
            elif p.dwell_hours > 168.0:
                row_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
                row_font = Font(name="Calibri", size=10, color="991B1B")

            vals = [
                p.tracking_code,
                p.package_type,
                in_str,
                out_str,
                p.dwell_formatted,
                f"{p.dwell_hours:.1f}h",
                p.tier_label,
                status_txt,
            ]
            for col_idx, v in enumerate(vals, start=1):
                c = ws.cell(row=curr_row, column=col_idx, value=v)
                c.border = thin_border
                c.fill = row_fill
                c.font = row_font
                c.alignment = Alignment(horizontal="center" if col_idx in [3, 4, 5, 6, 8] else "left", vertical="center")
            curr_row += 1

        for col, w in [("A", 24), ("B", 22), ("C", 20), ("D", 20), ("E", 22), ("F", 12), ("G", 26), ("H", 24)]:
            ws.column_dimensions[col].width = w



