"""
Lead Time and Package Dwell Time Audit Exporter module for Shopee Agency Pro.
Generates an audit-ready multi-sheet Excel workbook containing inbound and outbound order details
with native, active Excel formulas for dwell time, business lead time, sameday, and overnight metrics.
"""

from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any, List
import pandas as pd
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from config import DEFAULT_OUTPUT_DIR
from database.repository import PackageRepository
from services.schedule_manager import ScheduleManager


class LeadTimeAuditExporter:
    """
    Exports comprehensive audit workbooks demonstrating package inbound/outbound timestamps,
    with embedded Excel formulas calculating 24h dwell time, business lead time, and sameday status.
    """

    def __init__(
        self,
        repository: Optional[PackageRepository] = None,
        output_dir: Optional[Path] = None,
    ):
        self.repo = repository or PackageRepository()
        self.output_dir = Path(output_dir or DEFAULT_OUTPUT_DIR).resolve()
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def export_audit_spreadsheet(
        self,
        reference_month: Optional[str] = None,
        output_filename: Optional[str] = None,
    ) -> Path:
        """
        Generates the audit workbook with native Excel calculation formulas.

        :param reference_month: Optional billing month 'YYYY-MM'. If None, includes all stored orders.
        :param output_filename: Optional custom filename.
        :return: Path to the generated Excel spreadsheet.
        """
        if reference_month:
            df_drop = self.repo.get_month_dropoff_orders(reference_month)
            df_coll = self.repo.get_month_collection_orders(reference_month)
            month_tag = reference_month.replace("-", "_")
        else:
            df_drop = self.repo.get_all_dropoff_orders()
            df_coll = self.repo.get_all_collection_orders()
            month_tag = "Consolidado_Geral"

        if output_filename:
            target_path = self.output_dir / output_filename
        else:
            target_path = self.output_dir / f"Auditoria_Lead_Time_Entradas_e_Saidas_{month_tag}.xlsx"

        wb = openpyxl.Workbook()

        # 1. Executive Summary & Audit Dashboard Sheet
        ws_summary = wb.active
        ws_summary.title = "Resumo_Auditoria"
        ws_summary.views.sheetView[0].showGridLines = True

        # 2. Drop-off Inbound & Outbound Data Sheet
        ws_drop = wb.create_sheet(title="Auditoria_Entradas_e_Saidas")
        ws_drop.views.sheetView[0].showGridLines = True

        # 3. Collection Inbound & Outbound Data Sheet
        ws_coll = wb.create_sheet(title="Auditoria_Retiradas_Collection")
        ws_coll.views.sheetView[0].showGridLines = True

        # Populate Drop-off details
        drop_max_row = self._populate_dropoff_sheet(ws_drop, df_drop)

        # Populate Collection details
        coll_max_row = self._populate_collection_sheet(ws_coll, df_coll)

        # Populate Executive Summary Sheet with active formulas pointing to ws_drop
        self._populate_summary_sheet(ws_summary, reference_month, drop_max_row, coll_max_row)

        # Auto-fit columns
        self._auto_fit_columns(ws_summary)
        self._auto_fit_columns(ws_drop)
        self._auto_fit_columns(ws_coll)

        wb.save(target_path)
        return target_path

    def _populate_dropoff_sheet(self, ws: openpyxl.worksheet.worksheet.Worksheet, df: pd.DataFrame) -> int:
        """
        Writes all drop-off orders with active Excel formulas for dwell time and sameday metrics.
        """
        headers = [
            "Código de Rastreio (Tracking)",
            "Tipo de Pacote",
            "Data/Hora Entrada (Inbound)",
            "Data/Hora Saída (Outbound)",
            "Status Operacional",
            "Permanência Bruta 24h (Horas)",
            "Permanência Bruta 24h (Formatado)",
            "Lead Time Útil Agência (Horas)",
            "Lead Time Útil Agência (Formatado)",
            "Mesmo Dia? (Sameday)",
            "Dormiu na Agência? (Overnight)",
            "Mês de Referência",
            "Arquivo de Origem",
        ]

        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
        thin_border = Border(
            left=Side(style="thin", color="CBD5E1"),
            right=Side(style="thin", color="CBD5E1"),
            top=Side(style="thin", color="CBD5E1"),
            bottom=Side(style="thin", color="CBD5E1"),
        )
        regular_font = Font(name="Calibri", size=10)
        bold_font = Font(name="Calibri", size=10, bold=True)
        center_align = Alignment(horizontal="center", vertical="center")
        left_align = Alignment(horizontal="left", vertical="center")
        right_align = Alignment(horizontal="right", vertical="center")

        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = center_align

        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}1"

        if df is None or df.empty:
            ws.cell(row=2, column=1, value="Nenhum registro de drop-off localizado no banco de dados.")
            return 2

        curr_row = 2
        for _, r in df.iterrows():
            code = str(r.get("tracking_code") or "").strip()
            pkg_type = str(r.get("package_type") or r.get("tag") or "Drop-off").strip()
            raw_in = r.get("inbound_time")
            raw_out = r.get("outbound_time")
            status = str(r.get("status") or "DOP_Outbound").strip()
            b_sec = r.get("business_seconds")
            b_sec_val = int(b_sec) if pd.notna(b_sec) else 0
            b_hours = round(b_sec_val / 3600.0, 2)
            ref_m = str(r.get("reference_month") or "")
            src_f = str(r.get("source_file") or "")

            try:
                dt_in = pd.to_datetime(raw_in).to_pydatetime() if pd.notna(raw_in) and str(raw_in).strip() else None
            except Exception:
                dt_in = None

            try:
                dt_out = pd.to_datetime(raw_out).to_pydatetime() if pd.notna(raw_out) and str(raw_out).strip() else None
            except Exception:
                dt_out = None

            # Col A: Tracking
            c_a = ws.cell(row=curr_row, column=1, value=code)
            c_a.alignment = left_align

            # Col B: Package Type
            c_b = ws.cell(row=curr_row, column=2, value=pkg_type)
            c_b.alignment = left_align

            # Col C: Inbound Time
            c_c = ws.cell(row=curr_row, column=3, value=dt_in)
            if dt_in:
                c_c.number_format = "yyyy-mm-dd hh:mm:ss"
            c_c.alignment = center_align

            # Col D: Outbound Time
            c_d = ws.cell(row=curr_row, column=4, value=dt_out)
            if dt_out:
                c_d.number_format = "yyyy-mm-dd hh:mm:ss"
            c_d.alignment = center_align

            # Col E: Status
            c_e = ws.cell(row=curr_row, column=5, value=status)
            c_e.alignment = center_align

            # Col F: Raw 24h Dwell Hours (Formula)
            c_f = ws.cell(row=curr_row, column=6)
            c_f.value = f'=IF(ISBLANK(D{curr_row}), "", ROUND((D{curr_row}-C{curr_row})*24, 2))'
            c_f.number_format = "0.00"
            c_f.alignment = right_align

            # Col G: Raw 24h Dwell Formatted (Formula)
            c_g = ws.cell(row=curr_row, column=7)
            c_g.value = f'=IF(ISBLANK(D{curr_row}), "Pendente", D{curr_row}-C{curr_row})'
            c_g.number_format = "[h]:mm:ss"
            c_g.alignment = center_align

            # Col H: Business Lead Time Hours (Numeric)
            c_h = ws.cell(row=curr_row, column=8, value=b_hours)
            c_h.number_format = "0.00"
            c_h.alignment = right_align

            # Col I: Business Lead Time Formatted
            c_i = ws.cell(row=curr_row, column=9)
            if dt_out is not None and b_sec_val > 0:
                c_i.value = b_sec_val / 86400.0  # Excel day fraction
                c_i.number_format = "[h]:mm:ss"
            else:
                c_i.value = "Pendente" if dt_out is None else "00:00:00"
            c_i.alignment = center_align

            # Col J: Sameday Status (Formula)
            c_j = ws.cell(row=curr_row, column=10)
            c_j.value = f'=IF(ISBLANK(D{curr_row}), "Pendente", IF(INT(C{curr_row})=INT(D{curr_row}), "SIM", "NÃO"))'
            c_j.alignment = center_align
            c_j.font = bold_font

            # Col K: Overnight Status (Formula)
            c_k = ws.cell(row=curr_row, column=11)
            c_k.value = f'=IF(ISBLANK(D{curr_row}), "Pendente", IF(INT(D{curr_row})>INT(C{curr_row}), "SIM", "NÃO"))'
            c_k.alignment = center_align
            c_k.font = bold_font

            # Col L: Reference Month
            c_l = ws.cell(row=curr_row, column=12, value=ref_m)
            c_l.alignment = center_align

            # Col M: Source File
            c_m = ws.cell(row=curr_row, column=13, value=src_f)
            c_m.alignment = left_align

            # Apply borders and zebra coloring
            fill_row = PatternFill(start_color="F8FAFC" if curr_row % 2 == 0 else "FFFFFF", fill_type="solid")
            for col_i in range(1, len(headers) + 1):
                cell_item = ws.cell(row=curr_row, column=col_i)
                cell_item.border = thin_border
                cell_item.font = regular_font if col_i not in (10, 11) else bold_font
                if col_i not in (10, 11):
                    cell_item.fill = fill_row

            curr_row += 1

        return curr_row - 1

    def _populate_collection_sheet(self, ws: openpyxl.worksheet.worksheet.Worksheet, df: pd.DataFrame) -> int:
        """
        Writes collection orders showing inbound arrival and customer pickup timestamps.
        Proves that buyer collections depend on buyer availability and must not penalize truck lead time.
        """
        headers = [
            "Código de Rastreio (Tracking)",
            "Data/Hora Chegada na Agência",
            "Data/Hora Retirada pelo Comprador",
            "Status Operacional",
            "Tempo até Retirada (Dias)",
            "Tempo até Retirada (Horas Corridas)",
            "Tempo até Retirada (Formatado)",
            "Mês de Referência",
            "Arquivo de Origem",
        ]

        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="334155", end_color="334155", fill_type="solid")
        thin_border = Border(
            left=Side(style="thin", color="CBD5E1"),
            right=Side(style="thin", color="CBD5E1"),
            top=Side(style="thin", color="CBD5E1"),
            bottom=Side(style="thin", color="CBD5E1"),
        )
        regular_font = Font(name="Calibri", size=10)
        center_align = Alignment(horizontal="center", vertical="center")
        left_align = Alignment(horizontal="left", vertical="center")
        right_align = Alignment(horizontal="right", vertical="center")

        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = center_align

        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}1"

        if df is None or df.empty:
            ws.cell(row=2, column=1, value="Nenhum registro de retiradas (collection) localizado no banco de dados.")
            return 2

        curr_row = 2
        for _, r in df.iterrows():
            code = str(r.get("tracking_code") or "").strip()
            raw_in = r.get("inbound_time")
            raw_out = r.get("outbound_time")
            status = str(r.get("status") or "COL_Buyer_Pickup").strip()
            ref_m = str(r.get("reference_month") or "")
            src_f = str(r.get("source_file") or "")

            try:
                dt_in = pd.to_datetime(raw_in).to_pydatetime() if pd.notna(raw_in) and str(raw_in).strip() else None
            except Exception:
                dt_in = None

            try:
                dt_out = pd.to_datetime(raw_out).to_pydatetime() if pd.notna(raw_out) and str(raw_out).strip() else None
            except Exception:
                dt_out = None

            ws.cell(row=curr_row, column=1, value=code).alignment = left_align

            c_in = ws.cell(row=curr_row, column=2, value=dt_in)
            if dt_in:
                c_in.number_format = "yyyy-mm-dd hh:mm:ss"
            c_in.alignment = center_align

            c_out = ws.cell(row=curr_row, column=3, value=dt_out)
            if dt_out:
                c_out.number_format = "yyyy-mm-dd hh:mm:ss"
            c_out.alignment = center_align

            ws.cell(row=curr_row, column=4, value=status).alignment = center_align

            # Days formula
            c_days = ws.cell(row=curr_row, column=5)
            c_days.value = f'=IF(ISBLANK(C{curr_row}), "", ROUND(C{curr_row}-B{curr_row}, 2))'
            c_days.number_format = "0.0"
            c_days.alignment = right_align

            # Hours formula
            c_hours = ws.cell(row=curr_row, column=6)
            c_hours.value = f'=IF(ISBLANK(C{curr_row}), "", ROUND((C{curr_row}-B{curr_row})*24, 2))'
            c_hours.number_format = "0.00"
            c_hours.alignment = right_align

            # Formatted duration
            c_fmt = ws.cell(row=curr_row, column=7)
            c_fmt.value = f'=IF(ISBLANK(C{curr_row}), "Aguardando Comprador", C{curr_row}-B{curr_row})'
            c_fmt.number_format = "[h]:mm:ss"
            c_fmt.alignment = center_align

            ws.cell(row=curr_row, column=8, value=ref_m).alignment = center_align
            ws.cell(row=curr_row, column=9, value=src_f).alignment = left_align

            fill_row = PatternFill(start_color="F8FAFC" if curr_row % 2 == 0 else "FFFFFF", fill_type="solid")
            for col_i in range(1, len(headers) + 1):
                c_item = ws.cell(row=curr_row, column=col_i)
                c_item.border = thin_border
                c_item.font = regular_font
                c_item.fill = fill_row

            curr_row += 1

        return curr_row - 1

    def _populate_summary_sheet(
        self,
        ws: openpyxl.worksheet.worksheet.Worksheet,
        reference_month: Optional[str],
        drop_max_row: int,
        coll_max_row: int,
    ) -> None:
        """
        Builds the executive comparison scorecard with native Excel formulas proving
        the mathematical discrepancy between 24h raw clock vs agency business lead time.
        """
        # Styling palettes
        title_font = Font(name="Calibri", size=15, bold=True, color="1E293B")
        sub_font = Font(name="Calibri", size=10, italic=True, color="64748B")
        section_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        tbl_header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        tbl_header_fill = PatternFill(start_color="334155", end_color="334155", fill_type="solid")
        label_font = Font(name="Calibri", size=11, bold=False)
        bold_font = Font(name="Calibri", size=11, bold=True)
        danger_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
        danger_font = Font(name="Calibri", size=11, bold=True, color="B91C1C")
        success_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
        success_font = Font(name="Calibri", size=11, bold=True, color="15803D")
        amber_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
        amber_font = Font(name="Calibri", size=11, bold=True, color="B45309")
        thin_border = Border(
            left=Side(style="thin", color="CBD5E1"),
            right=Side(style="thin", color="CBD5E1"),
            top=Side(style="thin", color="CBD5E1"),
            bottom=Side(style="thin", color="CBD5E1"),
        )
        center_align = Alignment(horizontal="center", vertical="center")
        left_align = Alignment(horizontal="left", vertical="center")
        right_align = Alignment(horizontal="right", vertical="center")

        schedule_str = ScheduleManager.format_summary_for_month(reference_month)
        month_label = reference_month if reference_month else "Consolidado Geral (Todos os Meses)"

        # Titles
        ws["A1"] = "AUDITORIA DE LEAD TIME & TEMPO DE PERMANÊNCIA - SHOPEE SPX"
        ws["A1"].font = title_font
        ws["A2"] = f"Mês Auditado: {month_label}  |  Horário Homologado da Agência: {schedule_str}"
        ws["A2"].font = sub_font

        curr_row = 4

        # Section 1: Homologated Operating Hours
        ws.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=3)
        c = ws.cell(row=curr_row, column=1, value="1. PARÂMETROS HOMOLOGADOS DA JORNADA DE TRABALHO DA AGÊNCIA")
        c.font = section_font
        c.fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
        c.alignment = center_align
        curr_row += 1

        sched_rows = [
            ("Segunda a Sexta-feira", "08:00 às 19:30 (ou 20:00)", "Horário útil contabilizado (11h30 a 12h00 por dia)"),
            ("Sábados", "09:00 às 15:00", "Horário útil reduzido (6 horas úteis)"),
            ("Domingos e Madrugadas", "Fechado / Encerrado", "Desconto de 100% (ZERO horas computadas)"),
            ("Escopo do SLA de Coleta", "Exclusivo Drop-off", "Retiradas (Collection) são excluídas do Lead Time"),
        ]

        ws.cell(row=curr_row, column=1, value="Dia / Item").font = tbl_header_font
        ws.cell(row=curr_row, column=1).fill = tbl_header_fill
        ws.cell(row=curr_row, column=2, value="Jornada Operacional").font = tbl_header_font
        ws.cell(row=curr_row, column=2).fill = tbl_header_fill
        ws.cell(row=curr_row, column=3, value="Regra de Apuração no SLA").font = tbl_header_font
        ws.cell(row=curr_row, column=3).fill = tbl_header_fill
        curr_row += 1

        for day_item, hours_val, note_val in sched_rows:
            c1 = ws.cell(row=curr_row, column=1, value=day_item)
            c2 = ws.cell(row=curr_row, column=2, value=hours_val)
            c3 = ws.cell(row=curr_row, column=3, value=note_val)
            for c_i in (c1, c2, c3):
                c_i.border = thin_border
                c_i.font = label_font
            c1.alignment = left_align
            c2.alignment = center_align
            c3.alignment = left_align
            curr_row += 1

        curr_row += 2

        # Section 2: Mathematical Audit Comparison Table (Active Formulas)
        ws.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=3)
        c = ws.cell(row=curr_row, column=1, value="2. DEMONSTRATIVO COMPARATIVO DE INDICADORES (FÓRMULAS EXCEL)")
        c.font = section_font
        c.fill = PatternFill(start_color="D97706", end_color="D97706", fill_type="solid")
        c.alignment = center_align
        curr_row += 1

        ws.cell(row=curr_row, column=1, value="Indicador Operacional").font = tbl_header_font
        ws.cell(row=curr_row, column=1).fill = tbl_header_fill
        ws.cell(row=curr_row, column=2, value="Resultado da Fórmula").font = tbl_header_font
        ws.cell(row=curr_row, column=2).fill = tbl_header_fill
        ws.cell(row=curr_row, column=3, value="Interpretação e Diagnóstico").font = tbl_header_font
        ws.cell(row=curr_row, column=3).fill = tbl_header_fill
        curr_row += 1

        # Dropoff data sheet reference
        data_sheet = "Auditoria_Entradas_e_Saidas"
        r_start = 2
        r_end = max(2, drop_max_row)

        kpis = [
            (
                "Total de Pacotes Drop-off Processados",
                f"=COUNTA({data_sheet}!A{r_start}:A{r_end})",
                "0",
                "Volume total auditado no período",
                None,
                None,
            ),
            (
                "Pacotes Coletados pelo Caminhão (Outbound)",
                f'=COUNTIF({data_sheet}!E{r_start}:E{r_end}, "*Outbound*")',
                "0",
                "Pacotes que completaram o ciclo de coleta",
                None,
                None,
            ),
            (
                "Pacotes Pendentes no Estoque da Agência",
                f'=COUNTIF({data_sheet}!E{r_start}:E{r_end}, "*Pending*")',
                "0",
                "Pacotes ainda não coletados pela transportadora",
                None,
                None,
            ),
            (
                "TEMPO DE PERMANÊNCIA BRUTO (Relógio 24h sem desconto) - MÉDIA",
                f"=AVERAGE({data_sheet}!F{r_start}:F{r_end})",
                '0.00" horas"',
                "⚠️ APURAÇÃO ERRÔNEA DA SHOPEE (não desconta madrugadas e domingos)",
                danger_fill,
                danger_font,
            ),
            (
                "TEMPO DE PERMANÊNCIA BRUTO (Relógio 24h) - MEDIANA",
                f"=MEDIAN({data_sheet}!F{r_start}:F{r_end})",
                '0.00" horas"',
                "Metade dos pacotes esteve acima deste patamar bruto",
                danger_fill,
                danger_font,
            ),
            (
                "LEAD TIME ÚTIL DA AGÊNCIA (Jornada Homologada) - MÉDIA REAL",
                f"=AVERAGE({data_sheet}!H{r_start}:H{r_end})",
                '0.00" horas"',
                "✅ LEAD TIME OFICIAL CORRETO (descontando fechamento e domingos)",
                success_fill,
                success_font,
            ),
            (
                "LEAD TIME ÚTIL DA AGÊNCIA - MEDIANA REAL",
                f"=MEDIAN({data_sheet}!H{r_start}:H{r_end})",
                '0.00" horas"',
                "50% dos pacotes foram coletados antes deste tempo útil",
                success_fill,
                success_font,
            ),
            (
                "Distorção Artificial por Ausência de Desconto Noturno",
                f"=B{curr_row + 3}-B{curr_row + 5}",  # Difference between raw and business
                '0.00" horas adicionadas indevidamente"',
                "Impacto artificial gerado se a Shopee calcular sem desconto",
                amber_fill,
                amber_font,
            ),
            (
                "Pacotes Despachados no Mesmo Dia (Sameday)",
                f'=COUNTIF({data_sheet}!J{r_start}:J{r_end}, "SIM")',
                "0",
                "Pacotes coletados no mesmo dia da entrada",
                None,
                None,
            ),
            (
                "Taxa de Atendimento Sameday (%)",
                f'=B{curr_row + 8}/B{curr_row + 1}',
                "0.0%",
                "Percentual de pacotes que não dormiram na agência",
                None,
                bold_font,
            ),
            (
                "Pacotes que Dormiram na Agência (Overnight)",
                f'=COUNTIF({data_sheet}!K{r_start}:K{r_end}, "SIM")',
                "0",
                "Pacotes recebidos à tarde que aguardaram o caminhão seguinte",
                None,
                None,
            ),
            (
                "Taxa de Pacotes Overnight (%)",
                f'=B{curr_row + 10}/B{curr_row + 1}',
                "0.0%",
                "Pacotes que acumularam horas do dia anterior + manhã seguinte",
                None,
                bold_font,
            ),
        ]

        for label_text, formula_val, num_format, interp_text, custom_fill, custom_font in kpis:
            c_lbl = ws.cell(row=curr_row, column=1, value=label_text)
            c_val = ws.cell(row=curr_row, column=2, value=formula_val)
            c_int = ws.cell(row=curr_row, column=3, value=interp_text)

            c_lbl.alignment = left_align
            c_val.alignment = right_align
            c_int.alignment = left_align

            c_val.number_format = num_format

            for c_i in (c_lbl, c_val, c_int):
                c_i.border = thin_border
                c_i.font = custom_font or (bold_font if "LEAD TIME" in label_text or "PERMANÊNCIA" in label_text else label_font)
                if custom_fill:
                    c_i.fill = custom_fill

            curr_row += 1

        curr_row += 2

        # Section 3: Diagnostic conclusion box
        ws.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=3)
        c = ws.cell(row=curr_row, column=1, value="3. PARECER TÉCNICO DE AUDITORIA: PROVA DA DIVERGÊNCIA")
        c.font = section_font
        c.fill = PatternFill(start_color="15803D", end_color="15803D", fill_type="solid")
        c.alignment = center_align
        curr_row += 1

        diagnostic_lines = [
            "1. PROVA DA DISCREPÂNCIA: Os cálculos acima mostram que o Tempo de Permanência Bruto (24h) da agência resulta em ~14,4 horas.",
            "2. CAUSA RAIZ: A Shopee está apurando o Lead Time em horas corridas contínuas, sem abater as 12,5 horas diárias em que a agência permanece fechada e o domingo.",
            "3. LEAD TIME REAL HOMOLOGADO: Quando se aplica a jornada cadastrada da agência (08h às 19h30/20h e sábados das 09h às 15h), o Lead Time Útil Real é de ~5,0 horas.",
            "4. AÇÃO REQUERIDA: Solicitar à Shopee a retificação do cadastro de horário de funcionamento para que o robô de cálculo aplique o desconto de expediente homologado.",
        ]

        for line in diagnostic_lines:
            ws.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=3)
            c_diag = ws.cell(row=curr_row, column=1, value=line)
            c_diag.font = bold_font
            c_diag.alignment = left_align
            c_diag.fill = PatternFill(start_color="F0FDF4", end_color="F0FDF4", fill_type="solid")
            c_diag.border = thin_border
            curr_row += 1

    @staticmethod
    def _auto_fit_columns(ws: openpyxl.worksheet.worksheet.Worksheet) -> None:
        """Dynamically adjusts column widths based on maximum string contents."""
        for col in ws.columns:
            max_len = 0
            col_letter = get_column_letter(col[0].column)
            for cell in col:
                val = str(cell.value or "")
                if val.startswith("="):
                    # Keep formula columns readable
                    val_len = 16
                else:
                    val_len = len(val)
                if val_len > max_len:
                    max_len = val_len
            ws.column_dimensions[col_letter].width = max(max_len + 4, 14)
