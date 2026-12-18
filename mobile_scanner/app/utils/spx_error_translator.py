"""
Translates raw Shopee SPX English error messages and retcodes into clear,
actionable Brazilian Portuguese messages for agency operators.
"""

import re
from typing import Optional


def translate_spx_error(retcode: Optional[int], raw_message: Optional[str], tracking_code: str = "") -> str:
    """
    Converts Shopee SPX API retcodes and English error strings into Portuguese.

    :param retcode: Numeric retcode returned by Shopee `/sp-api/` endpoint.
    :param raw_message: Original English (or localized) error text from Shopee.
    :param tracking_code: Optional tracking code for contextual display.
    :return: Operator-friendly Brazilian Portuguese message.
    """
    msg = (raw_message or "").strip()
    lower = msg.lower()
    prefix = f"{tracking_code}: " if tracking_code else ""

    # Already scanned inside the current receive task
    if retcode == 1201001 or "order exists already" in lower or "already exists in" in lower:
        return f"{prefix}Este pacote já foi bipado nesta tarefa."

    # Already scanned in another receive task (extract DRT task ID if available)
    if retcode == 1201002 or "already been scanned in receive task" in lower:
        task_match = re.search(r"\b(DRT[A-Z0-9]+)\b", msg)
        task_hint = f" (Tarefa {task_match.group(1)})" if task_match else ""
        return f"{prefix}Este pacote já foi coletado anteriormente{task_hint}."

    # Order not found in Shopee fleet system
    if retcode == 2301002 or "fleetorder not found" in lower or "order not found" in lower:
        return f"{prefix}Pacote não encontrado na Shopee. Verifique a etiqueta."

    # Already received / inbound completed previously
    if "already been received" in lower or "already received" in lower or "already inbound" in lower:
        return f"{prefix}Este pacote já deu entrada na agência anteriormente."

    # Order canceled
    if "cancel" in lower:
        return f"{prefix}Pedido cancelado na Shopee — não pode ser recebido."

    # Wrong station / agency
    if "not belong" in lower or "wrong station" in lower or "other dop" in lower or "other station" in lower:
        return f"{prefix}Este pacote não pertence a esta agência."

    # Duplicate pickup / already delivered
    if "already outbound" in lower or "already delivered" in lower or "already picked up" in lower:
        return f"{prefix}Este pacote já saiu/foi entregue anteriormente."

    # Invalid tracking format
    if "invalid" in lower and ("order" in lower or "tracking" in lower or "code" in lower):
        return f"{prefix}Código de rastreio inválido na Shopee."

    # Fallback preserving original message with Portuguese prefix
    if msg:
        return f"{prefix}Shopee recusou o pacote ({msg})."
    return f"{prefix}Shopee recusou o pacote (código {retcode})."
