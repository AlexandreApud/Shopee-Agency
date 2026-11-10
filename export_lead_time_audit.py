"""
CLI / Standalone script to export the Lead Time and Package Dwell Time Audit Spreadsheet.
Pulls real order records from the agency database and generates an Excel workbook with
native, active formulas for 24h dwell time, business lead time, sameday, and overnight metrics.
"""

import sys
from pathlib import Path

# Add project root to path
BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

from services.audit_exporter import LeadTimeAuditExporter
from config import DEFAULT_OUTPUT_DIR


def main():
    print("=" * 80)
    print("      EXPORTADOR DE AUDITORIA: LEAD TIME & PERMANÊNCIA SHOPEE SPX      ")
    print("=" * 80)

    exporter = LeadTimeAuditExporter(output_dir=DEFAULT_OUTPUT_DIR)
    
    # Export full consolidated audit workbook
    print("[1/2] Gerando planilha consolidada com todas as ordens e fórmulas ativas...")
    out_file = exporter.export_audit_spreadsheet()
    print(f"[OK] Arquivo gerado com sucesso!")
    print(f"     Destino: {out_file}")
    print(f"     Tamanho: {out_file.stat().st_size / 1024:.1f} KB")

    print("\n[2/2] Auditoria pronta para abertura no Microsoft Excel ou envio à Shopee.")
    print("=" * 80)
    return str(out_file)


if __name__ == "__main__":
    main()
